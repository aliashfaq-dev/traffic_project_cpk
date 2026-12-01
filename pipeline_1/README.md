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

For each event, Pipeline 1 writes a cropped vehicle image and a full-frame context image with the vehicle bounding box (`context_<event_id>.jpg`); it also writes a plate crop when available. Their basenames are recorded in camera-tagged files at the output root, for example `events_<camera_id>.json`, `events_<camera_id>.jsonl`, and `outbox_<camera_id>.jsonl`. Pipeline 2 merges each analysis into `..\output\events\<event_id>.json`.

Annotated video recording remains available but is controlled per camera by `cameras.save_annotated_video`. It defaults to `FALSE`; when enabled, camera-tagged annotated recordings go directly under `..\output\`. No raw continuous recording is enabled by this setting. WebSocket frames are full source resolution at up to 20 FPS, and vehicle events can include `vehicle_crop_jpeg_base64`.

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
