"""Local and optional S3 snapshot storage."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


class Storage:
    def __init__(self, backend: str = "local", snapshot_dir: Optional[Path] = None, s3_bucket: Optional[str] = None):
        self.backend = backend
        self.snapshot_dir = Path(snapshot_dir) if snapshot_dir else Path(__file__).resolve().parent / "snapshots"
        self.s3_bucket = s3_bucket

    def save_event(self, event: dict, vehicle_image, plate_image=None) -> dict:
        event_id = event["event_id"]
        camera_id = event["camera_id"]
        event_time = event.get("event_time")
        if isinstance(event_time, str):
            event_time = datetime.fromisoformat(event_time.replace("Z", "+00:00"))
        event_time = event_time or datetime.now(timezone.utc)
        date = event_time.strftime("%Y-%m-%d")
        relative = Path(camera_id) / date / event_id
        directory = self.snapshot_dir / relative
        directory.mkdir(parents=True, exist_ok=True)

        import cv2
        vehicle_path = directory / "vehicle.png"
        plate_path = directory / "plate.png"
        cv2.imwrite(str(vehicle_path), vehicle_image)
        if plate_image is not None:
            cv2.imwrite(str(plate_path), plate_image)

        event["storage"] = "local"
        event["vehicle_key"] = str(relative / "vehicle.png").replace("\\", "/")
        event["plate_key"] = str(relative / "plate.png").replace("\\", "/") if plate_image is not None else None
        event["snapshot_vehicle"] = str(relative / "vehicle.png").replace("\\", "/")
        event["snapshot_number_plate"] = event["plate_key"] if plate_image is not None else None
        (directory / "event.json").write_text(json.dumps(event, ensure_ascii=False, indent=2), encoding="utf-8")
        return event
