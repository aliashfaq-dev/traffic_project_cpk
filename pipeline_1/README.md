# Vehicle Detection Pipeline

Pipeline 1 reads DB-assigned RTSP cameras, detects and tracks vehicles, reads plates with FastALPR, and publishes events to PostgreSQL and the WebSocket relay. Camera assignments and annotated-recording switches are controlled in the database.

## First run and launch

Use the same launcher for setup and normal startup:

```bat
run.bat
```

```bash
./run.sh
```

The launchers create a Python 3.14 (preferred) or 3.12 virtual environment when needed, install missing project dependencies, detect NVIDIA CUDA, and prepare CUDA-enabled PyTorch/ONNX Runtime packages when an NVIDIA device is present. Without a usable NVIDIA device, they select CPU-only PyTorch and the pipeline's CPU profile. They verify the GPU runtime before starting; if NVIDIA hardware is detected but CUDA verification fails, launch stops with an error instead of silently falling back to CPU. The launchers do not overwrite `.env`.

On Windows, `run.bat` also checks the local API/WebSocket health endpoint and starts `service.app` in a separate minimized console if it is not already healthy. It waits for the service before starting camera workers and avoids starting a second supervisor when one is already running. Keep the service console open while using the pipeline.

Standalone file-based test streams read from the workspace-root `videos\` folder (`VIDEO_DIR`); this is separate from production RTSP camera assignments.

YOLO and FastALPR model files are downloaded by their model loaders on first use when missing, so initial startup needs internet access. Existing model files under `models/` are retained.

For the workspace launcher, keep `DATABASE_URL`, `SERVICE_TOKEN`, `SERVICE_WS_URL`, and `DATABASE_URL_UNPOOLED` in the parent `.env`. Standalone Pipeline 1 runs may use this folder's `.env` or process environment. The direct, non-pooled `DATABASE_URL_UNPOOLED` enables immediate camera-change notifications; otherwise the supervisor polls. The startup check connects to the database and applies the source-controlled schema and event partitions. Keep `SERVICE_AUTOSTART_STREAMS=false`; production camera workers are launched by the DB supervisor, not the separate file-based service configuration.

## Camera assignment and capacity

The supervisor reads enabled RTSP cameras assigned to `PIPELINE_ID` / `INSTANCE_ID` (defaults `1/1`). It applies camera changes through PostgreSQL notifications or polling. `MAX_STREAMS_PER_INSTANCE` defaults to 50, and the code hard cap is 50.

**This is an assignment limit, not a capacity guarantee.** The current design starts a separate worker and model set per camera. Fifty 1080p/30 FPS streams have not been benchmarked on the target hardware; do not treat the configured cap as proof that one GPU can sustain them.

## Outputs and annotated recording

Vehicle snapshots are stored in one shared folder:

```text
..\output\snapshots\
```

For each event, Pipeline 1 writes a cropped vehicle image and a context image with the vehicle bounding box (`context_<event_id>.jpg`), downscaled to at most 1280 pixels wide; it also writes a plate crop when available. Their basenames are recorded in camera-tagged files at the output root, for example `events_<camera_id>.json`, `events_<camera_id>.jsonl`, and `outbox_<camera_id>.jsonl`. Pipeline 2 merges each analysis into `..\output\events\<event_id>.json`.

Each event records a plate outcome: `read`, `detected_unreadable`, `no_plate_found`, or `not_assessable`. `no_plate_found` means the detector found no plate in adequately captured analyzed frames; it does not prove that the vehicle has no plate. Pipeline 2's make, model, and colour confidence values are model scores, not calibrated accuracy guarantees. Tint classification is not currently implemented and requires representative labeled data before it can be evaluated or trained.

Annotated video recording remains available but is controlled per camera by `cameras.save_annotated_video`. It defaults to `FALSE`; when enabled, camera-tagged annotated recordings go directly under `..\output\`. No raw continuous recording is enabled by this setting. Live Camera preview defaults to 5 FPS, at most 640 pixels wide, and JPEG quality 55; each browser client keeps only its newest pending frame. The CPU-only `auto` profile uses YOLO nano at 640-pixel inference size, runs vehicle detection every second input frame, and runs the tiny ALPR detector/OCR on up to one vehicle every eight input frames. RTSP workers skip redundant annotated-frame rendering because the raw preview thread handles the display. Snapshot writes already use a background worker; event emission waits for queued files before publishing their paths. If a worker stops delivering frames, the service displays a reconnecting state and retries with bounded backoff before reporting a final failure. Actual preview latency/FPS depend on camera encoding, network, browser, and host; detector boxes update only as fast as inference runs. Persistent event rows are finalized after a track ends so plate reads can be combined across frames. Vehicle event images remain full-resolution PNG snapshots and events can include `vehicle_crop_jpeg_base64`.

### Recommended CPU settings

For a CPU-only laptop, use the `light` profile with one PyTorch thread per camera worker. The defaults are already tuned for this profile; a standalone launch can make them explicit:

```powershell
python run.py --source "rtsp://<camera-url>" --perf-profile light --vehicle-weights yolo11n.pt --imgsz 640 --vehicle-conf 0.15 --detect-every 2 --alpr-interval 8 --cpu-threads 1 --no-preview --no-save-video
```

Use `--preview` to enable the local preview, or raise `--preview-fps` / `--preview-width` if the browser can sustain more. `--detect-every 1` restores per-frame detection if vehicles are too brief or moving quickly; `--imgsz 416` is a faster option but can reduce detections of distant/small vehicles. `--save-video` opts into annotated recording. The vehicle model threshold is kept at 0.15 to recover lower-confidence vehicle boxes; increase it gradually if false positives become excessive.

The bundled MP4 test footage and its footage-dependent integration test have been removed. RTSP ingest and DB-controlled annotated recording remain available.

## Database

The schema is maintained in `sql/schema.sql`. Camera ownership uses `pipeline_id` and `instance_id`; runtime storage settings come from `settings`. Assign a camera with a valid RTSP URL, `enabled=TRUE`, `pipeline_id=1`, and `instance_id=1`. Keep RTSP credentials out of logs and source control.

On Windows, this project includes a portable PostgreSQL distribution in the parent `pgsql/` folder. From the project root, run `pgsql\run_db.bat`; it initializes the database from `pgsql\db_config.env` if needed and starts it on `127.0.0.1:5433`. Run `pgsql\run_db.bat --stop` to shut it down cleanly. It does not install or control a Windows PostgreSQL service.

For transfer to another Windows laptop, copy the PostgreSQL binaries and `db_config.env`, but omit `pgsql\pgdata`; running `run_db.bat` there creates a fresh local cluster with the same connection credentials. Keep `pipeline_1\.env` and `pgsql\db_config.env` private. The Pipeline 1 launcher applies the schema to the configured database.

## Tests and diagnostics

Run the test suite from the project virtual environment:

```bash
.venv/bin/python -m pytest -q
```

On Windows:

```bat
.venv\Scripts\python.exe -m pytest -q
```

`tools/check_gpu.py` verifies that both PyTorch CUDA and ONNX Runtime's CUDA provider are available. `main.py --check` checks the database, service settings, model download status, OpenCV, and disk space.


### Fragmented vehicle-track stitching

Pipeline 1 keeps an ended track provisional for a short grace period so a
fragmented ByteTrack ID can be matched before an event is emitted. Defaults are
`STITCH_MAX_GAP_FRAMES=45` and `EVENT_FINALIZE_DELAY_FRAMES=30`; tune them for
camera FPS and traffic flow. Overlapping track IDs are merged only when their
boxes repeatedly overlap strongly on shared frames. Conflicting readable plates
remain a hard rejection. These heuristics reduce duplicate events but must still
be checked against representative footage to ensure separate vehicles are not
merged.
