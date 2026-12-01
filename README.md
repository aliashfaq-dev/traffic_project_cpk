# CPK Traffic Project

This workspace contains separate services for vehicle detection, secondary
vehicle analysis, the web dashboard, local PostgreSQL, and RTSP test streaming.

## Folders

- `pipeline_1\` - RTSP vehicle detection/tracking, plate OCR, event persistence,
  API, and WebSocket relay. See `pipeline_1\README.md`.
- `pipeline_2\` - standalone image analysis for color, make/model, and damage.
- `output\` - shared generated artifacts: snapshots in `snapshots\`, merged event
  JSON in `events\<event_id>.json`, and camera-tagged operational logs at the root.
- `next.js\` - authenticated dashboard and live event UI.
- `pgsql\` - portable Windows PostgreSQL runtime and local data. `pgdata\` and
  `db_config.env` stay private; only runtime files are shared through Git LFS.
- `videos\` - local files used by standalone test streams; production cameras use RTSP.
- `stream\` - local RTSP test publisher. Root `run.bat` opens `start.bat` in its own window; paste the displayed `rtsp://...:8554/pakistan` URL into Settings > Cameras and enable the worker.
- `git\legacy\` - local-only archive of old launchers and notes; it is excluded
  from this repository and is not required to install or run the project.

## Windows startup

Install once after cloning or copying the project:

   ```bat
   install.bat
   ```

`install.bat` prepares the private parent `.env`, creates a local PostgreSQL
config if needed, installs both Python environments and locked Next.js
dependencies, downloads Git LFS artifacts, and builds the production web app.
Git, Git LFS, Node.js 20+, and Python are prerequisites. If
`videos\pakistan.mp4` exists, FFmpeg must also be on `PATH`; the video is local
test data and is not included in Git. Existing database files/configuration are
never overwritten by the installer.

Then start the integrated Windows demo stack with:

   ```bat
   run.bat
   ```

`run.bat` does not install packages or rebuild Next.js. It starts portable
PostgreSQL for a local `DATABASE_URL` (or uses the configured external database),
starts the local RTSP publisher only when the Pakistan test video is present,
and opens separate service windows. After Pipeline 1 is healthy, it applies the
frontend-owned database migration before starting the Pipeline 2 worker and
Next.js with `npm start`. The private parent `.env` is the shared source for
application configuration; machine-specific paths are resolved by the
launcher. Keep the `.env` and local footage private.

Required Pipeline 2 model weights, the Windows MediaMTX binary, and portable
PostgreSQL runtime files are tracked with Git LFS. Install Git LFS before
cloning, then run `install.bat`; the installer checks that the downloaded files
are complete.

The current Pipeline 1 schema is a fresh-database bootstrap, not a
row-preserving migration from older non-partitioned `events` tables. For a new
deployment, point `DATABASE_URL` at a new empty database (the same database
user/password can be reused) and keep the old database untouched until the new
stack has been validated. Do not truncate or drop existing event data as a
shortcut.

For local development only, run `cd next.js` and `npm run dev`. Re-run
`install.bat` after dependency or production-build changes.

## Linux production startup

Run `./install.sh`, configure the private root `.env`, then run `./run.sh`.
Linux uses an externally managed PostgreSQL server and RTSP cameras configured
in the dashboard; these scripts do not initialize the Windows portable database
or publish the local Pakistan MP4. Install Git LFS before cloning so the model
weights are available. NVIDIA drivers must be installed by the system
administrator; the installer selects the matching Python GPU runtime when a
usable NVIDIA device is detected.

See [ARCHITECTURE_RESEARCH.md](ARCHITECTURE_RESEARCH.md) for the Linux
production proposal, persistent recording/storage guidance, and measured
capacity gates. That document is research, not an implemented Docker deployment
or a camera-capacity guarantee.

## Linux Docker pilot

The root `docker-compose.yml` runs PostgreSQL, the Pipeline 1 API and DB
supervisor, the Pipeline 2 worker, and the Next.js dashboard. This is an
integration pilot, not a 50-camera benchmark or a 2,500-camera production
deployment.

On the Linux host, install Docker Engine, Docker Compose v2.30 or newer, the
NVIDIA driver, and NVIDIA Container Toolkit. Clone with Git LFS and fetch model
files before building. The first image build also needs internet access to
install packages and bake the Pipeline 1 plate-detection/OCR model files into
the image. Then run:

```bash
bash docker-env.sh init
docker compose --env-file .env.docker up --build -d
```

The environment script generates database/session/service secrets locally,
keeps them in the ignored `.env.docker`, and asks for the first admin password.
For the requested test login, enter `admin123456`; the email is
`admin@admin.com`. The bootstrap account is created only when the database has
no users. The web port is bound to `127.0.0.1:3000` because this test password
is weak and login rate limiting is disabled in this local Docker environment.
Do not expose it to a LAN or the internet. Before doing so, change the
credentials, enable `LOGIN_RATE_LIMIT_ENABLED=true`, and configure HTTPS and a
secure session cookie.

This Compose setup initializes a separate fresh PostgreSQL database; it does
not import or modify the existing Windows/portable database. The PostgreSQL
named volume survives container replacement. Snapshots, Pipeline 1 outputs,
annotated recordings, and the Pipeline 1 stream configuration are stored in the
isolated host `docker-output\` folder, leaving the existing `output\` data
untouched. `videos\` is mounted read-only into Pipeline 1: add or replace a
file there without rebuilding, then select its filename in Settings → Cameras
and restart that stream. RTSP cameras remain outside Docker and must be
reachable from the Docker network. To reach a host-side RTSP relay, use
`host.docker.internal` (for example, `rtsp://host.docker.internal:8554/pakistan`). The separate
`next.js\public\videos\stream.mp4` asset is not the active camera feed.

The fresh database initialization loads Pipeline 1's schema, including
`events.snapshot_context`, which the dashboard reads. PostgreSQL only runs its
initialization scripts for a new data volume; reusing an older database volume
does not upgrade it, and the Next.js migration does not alter Pipeline 1 tables.
Do not delete a volume containing data to fix a schema mismatch.

No RTSP camera is required to build or start the dashboard. Compose supplies
internal service URLs using Docker DNS (`db` and `pipeline1-api`), so the
installation does not need the host PC's IP address. The web service starts
when PostgreSQL is healthy even if Pipeline 1 is unavailable; camera controls
will report the pipeline as unreachable until it comes up. Configure production
RTSP URLs under Settings → Cameras. From a Docker container, `localhost` means
that container; use the camera's reachable LAN IP/hostname, or
`host.docker.internal` only when the stream is provided by a process on the host.

Set `GEMINI_API_KEY` in the private `.env.docker` and recreate the `web`
container if the AI assistant is needed; no API key is bundled. To stop the
stack without deleting persistent data, run
`docker compose --env-file .env.docker down` (do not add `-v`).

Compose exposes all host GPUs to the inference services, but the current
workers do not automatically distribute cameras across multiple GPUs. Pipeline
1 has a hard assignment cap of 50 cameras per instance and starts a worker/model
set per camera; the Docker API stream manager separately caps its active streams
at 50. These are independent launch paths without a shared capacity scheduler,
so do not treat the two limits as a combined 50-camera guarantee or run both at
their limits concurrently. Pipeline 2 currently uses one database-wide worker
lock. Adding GPUs or increasing the cap does not make this system support 2,500
cameras. Capacity must be established with representative streams and target
hardware.

To test Pipeline 2 on an image:

   ```bat
   pipeline_2\run.bat --camera-id PAKISTAN-TEST-01 --image "test_images\car1.jpg"
   ```

   Test images are local data and are not included in the repository; supply
   your own image at the requested path.

   Or process all images in `pipeline_2\test_images\`:

   ```bat
   pipeline_2\run.bat --camera-id PAKISTAN-TEST-01 --all
   ```

   Pipeline 2 selects CUDA when available and otherwise reports CPU fallback.
   Event results are stored as `output\events\<event_id>.json`; images without
   an event ID go to `output\_unassigned\pipeline_2\results.json`.

To analyze Pipeline 1 events from PostgreSQL, set `DATABASE_URL` in the
   worker's environment and start one Pipeline 2 worker:

   ```bat
   pipeline_2\run.bat --worker
   ```

   The worker claims pending event rows, reads snapshots from
   `output\snapshots\`, and persists color, make/model, and damage in order to
   the same event row and `output\events\<event_id>.json`. Each completed stage
   is saved immediately, so retries resume at the next stage. PostgreSQL event
   notifications update the dashboard; WebSockets remain for live preview
   frames. S3-only snapshots are not yet supported by this worker.

## Current integration and capacity

Pipeline 1 stores vehicle events and snapshot references in PostgreSQL.
Snapshots are shared under `output\snapshots\`; Pipeline 1 operational logs
and outboxes use camera-tagged filenames to avoid collisions. Its WebSocket
relay carries annotated preview frames; Next.js receives durable event
inserts/updates through PostgreSQL notifications and SSE. Pipeline 2 updates
the same event using its `event_id` and writes the merged JSON to
`output\events\<event_id>.json`.

Pipeline 1's configured maximum of 50 cameras is an assignment limit, not a
measured capacity guarantee. The current supervisor starts a worker/model set
per camera. Benchmark the actual camera resolution, frame rate, GPU, decoder,
and storage before claiming a camera count or demo throughput. The Docker API
stream cap is a separate safety guard and is not shared with the supervisor.

Keep database files, model weights, and footage in their project locations.
Keep credentials in private environment/config files, not in launch scripts or
source control.

Production RTSP camera assignments are updated from **Settings → Cameras** in
Next.js. URLs are written to PostgreSQL, not exposed back to the browser; the
Pipeline 1 supervisor receives the camera-change notification and reconciles
the worker. The live-camera page relays the detector's annotated JPEG frames
over the authenticated API/WebSocket path (it does not substitute a raw MP4).
