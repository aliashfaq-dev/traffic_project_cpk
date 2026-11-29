"""DB-driven supervisor entry point with local test compatibility."""

from __future__ import annotations

import argparse
import json
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Dict, Iterable

from db import Database, mask_database_url


ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "cache" / "cameras.cache.json"


def reconcile_cameras(desired: Iterable[dict], active: Dict[str, subprocess.Popen]):
    desired_by_id = {camera["camera_id"]: camera for camera in desired}
    for camera_id in list(active):
        if camera_id not in desired_by_id:
            active[camera_id].terminate()
            del active[camera_id]
    for camera_id, camera in desired_by_id.items():
        process = active.get(camera_id)
        if process is None:
            continue
        if process.poll() is not None:
            del active[camera_id]


def read_cached_cameras() -> list[dict]:
    if not CACHE.exists():
        return []
    try:
        value = json.loads(CACHE.read_text(encoding="utf-8"))
        return value if isinstance(value, list) else []
    except Exception:
        return []


def cache_cameras(cameras: Iterable[dict]) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(list(cameras), ensure_ascii=False, indent=2), encoding="utf-8")


def check_system() -> int:
    failures = []
    db = Database()
    if db.database_url:
        try:
            db.apply_schema()
            db.ensure_partitions()
            print(f"[CHECK] OK database={mask_database_url(db.database_url)}")
        except Exception as exc:
            failures.append(f"database: {exc}")
            print(f"[CHECK] FAIL database={mask_database_url(db.database_url)}")
    else:
        failures.append("DATABASE_URL")
        print("[CHECK] FAIL database DATABASE_URL is not set")

    models = ROOT / "models"
    for name in ("yolo11m.pt", "yolo11n.pt"):
        if (models / name).exists():
            print(f"[CHECK] OK model {name}")
        elif name == "yolo11n.pt":
            print(f"[CHECK] FAIL model {name}")
            failures.append(f"model {name}")
    try:
        import cv2
        print("[CHECK] OK OpenCV")
    except Exception as exc:
        failures.append(f"opencv: {exc}")
        print("[CHECK] FAIL OpenCV")
    disk = __import__("shutil").disk_usage(ROOT)
    print(f"[CHECK] OK disk_free_gb={disk.free / (1024**3):.2f}")
    return 1 if failures else 0


def local_run(args: argparse.Namespace) -> int:
    import run
    sys.argv = [str(ROOT / "run.py")]
    if args.source:
        sys.argv += ["--source", args.source]
    if args.loop_file:
        sys.argv.append("--loop-file")
    if args.plate_format:
        sys.argv += ["--plate-format", args.plate_format]
    if args.no_preview:
        sys.argv.append("--no-preview")
    if args.max_minutes:
        sys.argv += ["--max-minutes", str(args.max_minutes)]
    run.main()
    return 0


def supervise(db: Database, poll_seconds: float = 15.0) -> int:
    active: Dict[str, subprocess.Popen] = {}
    stop = threading.Event()

    def handle_stop(signum, frame):
        stop.set()
        for process in active.values():
            process.terminate()

    signal.signal(signal.SIGINT, handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)

    while not stop.is_set():
        cameras = []
        try:
            cameras = db.read_cameras()
            cache_cameras(cameras)
        except Exception as exc:
            print(f"[SUPERVISOR] DB unavailable: {exc}; using cache")
            cameras = read_cached_cameras()

        reconcile_cameras(cameras, active)
        desired_ids = {camera["camera_id"] for camera in cameras}
        for camera_id in desired_ids:
            if camera_id in active:
                continue
            camera = next(item for item in cameras if item["camera_id"] == camera_id)
            cmd = [sys.executable, str(ROOT / "run.py")]
            if camera.get("source_type") == "file" and camera.get("file_name"):
                cmd += ["--source", camera["file_name"]]
            elif camera.get("rtsp_url"):
                cmd += ["--source", camera["rtsp_url"]]
            cmd += ["--camera-id", camera_id, "--plate-format", camera.get("plate_format") or "GENERAL"]
            cmd += ["--no-preview"] if True else []
            if camera.get("loop_file"):
                cmd.append("--loop-file")
            active[camera_id] = subprocess.Popen(cmd, cwd=ROOT)
            print(f"[SUPERVISOR] started {camera_id}")
        stop.wait(poll_seconds)
    for process in active.values():
        process.terminate()
    return 0


def parse_args():
    parser = argparse.ArgumentParser(description="Vehicle detection pipeline supervisor")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--source")
    parser.add_argument("--loop-file", action="store_true")
    parser.add_argument("--plate-format", choices=["GENERAL", "UK", "PAKISTAN"])
    parser.add_argument("--no-preview", action="store_true")
    parser.add_argument("--max-minutes", type=float, default=0)
    parser.add_argument("--cpu", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.check:
        return check_system()
    if args.source:
        return local_run(args)
    return supervise(Database())


if __name__ == "__main__":
    raise SystemExit(main())
