# Vehicle Detection Pipeline

Pipeline 1 detects and tracks vehicles, reads license plates with FastALPR, and emits one event per vehicle.

## Setup

```bash
./setup.sh
# Windows
setup.bat
```

Set `DATABASE_URL` in `.env`. The database schema is source-controlled in `sql/schema.sql` and must not be edited in application code.

## Run

```bash
python main.py --check
python main.py --source samples/stream_2.mp4 --plate-format GENERAL --no-preview
./run.sh
# Windows
run.bat
```

With no source argument, `main.py` reads enabled active cameras from PostgreSQL and supervises one worker per camera.

## Database

The v2 schema uses `cameras`, `camera_status`, `runs`, `settings`, and partitioned `events`. Runtime storage settings are read from `settings`; camera sources and lifecycle flags are read from `cameras`.

Use a separate pipeline database role with restricted camera/event permissions. Never grant access to unrelated credentials or expose RTSP URLs.

## Test

```bash
pytest -q
python main.py --source samples/stream_2.mp4 --plate-format GENERAL --no-preview
python main.py --check
```
