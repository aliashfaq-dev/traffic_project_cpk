"""
model.py — load TwinCar EfficientNet-B3 checkpoint once; expose model + label info.
"""

import torch
import timm

CHECKPOINT = "model/efficientnet_b3_stanford300_augv2_best.pt"
_model = None
_label_mappings = None   # list of dicts: {make, model, year}
_class_names = None      # list of raw strings e.g. "Toyota Corolla 2009"
IMAGE_SIZE = 300


def _load():
    global _model, _label_mappings, _class_names
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ckpt = torch.load(CHECKPOINT, map_location=device)

    _label_mappings = ckpt["label_mappings"]   # [{make, model, year}, ...]
    _class_names    = ckpt["class_names"]       # ["Toyota Corolla 2009", ...]
    num_classes     = ckpt["num_classes"]       # 196
    backbone        = ckpt["backbone"]          # "efficientnet_b3"

    net = timm.create_model(backbone, pretrained=False, num_classes=num_classes)
    net.load_state_dict(ckpt["model_state_dict"], strict=True)
    net.to(device)
    net.eval()
    _model = (net, device)


def get_model():
    """Return (net, device), loading once."""
    if _model is None:
        _load()
    return _model


def decode(class_idx: int) -> dict:
    """Return {make, model, year} for a predicted class index."""
    if _label_mappings and class_idx < len(_label_mappings):
        m = _label_mappings[class_idx]
        return {"make": m.get("make") or None,
                "model": m.get("model") or None,
                "year": m.get("year") or None}
    return {"make": None, "model": None, "year": None}
