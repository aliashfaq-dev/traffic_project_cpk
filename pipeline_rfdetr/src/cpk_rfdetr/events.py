"""Track aggregation + event building matching pipeline_1/sql/schema.sql.

One deduped event per track.  event_id is deterministic
(camera + track + start time) in the schema's YYYYMMDD_XXXXXXXX format, so
re-emitting the same track is idempotent via ON CONFLICT DO NOTHING.
"""
from __future__ import annotations

import hashlib
import string
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .classifier import AttributeResult
from .plate import PlateCandidate, PlateVote, vote_plate
from .taxonomy import to_db_vehicle_type
from .voting import crop_quality

_B36 = string.digits + string.ascii_uppercase


def deterministic_event_id(camera_id: str, track_id: int, started_at: datetime) -> str:
    digest = hashlib.sha256(
        f"{camera_id}|{track_id}|{started_at.isoformat()}".encode()).digest()
    n = int.from_bytes(digest[:6], "big")
    suffix = ""
    for _ in range(8):
        suffix = _B36[n % 36] + suffix
        n //= 36
    return f"{started_at:%Y%m%d}_{suffix}"


@dataclass
class CropObservation:
    quality: float
    brightness: float = 128.0
    classifier_probs: dict | None = None   # {head: {label: prob}}
    image: object = None                   # numpy crop, kept only for best few


@dataclass
class TrackState:
    camera_id: str
    track_id: int
    started_at: datetime
    last_seen_at: datetime
    detector_fine_type: str | None = None
    detector_conf: float = 0.0
    frames: int = 0
    crops: list[CropObservation] = field(default_factory=list)
    plate_candidates: list[PlateCandidate] = field(default_factory=list)
    plate_detected: bool = False
    best_snapshot: object = None
    best_snapshot_quality: float = -1.0
    plate_snapshot: object = None

    def observe(self, when: datetime, fine_type: str | None, conf: float,
                box, frame_shape, crop=None, brightness: float = 128.0,
                max_crops: int = 8) -> CropObservation:
        self.last_seen_at = when
        self.frames += 1
        if conf >= self.detector_conf and fine_type:
            self.detector_fine_type, self.detector_conf = fine_type, conf
        fh, fw = frame_shape[:2]
        quality = crop_quality(box[2] - box[0], box[3] - box[1], fw, fh)
        obs = CropObservation(quality=quality, brightness=brightness, image=crop)
        self.crops.append(obs)
        self.crops.sort(key=lambda c: c.quality, reverse=True)
        del self.crops[max_crops:]
        if crop is not None and quality > self.best_snapshot_quality:
            self.best_snapshot, self.best_snapshot_quality = crop, quality
        return obs


def build_event(track: TrackState, attributes: AttributeResult | None,
                plate: PlateVote, snapshot_vehicle: str,
                snapshot_plate: str | None, storage: str,
                s3_bucket: str | None, vehicle_key: str | None,
                plate_key: str | None, run_id: str | None,
                model_version: str) -> dict:
    fine_type = (attributes.fine_vehicle_type if attributes else None) \
        or track.detector_fine_type
    analysis = attributes.to_analysis() if attributes else {}
    analysis.update({
        "model_version": model_version,
        "track_id": track.track_id,
        "detector_fine_vehicle_type": track.detector_fine_type,
        "detector_confidence": round(track.detector_conf, 4),
        "plate_candidates": plate.candidates,
        "classifier_votes": attributes.votes if attributes else {},
        "pipeline": "rfdetr-medium",
    })
    event_time = track.started_at.astimezone(timezone.utc)
    return {
        "event_id": deterministic_event_id(track.camera_id, track.track_id, event_time),
        "camera_id": track.camera_id,
        "event_time": event_time,
        "event_date": event_time.date(),
        "vehicle_type": to_db_vehicle_type(fine_type),
        "fine_vehicle_type": fine_type,
        "number_plate": plate.plate,
        "number_plate_confidence": plate.confidence or None,
        "plate_detection_confidence": max(
            (c["detector_conf"] for c in plate.candidates), default=None),
        "plate_status": plate.status,
        "snapshot_vehicle": snapshot_vehicle,
        "snapshot_number_plate": snapshot_plate,
        "snapshot_context": None,
        "storage": storage,
        "s3_bucket": s3_bucket,
        "vehicle_key": vehicle_key,
        "plate_key": plate_key,
        "context_key": None,
        "run_id": run_id,
        "track_id": track.track_id,
        "model_version": model_version,
        "plate_candidates": plate.candidates,
        # Classifier ran (even if it abstained) -> done, so pipeline_2 does
        # not overwrite with its baseline. No classifier -> pending.
        "analysis_status": "done" if attributes is not None else "pending",
        "analysis": analysis,
    }


def finalize_plate(track: TrackState, min_conf: float, min_width_px: int) -> PlateVote:
    return vote_plate(track.plate_candidates, min_conf=min_conf,
                      min_width_px=min_width_px,
                      plate_detected=track.plate_detected,
                      assessable=track.frames >= 2)
