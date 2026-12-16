"""Lazy loaders for baseline and optional Pakistan-specific classifiers."""
import os

import timm
import torch

import config

COLOR_CLASSES = [
    "beige", "black", "blue", "brown", "gold", "green", "grey",
    "orange", "pink", "purple", "red", "silver", "white", "yellow",
]

_make_model = None
_color_model = None
_damage_model = None
_label_mappings = None
_pakistani_models = {}


def get_device():
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _require(path):
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Model checkpoint not found: {path}")


def get_model():
    """Existing 196-class baseline make/model model — return (net, device)."""
    global _make_model, _label_mappings
    if _make_model is None:
        _require(config.MAKE_MODEL_PATH)
        device = get_device()
        ckpt = torch.load(config.MAKE_MODEL_PATH, map_location=device)
        _label_mappings = ckpt["label_mappings"]
        net = timm.create_model(ckpt["backbone"], pretrained=False, num_classes=ckpt["num_classes"])
        net.load_state_dict(ckpt["model_state_dict"], strict=True)
        net.to(device).eval()
        _make_model = (net, device)
    return _make_model


def get_color_model():
    """Existing baseline colour model — return (net, device)."""
    global _color_model
    if _color_model is None:
        _require(config.COLOR_MODEL_PATH)
        device = get_device()
        ckpt = torch.load(config.COLOR_MODEL_PATH, map_location=device)
        cfg = ckpt["config"]
        net = timm.create_model(cfg["model_name"], pretrained=False,
                                num_classes=cfg["num_classes"], drop_rate=cfg.get("drop_rate", 0.0))
        net.load_state_dict(ckpt["model_state_dict"], strict=True)
        net.to(device).eval()
        _color_model = (net, device)
    return _color_model


def get_pakistani_model(task):
    """Load an optional checkpoint created by pakistani_vehicle_ai/scripts/train_classifier.py."""
    if task in _pakistani_models:
        return _pakistani_models[task]

    paths = {
        "make_model": config.PAKISTANI_MAKE_MODEL_PATH,
        "color": config.PAKISTANI_COLOR_MODEL_PATH,
        "vehicle_type": config.PAKISTANI_TYPE_MODEL_PATH,
    }
    if task not in paths:
        raise ValueError(f"Unsupported Pakistan classifier task: {task}")
    path = paths[task]
    _require(path)
    device = get_device()
    ckpt = torch.load(path, map_location=device)
    if ckpt.get("task") != task:
        raise ValueError(f"{path} is a {ckpt.get('task')!r} checkpoint, expected {task!r}")
    class_to_idx = ckpt.get("class_to_idx")
    if not isinstance(class_to_idx, dict) or len(class_to_idx) != int(ckpt.get("num_classes", 0)):
        raise ValueError(f"{path} has invalid class_to_idx metadata")
    idx_to_class = {int(index): name for name, index in class_to_idx.items()}
    if set(idx_to_class) != set(range(len(idx_to_class))):
        raise ValueError(f"{path} class indices must be contiguous from zero")
    net = timm.create_model(
        ckpt["model_name"], pretrained=False, num_classes=int(ckpt["num_classes"])
    )
    net.load_state_dict(ckpt["model_state_dict"], strict=True)
    net.to(device).eval()
    loaded = (net, device, ckpt, idx_to_class)
    _pakistani_models[task] = loaded
    return loaded


def get_label_mappings():
    """Return [{make, model, year}, ...] for the existing 196-class baseline."""
    get_model()
    return _label_mappings


def get_damage_model():
    """Damage detector (Ultralytics YOLO) — load once."""
    global _damage_model
    if _damage_model is None:
        _require(config.DAMAGE_MODEL_PATH)
        from ultralytics import YOLO
        _damage_model = YOLO(config.DAMAGE_MODEL_PATH)
    return _damage_model
