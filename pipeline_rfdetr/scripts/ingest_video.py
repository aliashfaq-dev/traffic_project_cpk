#!/usr/bin/env python3
"""Ingest a local Karachi traffic video (e.g. Shahrah-e-Faisal) into a
labelling-ready dataset.  This footage is ideal Karachi-domain data: use
part for fine-tuning and keep the last time segment as a held-out test.

  python scripts/ingest_video.py --video shahrah_e_faisal.mp4 \
      --out data/shahrah --fps 2 --auto-label

Outputs under --out:
  frames/            kept frames (blur/scene/dedupe filtered)
  crops/             vehicle crops from auto-labelling (if --auto-label)
  manifest.csv       frame/crop rows with split (by time segment), group_id
  qa_queue.jsonl     human-QA tasks (auto-labels are NOT ground truth)
  label_studio.json  Label Studio import tasks
  coco_annotations.json  CVAT-importable COCO boxes from auto-labelling
  ingest_report.json counts, duration, resolution, split sizes

Splits are contiguous time segments with gap blocks (see cpk_rfdetr.video),
never random frames, so the same vehicle cannot leak across train/test.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cpk_rfdetr.video import average_hash, blur_score, is_duplicate, segment_split  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True, help="local mp4/mov/mkv file")
    ap.add_argument("--out", default="data/video_ingest")
    ap.add_argument("--fps", type=float, default=2.0, help="frames to keep per second")
    ap.add_argument("--min-blur", type=float, default=60.0,
                    help="min Laplacian variance (sharpness)")
    ap.add_argument("--dedupe-distance", type=int, default=6)
    ap.add_argument("--segment-seconds", type=float, default=60.0)
    ap.add_argument("--auto-label", action="store_true",
                    help="run pretrained RF-DETR + plate OCR for QA pre-labels")
    ap.add_argument("--vehicle-checkpoint", default="")
    ap.add_argument("--plate-checkpoint", default="")
    ap.add_argument("--classifier-checkpoint", default="")
    args = ap.parse_args()

    import cv2

    video = Path(args.video)
    if not video.is_file():
        raise SystemExit(f"video not found: {video}")
    out = Path(args.out)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    (out / "crops").mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(str(video))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    duration = total / src_fps if src_fps else 0.0
    step = max(1, int(round(src_fps / args.fps)))
    print(f"{video.name}: {width}x{height} {src_fps:.1f}fps "
          f"{duration:.0f}s ({total} frames), keeping every {step}th frame")

    detector = plate_detector = ocr = classifier = None
    if args.auto_label:
        from cpk_rfdetr.detectors import PlateDetector, PlateOCR, VehicleDetector
        detector = VehicleDetector(args.vehicle_checkpoint)
        plate_detector = PlateDetector(args.plate_checkpoint)
        ocr = PlateOCR()
        if args.classifier_checkpoint:
            from cpk_rfdetr.classifier import TimmClassifier
            classifier = TimmClassifier(args.classifier_checkpoint)

    rows, qa, ls_tasks = [], [], []
    coco = {"images": [], "annotations": [], "categories": []}
    cat_ids: dict[str, int] = {}
    seen_hashes: list[int] = []
    kept = skipped_blur = skipped_dupe = 0
    frame_idx = -1
    while True:
        ok, frame_bgr = cap.read()
        if not ok:
            break
        frame_idx += 1
        if frame_idx % step:
            continue
        ts = frame_idx / src_fps
        split = segment_split(ts, duration, segment_s=args.segment_seconds)
        if split == "gap":
            continue
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        if blur_score(gray) < args.min_blur:
            skipped_blur += 1
            continue
        small = cv2.resize(gray, (64, 64)).tolist()
        h = average_hash(small)
        if is_duplicate(h, seen_hashes, args.dedupe_distance):
            skipped_dupe += 1
            continue
        seen_hashes.append(h)
        kept += 1
        name = f"frame_{frame_idx:08d}_{ts:07.1f}s.jpg"
        cv2.imwrite(str(out / "frames" / name), frame_bgr,
                    [cv2.IMWRITE_JPEG_QUALITY, 90])
        group_id = f"{video.stem}_seg{int(ts // args.segment_seconds)}"
        image_id = kept
        coco["images"].append({"id": image_id, "file_name": name,
                               "width": width, "height": height})
        prelabels = []
        if detector is not None:
            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            for det in detector.predict(frame_rgb):
                x1, y1, x2, y2 = (int(v) for v in det.box)
                crop = frame_rgb[max(0, y1):y2, max(0, x1):x2]
                if crop.size == 0:
                    continue
                crop_name = f"crop_{frame_idx:08d}_{len(prelabels)}.jpg"
                cv2.imwrite(str(out / "crops" / crop_name),
                            cv2.cvtColor(crop, cv2.COLOR_RGB2BGR))
                label = {"fine_type": det.fine_type,
                         "detector_conf": round(det.confidence, 4),
                         "plate": None, "attributes": None}
                for pd in plate_detector.predict_crop(crop):
                    px1, py1, px2, py2 = (int(v) for v in pd.box)
                    plate_crop = crop[max(0, py1):py2, max(0, px1):px2]
                    if plate_crop.size:
                        cand = ocr.read(plate_crop, px2 - px1, pd.confidence)
                        if cand:
                            label["plate"] = {"text": cand.text,
                                              "confidence": round(cand.confidence, 4)}
                if classifier is not None:
                    probs = classifier.predict_crop(crop)
                    label["attributes"] = {
                        head: max(p.items(), key=lambda kv: kv[1])
                        for head, p in probs.items()}
                    label["attributes"] = {
                        k: {"label": v[0], "confidence": round(v[1], 4)}
                        for k, v in label["attributes"].items()}
                prelabels.append(label)
                cat = det.fine_type or "other_vehicle"
                if cat not in cat_ids:
                    cat_ids[cat] = len(cat_ids) + 1
                    coco["categories"].append({"id": cat_ids[cat], "name": cat})
                coco["annotations"].append({
                    "id": len(coco["annotations"]) + 1, "image_id": image_id,
                    "category_id": cat_ids[cat],
                    "bbox": [x1, y1, x2 - x1, y2 - y1],
                    "area": (x2 - x1) * (y2 - y1), "iscrowd": 0})
                rows.append({"image": f"crops/{crop_name}", "frame": name,
                             "timestamp_s": round(ts, 2), "split": split,
                             "group_id": group_id, "make": "", "model": "",
                             "type": det.fine_type or "", "colour": "",
                             "plate_text": (label["plate"] or {}).get("text", ""),
                             "source": f"video:{video.name}",
                             "licence": "own-footage", "qa_status": "pending"})
        qa.append({"frame": name, "timestamp_s": round(ts, 2), "split": split,
                   "group_id": group_id, "prelabels": prelabels,
                   "qa_status": "pending",
                   "note": "auto-labels are not ground truth; verify make/model/"
                           "type/colour/plate before training"})
        ls_tasks.append({"data": {"image": name},
                         "meta": {"timestamp_s": round(ts, 2), "split": split,
                                  "prelabels": prelabels}})
    cap.release()

    with (out / "manifest.csv").open("w", newline="") as fh:
        fields = ["image", "frame", "timestamp_s", "split", "group_id", "make",
                  "model", "type", "colour", "plate_text", "source", "licence",
                  "qa_status"]
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    (out / "qa_queue.jsonl").write_text(
        "\n".join(json.dumps(q) for q in qa) + "\n")
    (out / "label_studio.json").write_text(json.dumps(ls_tasks, indent=1))
    (out / "coco_annotations.json").write_text(json.dumps(coco))
    report = {"video": video.name, "width": width, "height": height,
              "src_fps": src_fps, "duration_s": round(duration, 1),
              "kept_frames": kept, "skipped_blur": skipped_blur,
              "skipped_duplicate": skipped_dupe, "crops": len(rows),
              "splits": {s: sum(1 for q in qa if q["split"] == s)
                         for s in ("train", "val", "test")},
              "ingested_at": datetime.now(timezone.utc).isoformat()}
    (out / "ingest_report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))
    print("Next: human-QA qa_queue.jsonl (CVAT: coco_annotations.json, "
          "Label Studio: label_studio.json), fill make/model/colour in "
          "manifest.csv, then train. Keep test segment locked.")


if __name__ == "__main__":
    main()
