#!/usr/bin/env python3
"""Run the Medium pipeline on a local video file (no DB writes).

Outputs per-track make/model/type/colour/plate with confidences (JSONL +
summary) and an annotated preview video.  Use it on the Shahrah-e-Faisal
video before/after fine-tuning to compare checkpoints on identical footage.

  CPK_DRY_RUN=1 python scripts/evaluate_video.py --video shahrah.mp4 \
      --out runs/eval_shahrah --sample-fps 5
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--out", default="runs/eval_video")
    ap.add_argument("--sample-fps", type=float, default=5.0)
    ap.add_argument("--camera-id", default="SHAHRAH-E-FAISAL")
    args = ap.parse_args()

    os.environ.setdefault("CPK_DRY_RUN", "1")
    os.environ.setdefault("CPK_CAMERA_RTSP_URL", "file://local")
    os.environ["CPK_CAMERA_ID"] = args.camera_id

    import cv2
    from cpk_rfdetr.config import Config
    from cpk_rfdetr.worker import Worker

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = Config()
    cfg.snapshot_dir = out / "snapshots"
    worker = Worker(cfg)

    events: list[dict] = []
    original_insert = worker.writer.insert

    def capture(event):
        events.append(event)
        return original_insert(event)

    worker.writer.insert = capture

    cap = cv2.VideoCapture(args.video)
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(1, int(round(src_fps / args.sample_fps)))
    writer = cv2.VideoWriter(str(out / "annotated.mp4"),
                             cv2.VideoWriter_fourcc(*"mp4v"),
                             args.sample_fps, (width, height))
    latest: dict[int, object] = {}

    def on_tracked(frame_rgb, tracked):
        latest.clear()
        for track_id, det in tracked:
            latest[track_id] = det

    worker.on_tracked = on_tracked
    start = datetime.now(timezone.utc)
    frame_idx = -1
    while True:
        ok, frame_bgr = cap.read()
        if not ok:
            break
        frame_idx += 1
        if frame_idx % step:
            continue
        ts = frame_idx / src_fps
        worker.process_frame(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB),
                             start + timedelta(seconds=ts))
        annotated = frame_bgr.copy()
        for track_id, det in latest.items():
            x1, y1, x2, y2 = (int(v) for v in det.box)
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 200, 0), 2)
            cv2.putText(annotated, f"#{track_id} {det.fine_type or ''}",
                        (x1, max(0, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, (0, 200, 0), 2)
        writer.write(annotated)
    cap.release()
    writer.release()
    worker.flush()

    rows = []
    for e in events:
        a = e["analysis"]
        rows.append({"event_id": e["event_id"], "track_id": e["track_id"],
                     "vehicle_type": e["vehicle_type"],
                     "fine_vehicle_type": e["fine_vehicle_type"],
                     "make": a.get("make"), "make_confidence": a.get("make_confidence"),
                     "model": a.get("model"),
                     "model_confidence": a.get("model_confidence"),
                     "colour": a.get("colour"),
                     "colour_confidence": a.get("colour_confidence"),
                     "plate": e["number_plate"],
                     "plate_confidence": e["number_plate_confidence"],
                     "plate_status": e["plate_status"],
                     "abstained": a.get("classifier_abstained", [])})
    (out / "events.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + ("\n" if rows else ""))
    summary = {"video": args.video, "tracks_emitted": len(rows),
               "plates_read": sum(1 for r in rows if r["plate"]),
               "make_known": sum(1 for r in rows if r["make"]),
               "model_known": sum(1 for r in rows if r["model"]),
               "colour_known": sum(1 for r in rows if r["colour"])}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))
    print(f"annotated preview: {out / 'annotated.mp4'}  events: {out / 'events.jsonl'}")


if __name__ == "__main__":
    main()
