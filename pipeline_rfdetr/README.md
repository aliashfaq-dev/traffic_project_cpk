# CPK RF-DETR Medium Pipeline

Licence-safe (Apache/MIT, **no Ultralytics/YOLO/AGPL**) vehicle pipeline:
MediaMTX/RTSP → **RF-DETR Medium** vehicle detector → Supervision +
**trackers ByteTrack** → **RF-DETR-Nano** plate detector on vehicle crops →
**fast-plate-ocr CCT-S v2** with multi-frame voting → **timm multi-head
classifier (make / model / type / colour)** with calibrated abstention →
one deduped event + best snapshot per track → Neon/PostgreSQL `events`
(same schema as `pipeline_1/sql/schema.sql`) + local/S3 snapshots.
Inference runs on a separate Python/Docker worker, **never on Vercel**;
the Next.js dashboard is unchanged.

Core outcome = accurate **make, model, type, colour**. The classifier has
separate heads per attribute, votes across the track's best crops, checks
make/model consistency, and abstains (`unknown`) below threshold/margin —
a wrong make/model is worse than none. If the type head abstains, the
detector's vehicle type is preserved. Fine type (hatchback/sedan/SUV/
minibus/motorcycle…) is stored in `analysis.fine_vehicle_type` /
`events.fine_vehicle_type`; `events.vehicle_type` keeps the existing
coarse values (car/rickshaw/htv/van/pickup/bike/bus/truck).

## Honest limits first

- Pretrained fallbacks are a **baseline only**: COCO RF-DETR has no
  rickshaw/pickup/van classes, the plate Nano knows no plates until
  fine-tuned, and there is no Karachi make/model classifier until you train
  one. Target accuracy needs labelled Karachi data + fine-tuned checkpoints.
- Realistic targets on a held-out Karachi test set: type ≥95%, colour ≥90%
  (day; night colour abstains more), make/model ≥85% **on accepted**
  (non-abstained) predictions — always read coverage next to accuracy.
  Plate exact-match ≥90% day / ≥80% night on readable plates (≥80px wide).
- Public data alone (Wikimedia etc.) is mostly clean side/rear photos, not
  CCTV crops: expect a useful bootstrap, not CCTV-grade accuracy. Own
  footage fine-tuning is what closes the gap.

## Shahrah-e-Faisal video (own footage path)

Ali has a Karachi Shahrah-e-Faisal video — ideal Karachi-domain data.
Needed from Ali: the **original file** (mp4/mov, not a WhatsApp-compressed
copy if avoidable), its **duration**, **resolution**, and whether it is
**day or night** (both ideally). Then:

```bash
pip install -r pipeline_rfdetr/requirements.txt
# 1) Extract/filter/auto-label frames, QA queue, time-segment splits
python pipeline_rfdetr/scripts/ingest_video.py --video shahrah_e_faisal.mp4 \
    --out data/shahrah --fps 2 --auto-label
# 2) Human-QA data/shahrah/qa_queue.jsonl (CVAT: coco_annotations.json,
#    Label Studio: label_studio.json); fill make/model/colour in manifest.csv
# 3) Baseline check on the same footage before/after fine-tuning
CPK_DRY_RUN=1 python pipeline_rfdetr/scripts/evaluate_video.py \
    --video shahrah_e_faisal.mp4 --out runs/eval_shahrah --sample-fps 5
```

Splits are contiguous time segments with gap blocks (never random frames),
so the same vehicle cannot leak across train/test. Keep the test segment
locked as the held-out Karachi benchmark.

## Public-data bootstrap (no footage yet)

Production path uses only permissive/audited sources; see
`configs/licence_register.yaml`.

```bash
# Classifier images from Wikimedia Commons (licence+attribution per image,
# dedupe, balance report, QA queue). Auto-labels are NOT ground truth.
python pipeline_rfdetr/scripts/build_public_dataset.py \
    --out data/public_classifier --limit-per-model 120
# After human QA (qa_status=approved):
python pipeline_rfdetr/scripts/build_classifier_dataset.py \
    --manifest data/public_classifier/manifest_raw.csv \
    --out data/classifier/manifest.csv

# Plate detector bootstrap from a CC BY Roboflow set (audit required):
ROBOFLOW_API_KEY=... python pipeline_rfdetr/scripts/fetch_roboflow_plates.py \
    --workspace <ws> --project <project> --version 1

# Synthetic Sindh plates (Ajrak white/yellow/green + legacy, two-line bike):
python pipeline_rfdetr/scripts/generate_synthetic_plates.py \
    --count 5000 --out data/plates/synthetic
```

Non-commercial sets (Pakistani Cars/VMMR CC BY-NC, BDD100K, CompCars,
VeRi-776, VehicleID) are **benchmark/research only**:
`python pipeline_rfdetr/scripts/research_datasets.py --research-only`.
Training scripts refuse them in the production path unless explicitly
flagged; such checkpoints must not be deployed commercially without the
authors' written permission.

## Fine-tuning (Kaggle/Colab free GPU)

```bash
pip install -r pipeline_rfdetr/requirements-train.txt

# Vehicle detector (COCO format, split by camera/day; 8-20k frames)
python pipeline_rfdetr/scripts/train_detector.py \
    --dataset data/vehicle_coco --size medium --epochs 50 \
    --output runs/vehicle_medium --export-onnx
# Plate detector (vehicle crops, 3-8k boxes incl. two-line/bike plates)
python pipeline_rfdetr/scripts/train_detector.py \
    --dataset data/plate_coco --size nano --epochs 60 \
    --output runs/plate_nano --export-onnx
# Plate OCR (5-15k transcribed crops; synthetic <=50%; val = real only)
KERAS_BACKEND=torch python pipeline_rfdetr/scripts/train_plate_ocr.py \
    --train data/plates/train.csv --val data/plates/val.csv \
    --model-config configs/cct_s_v2.yaml --output runs/plate_ocr
# Make/model/type/colour classifier (300-1000/class type/colour,
# 200-500/class top Karachi models; per-class metrics + confusion output)
python pipeline_rfdetr/scripts/train_classifier.py \
    --manifest data/classifier/manifest.csv --epochs 25 \
    --output runs/classifier/best.pth --export-onnx
```

Karachi taxonomy (aligned with `pakistani_vehicle_ai/configs/`): Suzuki
Mehran/Alto/Cultus/Wagon R/Swift/Bolan/Ravi, Toyota Corolla/Yaris/Hilux/
Fortuner, Honda Civic/City, Kia Picanto/Sportage, Hyundai Tucson/Elantra,
Changan Alsvin, MG HS, etc. — full list in `src/cpk_rfdetr/taxonomy.py`.
Add a class only with enough verified examples; long tail → abstain/Other.

## Run the worker

```bash
cp pipeline_rfdetr/.env.example .env   # fill values on the worker host only
psql "$DATABASE_URL" -f pipeline_rfdetr/sql/001_rfdetr_event_fields.sql
PYTHONPATH=pipeline_rfdetr/src python -m cpk_rfdetr.worker
# or Docker (GPU): docker compose -f docker-compose.yml \
#   -f docker-compose.rfdetr.yml --profile rfdetr up -d rfdetr-worker
```

Camera RTSP comes from `CPK_CAMERA_RTSP_URL` (pilot) or `cameras.rtsp_url`
in the DB; URLs are masked in logs. Frames are sampled (default 5fps) and
dropped, never queued. Events are idempotent (deterministic `event_id`,
`ON CONFLICT DO NOTHING`), carry `model_version`, raw `plate_candidates`,
classifier votes/abstentions in `analysis`. If no classifier checkpoint is
configured, events stay `analysis_status='pending'` so pipeline_2 can fill
make/model/colour; with a checkpoint they are `done` (abstentions included)
so pipeline_2 does not overwrite them. Snapshots always write locally
(`output/snapshots`, pipeline_2 compatible) and upload to S3-compatible
storage when `S3_BUCKET` is set.

Hardware estimate: one T4/L4/RTX-class GPU ≈ 4–8 cameras at 5fps sampled;
CPU-only ≈ 1–2 cameras. Verify on target hardware before claiming capacity.

## Tests

```bash
PYTHONPATH=pipeline_rfdetr/src python -m pytest pipeline_rfdetr/tests -q
```

Pure-logic tests (voting, abstention, plate voting, taxonomy, dedup/event
building, video splits, metrics, config) — no GPU, weights or downloads.
Real-camera accuracy is **not** verified until evaluated on Karachi footage
with fine-tuned checkpoints.

## Licence register

See `configs/licence_register.yaml`. Summary: rfdetr Nano–Large Apache-2.0,
supervision MIT, trackers Apache-2.0, fast-plate-ocr MIT, timm Apache-2.0
code (verify checkpoint weights; ConvNeXt-V2 weights are CC BY-NC — not
used), MediaMTX MIT. Datasets as above. No AGPL component in this path.
