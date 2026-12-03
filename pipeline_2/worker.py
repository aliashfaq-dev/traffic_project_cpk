"""Database worker for analyzing pending Pipeline 1 vehicle events."""

import json
import logging
import os
import re
import time
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

import config

log = logging.getLogger("pipeline_2.worker")
ANALYSIS_STAGES = ("color", "make_model", "damage")
P2_VEHICLE_TYPES = ("car", "rickshaw", "htv", "van", "pickup", "bike", "bus", "truck")
P2_MAKE_MODEL_TYPES = {"car"}
P2_DAMAGE_TYPES = {"car", "van", "pickup"}

POLL_SECONDS = max(0.1, float(os.getenv("PIPELINE2_POLL_SECONDS", "1")))
LEASE_SECONDS = max(60, int(os.getenv("PIPELINE2_LEASE_SECONDS", "900")))
MAX_ATTEMPTS = max(1, int(os.getenv("PIPELINE2_MAX_ATTEMPTS", "3")))
SAFE_SNAPSHOT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,255}\.(?:png|jpe?g)", re.IGNORECASE)

_CLAIM_EVENT_SQL = """
WITH candidate AS (
    SELECT event_time, event_id
    FROM public.events
    WHERE vehicle_type = ANY(%s)
      AND (
          analysis_status = 'pending'
          OR (
              analysis_status = 'processing'
              AND COALESCE(analysis_updated_at, created_at)
                  < now() - make_interval(secs => %s)
          )
      )
    ORDER BY created_at, event_time
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
UPDATE public.events AS event
SET analysis_status = 'processing',
    analysis_attempts = event.analysis_attempts + 1,
    analysis_updated_at = now(),
    analysis_error = NULL
FROM candidate
WHERE event.event_time = candidate.event_time
  AND event.event_id = candidate.event_id
RETURNING event.event_id, event.camera_id, event.event_time, event.event_date,
          event.snapshot_vehicle, event.storage, event.s3_bucket, event.vehicle_key,
          event.analysis, event.vehicle_type, event.analysis_stage,
          event.analysis_attempts, event.analysis_updated_at;
"""


def snapshot_path_for_event(camera_id: str, snapshot_vehicle: str) -> Path:
    config.validate_camera_id(camera_id)
    if not SAFE_SNAPSHOT_NAME.fullmatch(snapshot_vehicle):
        raise ValueError("snapshot_vehicle must be a plain PNG or JPEG filename")
    snapshots_dir = (Path(config.OUTPUT_ROOT) / "snapshots").resolve()
    snapshot_path = (snapshots_dir / snapshot_vehicle).resolve()
    if snapshot_path.parent != snapshots_dir:
        raise ValueError("snapshot_vehicle must stay inside the shared snapshots folder")
    return snapshot_path


def download_snapshot_from_s3(event: Dict[str, Any]) -> Path:
    """Download a Pipeline 1 S3 snapshot into this daemon's temporary cache."""
    bucket = event.get("s3_bucket") or os.getenv("S3_BUCKET")
    key = event.get("vehicle_key")
    if not bucket or not key:
        raise ValueError(
            "S3 event is missing s3_bucket or vehicle_key; check Pipeline 1 S3 configuration."
        )

    filename = event.get("snapshot_vehicle") or Path(key).name
    suffix = Path(filename).suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg"}:
        raise ValueError("S3 vehicle snapshot must be a PNG or JPEG file")

    cache_dir = Path(config.OUTPUT_ROOT) / "worker-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix="pipeline2-", suffix=suffix, dir=cache_dir)
    os.close(fd)
    temporary_path = Path(temporary_name)

    try:
        import boto3

        endpoint_url = os.getenv("AWS_ENDPOINT_URL_S3") or None
        client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID") or None,
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY") or None,
            region_name=os.getenv("AWS_REGION", "us-east-2"),
        )
        client.download_file(str(bucket), str(key), str(temporary_path))
        if not temporary_path.is_file() or temporary_path.stat().st_size == 0:
            raise RuntimeError(f"S3 returned an empty vehicle snapshot: s3://{bucket}/{key}")
        return temporary_path
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def claim_next_event(connection: Any, row_factory: Any) -> Optional[Dict[str, Any]]:
    with connection.transaction():
        with connection.cursor(row_factory=row_factory) as cursor:
            cursor.execute(_CLAIM_EVENT_SQL, (list(P2_VEHICLE_TYPES), LEASE_SECONDS))
            return cursor.fetchone()


def acquire_single_worker_lock(connection: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s)) AS acquired;",
            ("pipeline_2_event_worker",),
        )
        if not cursor.fetchone()["acquired"]:
            raise RuntimeError("A Pipeline 2 event worker is already running for this database.")


def _record_failure(connection: Any, event: Dict[str, Any], error: Exception) -> None:
    next_status = "pending" if event["analysis_attempts"] < MAX_ATTEMPTS else "failed"
    message = f"{type(error).__name__}: {error}"[:1000]
    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE public.events
                SET analysis_status = %s,
                    analysis_updated_at = now(),
                    analysis_error = %s
                WHERE event_time = %s
                  AND event_id = %s
                  AND camera_id = %s
                  AND analysis_status = 'processing'
                  AND analysis_updated_at = %s;
                """,
                (
                    next_status,
                    message,
                    event["event_time"],
                    event["event_id"],
                    event["camera_id"],
                    event["analysis_updated_at"],
                ),
            )
            if cursor.rowcount == 0:
                log.warning("Event %s claim expired before failure could be recorded.", event["event_id"])


def _persist_stage(
    connection: Any,
    event: Dict[str, Any],
    stage: str,
    stage_result: Dict[str, Any],
) -> Any:
    final_stage = stage == ANALYSIS_STAGES[-1]
    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE public.events
                SET analysis = COALESCE(analysis, '{}'::jsonb) || %s::jsonb,
                    analysis_stage = %s,
                    analysis_status = %s,
                    analysis_updated_at = now(),
                    analysis_error = NULL
                WHERE event_time = %s
                  AND event_id = %s
                  AND camera_id = %s
                  AND analysis_status = 'processing'
                  AND analysis_updated_at = %s
                RETURNING analysis_updated_at;
                """,
                (
                    json.dumps(stage_result, ensure_ascii=False),
                    stage,
                    "done" if final_stage else "processing",
                    event["event_time"],
                    event["event_id"],
                    event["camera_id"],
                    event["analysis_updated_at"],
                ),
            )
            updated_at = cursor.fetchone()
            if not updated_at:
                raise RuntimeError(
                    f"Event {event['event_id']} claim expired before {stage} could be saved"
                )
            return updated_at["analysis_updated_at"]


def _mark_already_analyzed(connection: Any, event: Dict[str, Any]) -> None:
    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE public.events
                SET analysis_status = 'done',
                    analysis_updated_at = now(),
                    analysis_error = NULL
                WHERE event_time = %s
                  AND event_id = %s
                  AND camera_id = %s
                  AND analysis_status = 'processing'
                  AND analysis_updated_at = %s;
                """,
                (
                    event["event_time"],
                    event["event_id"],
                    event["camera_id"],
                    event["analysis_updated_at"],
                ),
            )
            if cursor.rowcount != 1:
                raise RuntimeError(
                    f"Event {event['event_id']} claim expired before completion could be saved"
                )


def process_event(connection: Any, event: Dict[str, Any]) -> None:
    event_id = event["event_id"]
    camera_id = event["camera_id"]
    snapshot_path: Optional[Path] = None
    downloaded_snapshot = False
    try:
        storage = event.get("storage") or "local"
        if storage == "s3" or (event.get("s3_bucket") and event.get("vehicle_key")):
            # Prefer the durable S3 object when metadata exists, including older rows
            # inserted before the storage column was explicitly set to "s3".
            snapshot_path = download_snapshot_from_s3(event)
            downloaded_snapshot = True
        elif storage == "local":
            snapshot_path = snapshot_path_for_event(camera_id, event["snapshot_vehicle"])
        else:
            raise ValueError(f"Pipeline 2 worker cannot read storage mode {storage!r}")

        if not snapshot_path.is_file():
            raise FileNotFoundError(f"Vehicle snapshot does not exist: {snapshot_path}")

        from main import analyze_color, analyze_damage, analyze_make_model, save_event

        vehicle_type = event.get("vehicle_type")
        if vehicle_type not in P2_VEHICLE_TYPES:
            raise ValueError(f"Event {event_id} has unsupported vehicle type {vehicle_type!r}")
        prior_analysis = event.get("analysis") or {}
        if not isinstance(prior_analysis, dict):
            raise TypeError(f"Event {event_id} has a non-object analysis value")
        result = {
            "color": None,
            "color_confidence": None,
            "make": None,
            "make_confidence": None,
            "model": None,
            "model_confidence": None,
            "damage": None,
            "damage_confidence": None,
            **prior_analysis,
            "event_id": event_id,
            "camera_id": camera_id,
            "image": Path(event["snapshot_vehicle"]).name,
        }
        completed_stage = event.get("analysis_stage") or "pending"
        if completed_stage not in {"pending", *ANALYSIS_STAGES}:
            raise ValueError(f"Event {event_id} has unknown analysis stage {completed_stage!r}")

        stage_functions = {
            "color": analyze_color,
            "make_model": analyze_make_model,
            "damage": analyze_damage,
        }
        next_stage_index = (
            0 if completed_stage == "pending" else ANALYSIS_STAGES.index(completed_stage) + 1
        )
        for stage in ANALYSIS_STAGES[next_stage_index:]:
            if stage == "make_model" and vehicle_type not in P2_MAKE_MODEL_TYPES:
                stage_result = {
                    "make": None,
                    "make_confidence": None,
                    "model": None,
                    "model_confidence": None,
                }
            elif stage == "damage" and vehicle_type not in P2_DAMAGE_TYPES:
                stage_result = {"damage": None, "damage_confidence": None}
            else:
                stage_result = stage_functions[stage](str(snapshot_path), strict=True)
            result.update(stage_result)
            result["analysis_stage"] = stage
            save_event(result, config.results_file_for_event(event_id))
            event["analysis_updated_at"] = _persist_stage(
                connection,
                event,
                stage,
                stage_result,
            )

        if completed_stage == ANALYSIS_STAGES[-1]:
            result["analysis_stage"] = completed_stage
            save_event(result, config.results_file_for_event(event_id))
            _mark_already_analyzed(connection, event)
        log.info("Analysis saved for event=%s camera=%s", event_id, camera_id)
    except Exception as exc:
        log.exception("Analysis failed for event=%s camera=%s", event_id, camera_id)
        _record_failure(connection, event, exc)
    finally:
        if downloaded_snapshot and snapshot_path is not None:
            snapshot_path.unlink(missing_ok=True)


def run_worker() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is required to run the Pipeline 2 event worker")

    import psycopg
    from psycopg.rows import dict_row

    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    log.info("Pipeline 2 event worker started; polling every %.1fs.", POLL_SECONDS)
    while True:
        try:
            with psycopg.connect(database_url, row_factory=dict_row, autocommit=True) as connection:
                acquire_single_worker_lock(connection)
                while True:
                    event = claim_next_event(connection, dict_row)
                    if event is None:
                        time.sleep(POLL_SECONDS)
                        continue
                    process_event(connection, event)
        except psycopg.Error:
            log.exception("PostgreSQL worker operation failed; reconnecting after 5 seconds.")
            time.sleep(5)


if __name__ == "__main__":
    run_worker()
