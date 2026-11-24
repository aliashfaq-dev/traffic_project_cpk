"""
inference.py — preprocess image, run inference, return {make, model}.
"""

import os
import torch
from PIL import Image
from torchvision import transforms
import model as M

SUPPORTED = {".jpg", ".jpeg", ".png"}

_transform = transforms.Compose([
    transforms.Resize((M.IMAGE_SIZE, M.IMAGE_SIZE)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406],
                         std=[0.229, 0.224, 0.225]),
])


def predict(image_path: str) -> dict:
    """
    Run inference on a cropped car image.
    Returns {"make": str|None, "model": str|None}.
    """
    ext = os.path.splitext(image_path)[1].lower()
    if not os.path.isfile(image_path) or ext not in SUPPORTED:
        return {"make": None, "model": None}

    try:
        img = Image.open(image_path).convert("RGB")
    except Exception:
        return {"make": None, "model": None}

    tensor = _transform(img).unsqueeze(0)          # [1, 3, 300, 300]
    net, device = M.get_model()
    tensor = tensor.to(device)

    with torch.no_grad():
        logits = net(tensor)                        # [1, 196]

    idx = int(torch.argmax(logits, dim=1).item())
    raw = M.decode(idx)
    return {"make": raw["make"], "model": raw["model"]}  # year dropped
