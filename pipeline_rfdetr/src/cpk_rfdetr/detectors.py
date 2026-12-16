"""RF-DETR adapters (vehicle Medium + plate Nano) and fast-plate-ocr.

All heavy imports are lazy so unit tests and config checks run without
torch/rfdetr installed.  No Ultralytics/YOLO anywhere in this path (AGPL).

RF-DETR predict() takes an RGB image and returns supervision.Detections
directly; fine-tuned class names come from detections.data["class_name"].
"""
from __future__ import annotations

from dataclasses import dataclass

from .plate import PlateCandidate
from .taxonomy import normalize_detector_label


@dataclass
class Detection:
    box: tuple[float, float, float, float]  # xyxy, frame coords
    confidence: float
    fine_type: str | None
    class_name: str | None


def _to_detections(raw, offset=(0.0, 0.0)) -> list[Detection]:
    out = []
    if raw is None or len(raw) == 0:
        return out
    names = []
    try:
        names = list(raw.data.get("class_name", []))
    except Exception:
        names = []
    for i in range(len(raw)):
        name = names[i] if i < len(names) else None
        xyxy = raw.xyxy[i]
        out.append(Detection(
            box=(float(xyxy[0]) + offset[0], float(xyxy[1]) + offset[1],
                 float(xyxy[2]) + offset[0], float(xyxy[3]) + offset[1]),
            confidence=float(raw.confidence[i]) if raw.confidence is not None else 0.0,
            fine_type=normalize_detector_label(name),
            class_name=name))
    return out


class VehicleDetector:
    """RF-DETR Medium; fine-tuned checkpoint if given, else COCO fallback."""

    def __init__(self, checkpoint: str = "", conf: float = 0.35):
        from rfdetr import RFDETRMedium

        self.conf = conf
        self.fine_tuned = bool(checkpoint)
        self.model = RFDETRMedium(pretrain_weights=checkpoint) if checkpoint \
            else RFDETRMedium()

    def predict(self, frame_rgb) -> list[Detection]:
        raw = self.model.predict(frame_rgb, threshold=self.conf)
        detections = _to_detections(raw)
        # COCO fallback has no rickshaw/pickup/van classes; keep only vehicles.
        return [d for d in detections if d.fine_type is not None]


class PlateDetector:
    """RF-DETR Nano on vehicle crops. Without a fine-tuned plate checkpoint
    this uses the COCO-pretrained Nano, which does NOT know plates — it will
    simply find nothing useful. Train it (scripts/train_plate_detector.py)
    or set CPK_PLATE_CHECKPOINT before expecting plate reads."""

    def __init__(self, checkpoint: str = "", conf: float = 0.35):
        from rfdetr import RFDETRNano

        self.conf = conf
        self.fine_tuned = bool(checkpoint)
        self.model = RFDETRNano(pretrain_weights=checkpoint) if checkpoint \
            else RFDETRNano()

    def predict_crop(self, crop_rgb, offset=(0.0, 0.0)) -> list[Detection]:
        raw = self.model.predict(crop_rgb, threshold=self.conf)
        return _to_detections(raw, offset=offset)


class PlateOCR:
    """fast-plate-ocr CCT-S v2 (global hub model or fine-tuned ONNX)."""

    def __init__(self, hub_model: str = "cct-s-v2-global-model",
                 onnx_path: str = "", config_path: str = "", device: str = "auto"):
        from fast_plate_ocr import LicensePlateRecognizer

        if onnx_path:
            if not config_path:
                raise ValueError("CPK_PLATE_OCR_CONFIG (plate_config.yaml) is "
                                 "required with a fine-tuned ONNX model")
            self.recognizer = LicensePlateRecognizer(
                onnx_model_path=onnx_path, plate_config_path=config_path,
                device=device)
        else:
            self.recognizer = LicensePlateRecognizer(hub_model, device=device)

    def read(self, plate_crop_rgb, plate_width_px: int,
             detector_conf: float) -> PlateCandidate | None:
        preds = self.recognizer.run([plate_crop_rgb], return_confidence=True)
        if not preds:
            return None
        pred = preds[0]
        char_probs = getattr(pred, "char_probs", None)
        confidence = float(sum(char_probs) / len(char_probs)) if char_probs else 0.0
        return PlateCandidate(text=pred.plate or "", confidence=confidence,
                              plate_width_px=int(plate_width_px),
                              detector_conf=detector_conf)


class ByteTracker:
    """Supervision Detections + trackers ByteTrackTracker."""

    def __init__(self, lost_track_buffer: int = 30, activation_threshold: float = 0.35):
        from trackers import ByteTrackTracker

        try:
            self.tracker = ByteTrackTracker(
                lost_track_buffer=lost_track_buffer,
                track_activation_threshold=activation_threshold)
        except TypeError:
            self.tracker = ByteTrackTracker()

    def update(self, detections: list[Detection], timestamp: float):
        """Returns list of (track_id, Detection); track_id -1 = unmatched."""
        import numpy as np
        import supervision as sv

        if not detections:
            empty = sv.Detections.empty()
            try:
                self.tracker.update(empty, timestamp=timestamp)
            except TypeError:
                self.tracker.update(empty)
            return []
        sv_det = sv.Detections(
            xyxy=np.array([d.box for d in detections], dtype=np.float32),
            confidence=np.array([d.confidence for d in detections], dtype=np.float32),
            class_id=np.zeros(len(detections), dtype=int),
            data={"index": np.arange(len(detections))})
        try:
            tracked = self.tracker.update(sv_det, timestamp=timestamp)
        except TypeError:
            tracked = self.tracker.update(sv_det)
        out = []
        indices = list(tracked.data.get("index", range(len(tracked))))
        for row, idx in enumerate(indices):
            track_id = int(tracked.tracker_id[row]) \
                if tracked.tracker_id is not None else -1
            out.append((track_id, detections[int(idx)]))
        return out
