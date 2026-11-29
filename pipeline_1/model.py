"""Load-once model helpers."""

from __future__ import annotations

from pathlib import Path


VEHICLE_MODEL = "yolo11m.pt"
PLATE_DETECTOR_MODEL = "yolo-v9-s-608-license-plate-end2end"
OCR_MODEL = "cct-s-v2-global-model"


def get_models_dir(base_dir: Path) -> Path:
    models = base_dir / "models"
    models.mkdir(parents=True, exist_ok=True)
    return models


def get_vehicle_model(models_dir: Path) -> Path:
    model = models_dir / VEHICLE_MODEL
    if not model.exists():
        raise FileNotFoundError(
            f"Missing vehicle model: {model}. Place yolo11m.pt in models/ or run the setup script."
        )
    return model


def get_plate_models() -> tuple[str, str]:
    return PLATE_DETECTOR_MODEL, OCR_MODEL
