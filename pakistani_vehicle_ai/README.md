# Pakistani Vehicle AI — dataset and fine-tuning workspace

This workspace prepares a reproducible, Pakistan-focused dataset and CPU-compatible fine-tuning tools, with optional Pipeline 2 integration for make/model, colour and vehicle type. Training assets remain separate from production checkpoints until independently evaluated.

1. Vehicle make/model/generation
2. Vehicle exterior colour
3. Vehicle type
4. Exterior damage (dent, scratch, cracked/broken parts)
5. Exterior and visible-cabin accessories/decorations, including rear-view-mirror hangers such as **MashaAllah / ما شاء الله** calligraphy, dua/Ayat cards, tasbeeh, tassels, air fresheners and small ornaments.

**Important:** this repository contains training infrastructure, taxonomies and annotation rules, not a magically trained Pakistani model. Real model quality depends on lawfully collected, diverse, human-verified Pakistani images and an untouched test set. Never report accuracy before evaluating that test set.

## Hardware profile

The initial target is Windows + Python + Intel CPU / integrated graphics. Training scripts explicitly use CPU and small batches. Expect training to be slow. No CUDA/NVIDIA dependency is required. OpenVINO optimisation is a later inference step after model quality is validated; it does not replace training data.

## Repository layout

```text
pakistani_vehicle_ai/
  configs/                 # class lists and example dataset configs
  docs/                    # collection, privacy, annotation and evaluation rules
  scripts/
    validate_manifest.py   # checks JSONL annotations and split leakage
    train_classifier.py    # generic ImageFolder classifier fine-tuning
    train_detector.py      # Ultralytics YOLO CPU fine-tuning
  manifests/               # keep JSONL manifests here; images stay outside Git
  datasets/                # local-only image datasets (gitignored)
  runs/                    # local-only checkpoints and training output (gitignored)
  requirements.txt
```

## 1. Install (Windows CMD)

From the repository root:

```bat
py -3.12 -m venv .venv-pk-ai
.venv-pk-ai\Scripts\activate
python -m pip install --upgrade pip
pip install -r pakistani_vehicle_ai\requirements.txt
```

The requirements file intentionally does not force a CUDA build. If the PC has only Intel graphics, PyTorch will use CPU. Verify:

```bat
python -c "import torch; print(torch.__version__); print('CUDA:', torch.cuda.is_available()); print('CPU threads:', torch.get_num_threads())"
```

## 2. Collect data safely

Read [DATA_COLLECTION_AND_LABELING.md](docs/DATA_COLLECTION_AND_LABELING.md) before collecting footage. Use images you own or are authorised to process. Do not scrape private CCTV, bypass access controls, or publish identifiable number plates, faces, home addresses or camera locations. Keep originals private; use pseudonymous source IDs and blur plates/faces in any public release.

Start with representative samples from Karachi and other Pakistani cities only where you have permission. Include different provinces/regions, urban and highway environments, day/night, rain/dust, camera angles, vehicle distances, occlusion and motion blur. Do not let one popular model dominate the dataset.


## 2A. Automatically collect candidate vehicle photos (Wikimedia Commons)

This helper downloads candidate photos from the public Wikimedia Commons API into a local review inbox. It does **not** bypass logins, scrape private CCTV, or label images automatically. Search terms are retrieval hints only; a result for "Toyota Corolla" is not proof that the pictured vehicle is a Corolla.

Install the updated requirements, then run from the repository root:

```bat
pip install -r pakistani_vehicle_ai\\requirements.txt
python pakistani_vehicle_ai\\scripts\\collect_images.py --queries-file pakistani_vehicle_ai\\configs\\collection_queries.txt --limit-per-query 30 --max-total 300
```

The script:
- searches Commons for each line in the query file;
- downloads supported image files above the minimum resolution;
- verifies that files open, removes exact SHA-256 duplicates, and saves a JSONL metadata record;
- records the Commons file page, source URL, author/credit and licence fields where Commons provides them;
- stores files under `pakistani_vehicle_ai/datasets/collection_inbox/<search_query>/`.

Useful options: `--output`, `--limit-per-query`, `--min-width`, `--min-height`, `--delay` and `--max-total`. The default one-second delay is intentional; do not hammer the public service.

**Before training:** manually inspect every candidate, reject irrelevant images, confirm make/model/generation and visible colour/type, and verify the individual file's licence and attribution requirements. Keep an audit trail. Do not assume every Commons file is reusable for every purpose. This inbox is not an ImageFolder training dataset and must not be passed directly to `train_classifier.py`.

After review, copy each accepted image into the correct `classification/<task>/train/<class>/` or `val/<class>/` folder. Split by vehicle/source video before copying so near-identical images cannot leak across splits. Keep the test set separate and locked.

## 3. Annotation format

The canonical human-reviewed format is one JSON object per image in JSONL. See [annotation.schema.json](configs/annotation.schema.json) and [DATA_COLLECTION_AND_LABELING.md](docs/DATA_COLLECTION_AND_LABELING.md).

Each record includes:
- `image`: path relative to dataset root
- `group_id`: stable vehicle/track/source-video group used to prevent train/validation/test leakage
- `vehicle`: visible vehicle box plus type, make/model/generation and colour, each with assessability
- `damage`: zero or more boxes/polygons
- `decorations`: zero or more visible accessories, including cabin ornaments
- `image_quality`: lighting, blur, glare, occlusion and assessability

Unknown is a valid label. Use `not_assessable` instead of guessing. Never infer a make/model, text transcription, damage hidden on the far side, or an ornament obscured by tinted glass.

## 4. Validate a manifest

Create a JSONL file using the schema, then run:

```bat
python pakistani_vehicle_ai\scripts\validate_manifest.py --manifest pakistani_vehicle_ai\manifests\annotations.jsonl --dataset-root pakistani_vehicle_ai\datasets\pk_cars
```

When each record has a split, the validator checks group leakage across train/validation/test. The recommended split is by vehicle track or source video, never by adjacent frames.

## 5. Fine-tune classifiers

For make/model, colour or vehicle type, arrange cropped vehicle images using ImageFolder:

```text
datasets/pk_cars/classification/make_model/
  train/Toyota_Corolla_E140/*.jpg
  train/Suzuki_Alto_HA36/*.jpg
  val/Toyota_Corolla_E140/*.jpg
  val/Suzuki_Alto_HA36/*.jpg
```

Then:

```bat
python pakistani_vehicle_ai\scripts\train_classifier.py --data pakistani_vehicle_ai\datasets\pk_cars\classification\make_model --task make_model --epochs 15 --batch-size 4 --image-size 224
```

Repeat for `color` and `vehicle_type`, changing `--data` and `--task`. The script saves a checkpoint with the class mapping. Start with a small pilot dataset; only increase epochs/classes after reviewing errors and class balance.

## 6. Fine-tune detectors

### Pakistani vehicle detection (type coverage)

Create a human-reviewed YOLO dataset using the class IDs in
[vehicle_detection.yaml](configs/vehicle_detection.yaml). Use the same allowed
vehicle-type labels as the CPK database: car, rickshaw, motorcycle, htv, bus,
truck, pickup and van. The model is used by Pipeline 1 before event creation, so
it can detect vehicle categories that the stock COCO detector does not cover.

```bat
python pakistani_vehicle_ai\scripts\train_detector.py --data pakistani_vehicle_ai\configs\vehicle_detection.yaml --task vehicle --model yolo11n.pt --epochs 50 --imgsz 960 --batch-size 2 --name pk_vehicle
```

After evaluating on a held-out Pakistani CCTV test set, set
`VEHICLE_MODEL_PATH` in Pipeline 1 to the resulting
`pakistani_vehicle_ai/runs/pk_vehicle/weights/best.pt`. A custom detector uses
its own class names; Pipeline 1 does not apply the stock COCO class-ID filter.

### Damage and decoration detection

Export human-reviewed damage and decoration boxes from CVAT/Roboflow to YOLO format. Create a dataset YAML with train/val paths and exact class names. Example:

```yaml
path: ../datasets/pk_cars/detection/damage
train: images/train
val: images/val
names:
  0: dent
  1: scratch
  2: bumper_damage
  3: broken_headlight
  4: broken_taillight
  5: cracked_windshield
```

Run CPU training:

```bat
python pakistani_vehicle_ai\scripts\train_detector.py --data pakistani_vehicle_ai\configs\damage.yaml --task damage --epochs 50 --imgsz 960 --batch-size 2
```

Use a separate YAML and model run for decorations. For tiny mirror hangers, use high-resolution cabin crops and carefully annotated boxes; a low-resolution wide CCTV frame cannot reveal details that were never captured. Consider tiled crops/SAHI only after the baseline is measured.

## 7. Connect fine-tuned Pakistan classifiers to Pipeline 2

The trainer writes checkpoints containing task, model architecture, class mapping,
image size and normalization metadata. Pipeline 2 can load these files when they
exist, while preserving the current baseline models as fallbacks.

Copy checkpoints to these default paths, or set the environment variables:
- `pipeline_2/models/pakistani_make_model.pth` — `PK_MAKE_MODEL_PATH`
- `pipeline_2/models/pakistani_color.pth` — `PK_COLOR_MODEL_PATH`
- `pipeline_2/models/pakistani_vehicle_type.pth` — `PK_TYPE_MODEL_PATH`

From the repository root, train the three tasks using the same script:
```bat
python pakistani_vehicle_ai\scripts\train_classifier.py --data pakistani_vehicle_ai\datasets\pk_cars\classification\make_model --task make_model --epochs 15 --batch-size 4 --image-size 224 --output pipeline_2\models\pakistani_make_model.pth
python pakistani_vehicle_ai\scripts\train_classifier.py --data pakistani_vehicle_ai\datasets\pk_cars\classification\color --task color --epochs 15 --batch-size 4 --image-size 224 --output pipeline_2\models\pakistani_color.pth
python pakistani_vehicle_ai\scripts\train_classifier.py --data pakistani_vehicle_ai\datasets\pk_cars\classification\vehicle_type --task vehicle_type --epochs 15 --batch-size 4 --image-size 224 --output pipeline_2\models\pakistani_vehicle_type.pth
```

Confidence gates are configurable with `PK_MAKE_MIN_CONF` (0.55),
`PK_COLOR_MIN_CONF` (0.45) and `PK_TYPE_MIN_CONF` (0.55). Predictions below
the threshold are left unknown rather than guessed. Without a Pakistan make/model
or colour checkpoint, the existing baseline model remains active. Without a
Pakistan type checkpoint, Pipeline 1's detector type remains the fallback.
Pipeline 2 runs type classification before make/model, stores its confidence in
the analysis JSON and updates the event type only when the custom result is valid.

Do not commit datasets or model weights unless their licences permit it. These
integration hooks do not mean that Pakistan-specific weights have already been
trained; accuracy must be measured on a locked, independent test set.

## 8. Evaluation gates before production integration

- Keep the test set locked until model and thresholds are selected.
- Report per-class precision, recall, F1 and confusion matrix; for detection also report mAP50 and mAP50-95.
- Report make/model accuracy separately by generation and view angle.
- Report colour accuracy under day/night and different white-balance conditions.
- Report damage/decorations recall by object size; include false-positive rate on clean vehicles.
- Calibrate confidence and provide `unknown/not_assessable` when the image is insufficient.
- Review a sample with two annotators and resolve disagreements before training.
- Integrate a checkpoint into Pipeline 2 only after it beats the current model on the same locked Pakistani test set and the output schema is reviewed.

## Scope and limitations

This is a robust starting scaffold, not a promise that every tiny detail can be recognised. A camera must resolve the object. Cabin accessories may require a front-facing high-resolution camera, low glare, and a clear windshield. Text reading (Urdu/Arabic/English) is a separate OCR task; this project labels the visible object and does not invent its wording. Religious calligraphy should be treated respectfully and only transcribed when fully legible and reviewed by a human.
