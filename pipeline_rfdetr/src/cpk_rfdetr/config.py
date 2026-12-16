"""Environment-driven configuration. Secrets are read from env only and are
never logged; camera RTSP URLs come from the DB (cameras.rtsp_url) or from
CPK_CAMERA_RTSP_URL for a single-camera pilot, and are masked in logs."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def mask_url(url: str) -> str:
    return re.sub(r"://([^:/@]+):([^@/]+)@", r"://\1:****@", url or "")


@dataclass
class Config:
    # Identity / cameras
    camera_id: str = field(default_factory=lambda: os.environ.get("CPK_CAMERA_ID", "CAM-00001"))
    rtsp_url: str = field(default_factory=lambda: os.environ.get("CPK_CAMERA_RTSP_URL", ""))
    pipeline_id: int = field(default_factory=lambda: _i("PIPELINE_ID", 1))
    instance_id: int = field(default_factory=lambda: _i("INSTANCE_ID", 1))
    sample_fps: float = field(default_factory=lambda: _f("CPK_SAMPLE_FPS", 5.0))
    reconnect_delay_s: float = field(default_factory=lambda: _f("CPK_RECONNECT_DELAY_S", 5.0))

    # Models (paths empty = COCO/global pretrained fallback, baseline only)
    vehicle_checkpoint: str = field(default_factory=lambda: os.environ.get("CPK_VEHICLE_CHECKPOINT", ""))
    plate_checkpoint: str = field(default_factory=lambda: os.environ.get("CPK_PLATE_CHECKPOINT", ""))
    plate_ocr_onnx: str = field(default_factory=lambda: os.environ.get("CPK_PLATE_OCR_ONNX", ""))
    plate_ocr_config: str = field(default_factory=lambda: os.environ.get("CPK_PLATE_OCR_CONFIG", ""))
    plate_ocr_model: str = field(default_factory=lambda: os.environ.get("CPK_PLATE_OCR_MODEL", "cct-s-v2-global-model"))
    classifier_checkpoint: str = field(default_factory=lambda: os.environ.get("CPK_CLASSIFIER_CHECKPOINT", ""))
    device: str = field(default_factory=lambda: os.environ.get("CPK_DEVICE", "auto"))  # auto|cpu|cuda
    model_version: str = field(default_factory=lambda: os.environ.get("CPK_MODEL_VERSION", "rfdetr-medium-v1"))

    # Thresholds
    vehicle_conf: float = field(default_factory=lambda: _f("CPK_VEHICLE_CONF", 0.35))
    plate_conf: float = field(default_factory=lambda: _f("CPK_PLATE_CONF", 0.35))
    min_track_frames: int = field(default_factory=lambda: _i("CPK_MIN_TRACK_FRAMES", 3))
    track_timeout_s: float = field(default_factory=lambda: _f("CPK_TRACK_TIMEOUT_S", 3.0))
    lost_track_buffer: int = field(default_factory=lambda: _i("CPK_LOST_TRACK_BUFFER", 30))
    max_crops_per_track: int = field(default_factory=lambda: _i("CPK_MAX_CROPS_PER_TRACK", 8))
    min_plate_width_px: int = field(default_factory=lambda: _i("CPK_MIN_PLATE_WIDTH_PX", 60))
    plate_min_conf: float = field(default_factory=lambda: _f("CPK_PLATE_MIN_CONF", 0.55))
    # Classifier abstention: unknown rather than wrong.
    type_min_conf: float = field(default_factory=lambda: _f("CPK_TYPE_MIN_CONF", 0.60))
    colour_min_conf: float = field(default_factory=lambda: _f("CPK_COLOUR_MIN_CONF", 0.55))
    colour_night_min_conf: float = field(default_factory=lambda: _f("CPK_COLOUR_NIGHT_MIN_CONF", 0.75))
    make_min_conf: float = field(default_factory=lambda: _f("CPK_MAKE_MIN_CONF", 0.60))
    model_min_conf: float = field(default_factory=lambda: _f("CPK_MODEL_MIN_CONF", 0.55))
    min_margin: float = field(default_factory=lambda: _f("CPK_MIN_MARGIN", 0.08))

    # Storage / DB
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", ""))
    snapshot_dir: Path = field(default_factory=lambda: Path(
        os.environ.get("CPK_SNAPSHOT_DIR", "output/snapshots")))
    s3_bucket: str = field(default_factory=lambda: os.environ.get("S3_BUCKET", ""))
    s3_endpoint_url: str = field(default_factory=lambda: os.environ.get("AWS_ENDPOINT_URL_S3", ""))
    s3_region: str = field(default_factory=lambda: os.environ.get("AWS_REGION", "us-east-2"))
    dry_run: bool = field(default_factory=lambda: os.environ.get("CPK_DRY_RUN", "") == "1")

    def validate(self) -> list[str]:
        problems = []
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", self.camera_id):
            problems.append("CPK_CAMERA_ID has invalid characters")
        if not self.rtsp_url and not self.database_url:
            problems.append("set CPK_CAMERA_RTSP_URL (pilot) or DATABASE_URL (DB-assigned cameras)")
        for name in ("vehicle_conf", "plate_conf", "plate_min_conf"):
            if not 0.0 < getattr(self, name) < 1.0:
                problems.append(f"{name} must be in (0,1)")
        return problems
