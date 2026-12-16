"""timm multi-head classifier: make / model / type / colour.

This is Ali's core outcome, so the design is conservative:
- separate heads per attribute, each temperature-calibrated at training time;
- multi-frame voting over the track's best crops (see voting.py);
- abstention (unknown) below threshold/margin — never guess;
- make/model consistency check: if the make head and the model head disagree
  on the make, the model is dropped (make may survive on its own);
- when the type head abstains, the detector's vehicle type is preserved
  (existing pipeline behaviour from feature/pakistani-vehicle-ai).

No checkpoint -> predict() returns None for every head and the event stays
analysis_status='pending' so pipeline_2 can still fill it.  A COCO/ImageNet
pretrained backbone alone is NOT a Karachi make/model classifier; do not
ship its guesses.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .taxonomy import COLOURS, FINE_VEHICLE_TYPES, MAKES, MODEL_LABELS, split_make_model
from .voting import VoteResult, vote

HEADS = ("make", "model", "type", "colour")
DEFAULT_LABELS = {"make": MAKES, "model": MODEL_LABELS,
                  "type": FINE_VEHICLE_TYPES, "colour": COLOURS}


@dataclass
class AttributeResult:
    make: str | None = None
    make_confidence: float | None = None
    model: str | None = None
    model_confidence: float | None = None
    fine_vehicle_type: str | None = None
    type_confidence: float | None = None
    colour: str | None = None
    colour_confidence: float | None = None
    abstained: list[str] = field(default_factory=list)
    votes: dict = field(default_factory=dict)

    def to_analysis(self) -> dict:
        return {
            "make": self.make, "make_confidence": self.make_confidence,
            "model": self.model, "model_confidence": self.model_confidence,
            "colour": self.colour, "color": self.colour,
            "colour_confidence": self.colour_confidence,
            "color_confidence": self.colour_confidence,
            "fine_vehicle_type": self.fine_vehicle_type,
            "vehicle_type_confidence": self.type_confidence,
            "classifier_abstained": self.abstained,
        }


def combine_votes(per_crop: list[dict[str, dict[str, float]]],
                  weights: list[float], thresholds: dict[str, float],
                  min_margin: float = 0.08,
                  detector_fine_type: str | None = None) -> AttributeResult:
    """per_crop: [{head: {label: prob}}] for each best crop of the track."""
    result = AttributeResult()
    if not per_crop:
        result.abstained = list(HEADS)
        result.fine_vehicle_type = detector_fine_type
        return result
    votes: dict[str, VoteResult] = {}
    for head in HEADS:
        dicts = [c[head] for c in per_crop if c.get(head)]
        w = [weights[i] for i, c in enumerate(per_crop) if c.get(head)]
        votes[head] = vote(dicts, w, min_conf=thresholds.get(head, 0.55),
                           min_margin=min_margin)
        result.votes[head] = {"label": votes[head].label,
                              "confidence": votes[head].confidence,
                              "margin": votes[head].margin,
                              "n_votes": votes[head].n_votes,
                              "top": votes[head].distribution}
        if votes[head].label is None:
            result.abstained.append(head)

    result.make, result.make_confidence = votes["make"].label, votes["make"].confidence
    model_make, model_name = split_make_model(votes["model"].label)
    result.model_confidence = votes["model"].confidence
    if votes["model"].label and (result.make is None or result.make == model_make):
        result.model = model_name
        if result.make is None:  # model head alone can still name the make
            result.make, result.make_confidence = model_make, votes["model"].confidence
            if "make" in result.abstained:
                result.abstained.remove("make")
    elif votes["model"].label:
        # Make/model disagreement: drop the model, keep the make.
        if "model" not in result.abstained:
            result.abstained.append("model")

    result.fine_vehicle_type = votes["type"].label or detector_fine_type
    result.type_confidence = votes["type"].confidence
    result.colour, result.colour_confidence = votes["colour"].label, votes["colour"].confidence
    return result


def build_timm_model(backbone: str = "convnext_tiny", labels: dict | None = None,
                     pretrained: bool = False):
    """Create the multi-head module (torch/timm imported lazily).

    Checkpoint format (saved by scripts/train_classifier.py):
    {backbone, labels, temperatures, thresholds, state_dict, metrics}
    """
    import timm
    import torch
    from torch import nn

    labels = labels or DEFAULT_LABELS

    class MultiHead(nn.Module):
        def __init__(self):
            super().__init__()
            self.backbone = timm.create_model(backbone, pretrained=pretrained,
                                              num_classes=0)
            feat = self.backbone.num_features
            self.heads = nn.ModuleDict(
                {h: nn.Linear(feat, len(labels[h])) for h in HEADS})

        def forward(self, x):
            feats = self.backbone(x)
            return {h: head(feats) for h, head in self.heads.items()}

    return MultiHead()


class TimmClassifier:
    def __init__(self, checkpoint_path: str, device: str = "auto"):
        import torch

        self.torch = torch
        self.device = ("cuda" if torch.cuda.is_available() else "cpu") \
            if device == "auto" else device
        ckpt = torch.load(checkpoint_path, map_location=self.device,
                          weights_only=False)
        self.labels = ckpt.get("labels", DEFAULT_LABELS)
        self.temperatures = ckpt.get("temperatures", {})
        self.model = build_timm_model(ckpt.get("backbone", "convnext_tiny"),
                                      self.labels, pretrained=False)
        self.model.load_state_dict(ckpt["state_dict"])
        self.model.to(self.device).eval()
        self.image_size = int(ckpt.get("image_size", 224))

    def predict_crop(self, crop_rgb) -> dict[str, dict[str, float]]:
        """crop_rgb: HxWx3 uint8 numpy array. Returns {head: {label: prob}}."""
        import numpy as np
        from PIL import Image

        img = Image.fromarray(np.asarray(crop_rgb, dtype="uint8")).resize(
            (self.image_size, self.image_size))
        arr = np.asarray(img, dtype="float32") / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype="float32")
        std = np.array([0.229, 0.224, 0.225], dtype="float32")
        tensor = self.torch.from_numpy(
            ((arr - mean) / std).transpose(2, 0, 1)).unsqueeze(0).to(self.device)
        with self.torch.inference_mode():
            logits = self.model(tensor)
        out: dict[str, dict[str, float]] = {}
        for head in HEADS:
            temp = float(self.temperatures.get(head, 1.0)) or 1.0
            probs = self.torch.softmax(logits[head][0] / temp, dim=0).cpu().tolist()
            out[head] = {label: float(p) for label, p in zip(self.labels[head], probs)}
        return out


def softmax_temperature(logits: list[float], temperature: float) -> list[float]:
    scaled = [x / max(temperature, 1e-3) for x in logits]
    m = max(scaled)
    exps = [math.exp(x - m) for x in scaled]
    total = sum(exps)
    return [e / total for e in exps]
