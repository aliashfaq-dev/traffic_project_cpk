"""Snapshot storage (local fallback + S3-compatible) and Neon event writer.

Insert matches pipeline_1/sql/schema.sql.  New columns (model_version,
track_id, plate_candidates, fine_vehicle_type, analysis) come from
sql/001_rfdetr_event_fields.sql; if that migration has not been applied the
writer falls back to the legacy column set and keeps the extras inside
``analysis`` JSON — but analysis itself is an existing column, so model
version/candidates are never lost.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger("cpk_rfdetr.storage")

_INSERT_NEW = """
INSERT INTO events (event_id, camera_id, event_time, event_date, vehicle_type,
  number_plate, number_plate_confidence, plate_detection_confidence,
  snapshot_vehicle, snapshot_number_plate, snapshot_context, plate_status,
  storage, s3_bucket, vehicle_key, plate_key, context_key, run_id,
  analysis_status, analysis, model_version, track_id, plate_candidates,
  fine_vehicle_type)
VALUES (%(event_id)s,%(camera_id)s,%(event_time)s,%(event_date)s,%(vehicle_type)s,
  %(number_plate)s,%(number_plate_confidence)s,%(plate_detection_confidence)s,
  %(snapshot_vehicle)s,%(snapshot_number_plate)s,%(snapshot_context)s,%(plate_status)s,
  %(storage)s,%(s3_bucket)s,%(vehicle_key)s,%(plate_key)s,%(context_key)s,%(run_id)s,
  %(analysis_status)s,%(analysis)s,%(model_version)s,%(track_id)s,%(plate_candidates)s,
  %(fine_vehicle_type)s)
ON CONFLICT DO NOTHING
"""

_INSERT_LEGACY = """
INSERT INTO events (event_id, camera_id, event_time, event_date, vehicle_type,
  number_plate, number_plate_confidence, plate_detection_confidence,
  snapshot_vehicle, snapshot_number_plate, snapshot_context, plate_status,
  storage, s3_bucket, vehicle_key, plate_key, context_key, run_id,
  analysis_status, analysis)
VALUES (%(event_id)s,%(camera_id)s,%(event_time)s,%(event_date)s,%(vehicle_type)s,
  %(number_plate)s,%(number_plate_confidence)s,%(plate_detection_confidence)s,
  %(snapshot_vehicle)s,%(snapshot_number_plate)s,%(snapshot_context)s,%(plate_status)s,
  %(storage)s,%(s3_bucket)s,%(vehicle_key)s,%(plate_key)s,%(context_key)s,%(run_id)s,
  %(analysis_status)s,%(analysis)s)
ON CONFLICT DO NOTHING
"""


class SnapshotStore:
    def __init__(self, local_dir: Path, s3_bucket: str = "",
                 s3_endpoint_url: str = "", s3_region: str = "us-east-2"):
        self.local_dir = Path(local_dir)
        self.local_dir.mkdir(parents=True, exist_ok=True)
        self.s3_bucket = s3_bucket
        self._s3 = None
        if s3_bucket:
            try:
                import boto3
                self._s3 = boto3.client("s3", endpoint_url=s3_endpoint_url or None,
                                        region_name=s3_region)
            except Exception as exc:  # local fallback, never crash the worker
                log.warning("S3 unavailable (%s); using local snapshots", exc)

    @property
    def storage_kind(self) -> str:
        return "s3" if self._s3 else "local"

    def save_jpeg(self, image_rgb, filename: str) -> tuple[str, str | None]:
        """Returns (basename, s3_key_or_None). Always writes local copy first
        (pipeline_2 reads output/snapshots), then uploads if S3 configured."""
        import cv2
        import numpy as np

        path = self.local_dir / filename
        bgr = cv2.cvtColor(np.asarray(image_rgb), cv2.COLOR_RGB2BGR)
        if not cv2.imwrite(str(path), bgr, [cv2.IMWRITE_JPEG_QUALITY, 88]):
            raise IOError(f"failed to write snapshot {path}")
        key = None
        if self._s3:
            key = f"snapshots/{filename}"
            try:
                self._s3.upload_file(str(path), self.s3_bucket, key,
                                     ExtraArgs={"ContentType": "image/jpeg"})
            except Exception as exc:
                log.warning("S3 upload failed for %s (%s); local copy kept",
                            filename, exc)
                key = None
        return filename, key


class EventWriter:
    def __init__(self, database_url: str, dry_run: bool = False):
        self.database_url = database_url
        self.dry_run = dry_run
        self._conn = None
        self._use_new_columns = True

    def _connect(self):
        if self._conn is None or self._conn.closed:
            import psycopg
            self._conn = psycopg.connect(self.database_url, autocommit=True)
        return self._conn

    def ensure_run(self, run_id: str, camera_id: str) -> None:
        if self.dry_run or not self.database_url:
            return
        try:
            with self._connect().cursor() as cur:
                cur.execute(
                    "INSERT INTO runs (run_id, camera_id, source, status) "
                    "VALUES (%s,%s,'rfdetr-medium','running') "
                    "ON CONFLICT (run_id) DO NOTHING", (run_id, camera_id))
        except Exception as exc:
            log.warning("run row not created: %s", exc)

    def insert(self, event: dict) -> bool:
        params = dict(event)
        params["analysis"] = json.dumps(event["analysis"])
        params["plate_candidates"] = json.dumps(event["plate_candidates"])
        if self.dry_run or not self.database_url:
            log.info("dry-run event %s plate=%s type=%s make=%s model=%s colour=%s",
                     event["event_id"], event["number_plate"],
                     event["vehicle_type"], event["analysis"].get("make"),
                     event["analysis"].get("model"),
                     event["analysis"].get("colour"))
            return True
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(_INSERT_NEW if self._use_new_columns else _INSERT_LEGACY,
                            params)
            return True
        except Exception as exc:
            if self._use_new_columns and "column" in str(exc).lower():
                log.warning("rfdetr migration not applied (%s); legacy insert", exc)
                self._use_new_columns = False
                with conn.cursor() as cur:
                    cur.execute(_INSERT_LEGACY, params)
                return True
            log.error("event insert failed %s: %s", event["event_id"], exc)
            self._conn = None
            return False
