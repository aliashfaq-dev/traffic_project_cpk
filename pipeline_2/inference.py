"""Image preprocessing and inference for vehicle make/model, type and colour."""
import logging
import os

import torch
import torch.nn.functional as F
from PIL import Image
from torchvision import transforms

import config
import model as M

log = logging.getLogger(__name__)
SUPPORTED = {".jpg", ".jpeg", ".png"}
_imagenet_norm = transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])

_make_transform = transforms.Compose([
    transforms.Resize((config.MAKE_IMAGE_SIZE, config.MAKE_IMAGE_SIZE)),
    transforms.ToTensor(), _imagenet_norm,
])
_color_transform = transforms.Compose([
    transforms.Resize((config.COLOR_IMAGE_SIZE, config.COLOR_IMAGE_SIZE)),
    transforms.ToTensor(), _imagenet_norm,
])


def _load_image(image_path):
    ext = os.path.splitext(image_path)[1].lower()
    if not os.path.isfile(image_path) or ext not in SUPPORTED:
        return None
    try:
        return Image.open(image_path).convert("RGB")
    except Exception as exc:
        log.warning("Could not read image %s: %s", image_path, exc)
        return None


def _softmax_probs(net, device, tensor):
    with torch.no_grad():
        logits = net(tensor.unsqueeze(0).to(device))
    return F.softmax(logits, dim=1)[0]


def _predict_pakistani(image, task):
    net, device, ckpt, idx_to_class = M.get_pakistani_model(task)
    size = int(ckpt.get("image_size", 224))
    norm = ckpt.get("normalization") or {}
    transform = transforms.Compose([
        transforms.Resize((size, size)),
        transforms.ToTensor(),
        transforms.Normalize(
            mean=norm.get("mean", [0.485, 0.456, 0.406]),
            std=norm.get("std", [0.229, 0.224, 0.225]),
        ),
    ])
    probs = _softmax_probs(net, device, transform(image))
    idx = int(torch.argmax(probs).item())
    return idx_to_class[idx], float(probs[idx]), probs, idx_to_class


def _split_make_model_label(label):
    """Decode ImageFolder labels such as Toyota_Corolla_E140."""
    normal = str(label).strip()
    if not normal or normal.lower() in {"unknown", "unknown_or_unverified", "other"}:
        return None, None, None
    parts = normal.split("_")
    if len(parts) < 2:
        return None, None, None
    make = parts[0].replace("-", " ").strip().title()
    if "Pakistan" in parts[1:]:
        generation_start = parts.index("Pakistan", 1)
        model_parts = parts[1:generation_start]
        generation = "_".join(parts[generation_start:])
    else:
        model_parts = parts[1:-1] if len(parts) > 2 else parts[1:]
        generation = parts[-1] if len(parts) > 2 else None
    model = " ".join(model_parts).replace("-", " ").strip()
    if make.lower() == "unknown" or model.lower() in {"unknown", "or unverified"}:
        return None, None, None
    return make, model, generation


def predict_color(image_path: str) -> dict:
    """Prefer a Pakistan fine-tuned colour model when its checkpoint exists."""
    img = _load_image(image_path)
    if img is None:
        return {"color": None, "color_confidence": None}
    if os.path.isfile(config.PAKISTANI_COLOR_MODEL_PATH):
        label, confidence, _, _ = _predict_pakistani(img, "color")
        return {
            "color": label.lower() if confidence >= config.PAKISTANI_COLOR_MIN_CONF else None,
            "color_confidence": round(confidence, 4),
        }
    net, device = M.get_color_model()
    probs = _softmax_probs(net, device, _color_transform(img))
    idx = int(torch.argmax(probs).item())
    confidence = float(probs[idx])
    return {
        "color": M.COLOR_CLASSES[idx] if confidence >= config.PAKISTANI_COLOR_MIN_CONF else None,
        "color_confidence": round(confidence, 4),
    }


def predict_vehicle_type(image_path: str) -> dict:
    """Use the optional Pakistan classifier; null lets Pipeline 1 remain the fallback."""
    img = _load_image(image_path)
    if img is None or not os.path.isfile(config.PAKISTANI_TYPE_MODEL_PATH):
        return {"vehicle_type": None, "vehicle_type_confidence": None}
    label, confidence, _, _ = _predict_pakistani(img, "vehicle_type")
    aliases = {
        "motorcycle": "bike", "motorbike": "bike", "three_wheeler": "rickshaw",
        "auto_rickshaw": "rickshaw", "other_vehicle": "other",
    }
    vehicle_type = aliases.get(label.strip().lower(), label.strip().lower())
    allowed = {"car", "rickshaw", "htv", "van", "pickup", "bike", "bus", "truck"}
    if vehicle_type not in allowed or confidence < config.PAKISTANI_TYPE_MIN_CONF:
        vehicle_type = None
    return {"vehicle_type": vehicle_type, "vehicle_type_confidence": round(confidence, 4)}


def predict(image_path: str) -> dict:
    """Prefer Pakistan fine-tuned make/model weights, otherwise use the baseline."""
    img = _load_image(image_path)
    if img is None:
        return {"make": None, "make_confidence": None, "model": None, "model_confidence": None}
    if os.path.isfile(config.PAKISTANI_MAKE_MODEL_PATH):
        label, confidence, probs, idx_to_class = _predict_pakistani(img, "make_model")
        make, model, _generation = _split_make_model_label(label)
        make_confidence = confidence
        if make:
            make_confidence = sum(
                float(probs[index])
                for index, class_name in idx_to_class.items()
                if _split_make_model_label(class_name)[0] == make
            )
        return {
            "make": make if make_confidence >= config.PAKISTANI_MAKE_MIN_CONF else None,
            "make_confidence": round(make_confidence, 4),
            "model": model if confidence >= config.PAKISTANI_MAKE_MIN_CONF else None,
            "model_confidence": round(confidence, 4),
        }

    net, device = M.get_model()
    probs = _softmax_probs(net, device, _make_transform(img))
    idx = int(torch.argmax(probs).item())
    mappings = M.get_label_mappings()
    make = mappings[idx].get("make") or None
    make_conf = sum(float(probs[i]) for i, mapping in enumerate(mappings) if mapping.get("make") == make)
    confidence = float(probs[idx])
    if confidence < config.PAKISTANI_MAKE_MIN_CONF:
        return {"make": None, "make_confidence": round(make_conf, 4),
                "model": None, "model_confidence": round(confidence, 4)}
    return {"make": make, "make_confidence": round(make_conf, 4),
            "model": mappings[idx].get("model") or None, "model_confidence": round(confidence, 4)}


def predict_damage(image_path: str) -> dict:
    """Return the top-1 damage (Ultralytics YOLO). No damage -> nulls."""
    if _load_image(image_path) is None:
        return {"damage": None, "damage_confidence": None}
    net = M.get_damage_model()
    result = net.predict(image_path, conf=config.DAMAGE_CONF, verbose=False)[0]
    if len(result.boxes) == 0:
        return {"damage": None, "damage_confidence": None}
    best = max(result.boxes, key=lambda b: float(b.conf))
    return {"damage": net.names[int(best.cls)], "damage_confidence": round(float(best.conf), 4)}
