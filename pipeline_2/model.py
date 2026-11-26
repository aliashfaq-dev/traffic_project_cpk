"""
model.py — load both checkpoints once; expose models + class-label info.
"""

import torch
import timm

MAKE_MODEL_CHECKPOINT = "models/efficientnet_b3_stanford300_augv2_best.pt"
COLOR_CHECKPOINT = "models/best_model.pth"
DAMAGE_CHECKPOINT = "models/car_damage.pt"

MAKE_IMAGE_SIZE = 300    # TwinCar EfficientNet-B3
COLOR_IMAGE_SIZE = 380   # EfficientNet-B4

# Color classes (alphabetical order; checkpoint config merges "tan" -> "beige")
COLOR_CLASSES = [
    "beige", "black", "blue", "brown", "gold", "green", "grey",
    "orange", "pink", "purple", "red", "silver", "white", "yellow",
]

_make_model = None     # (net, device)
_color_model = None    # (net, device)
_damage_model = None   # ultralytics YOLO
_label_mappings = None  # list of {make, model, year}


def get_device():
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def get_model():
    """Make/model model — return (net, device), loading once."""
    global _make_model, _label_mappings
    if _make_model is None:
        device = get_device()
        ckpt = torch.load(MAKE_MODEL_CHECKPOINT, map_location=device)
        _label_mappings = ckpt["label_mappings"]   # [{make, model, year}, ...]
        net = timm.create_model(ckpt["backbone"], pretrained=False,
                                num_classes=ckpt["num_classes"])
        net.load_state_dict(ckpt["model_state_dict"], strict=True)
        net.to(device).eval()
        _make_model = (net, device)
    return _make_model


def get_color_model():
    """Color model — return (net, device), loading once."""
    global _color_model
    if _color_model is None:
        device = get_device()
        ckpt = torch.load(COLOR_CHECKPOINT, map_location=device)
        cfg = ckpt["config"]
        net = timm.create_model(cfg["model_name"], pretrained=False,
                                num_classes=cfg["num_classes"],
                                drop_rate=cfg.get("drop_rate", 0.0))
        net.load_state_dict(ckpt["model_state_dict"], strict=True)
        net.to(device).eval()
        _color_model = (net, device)
    return _color_model


def get_label_mappings():
    """Return [{make, model, year}, ...] for the 196 make/model classes."""
    get_model()
    return _label_mappings


def get_damage_model():
    """Damage detector (Ultralytics YOLO) — load once."""
    global _damage_model
    if _damage_model is None:
        from ultralytics import YOLO
        _damage_model = YOLO(DAMAGE_CHECKPOINT)
    return _damage_model
