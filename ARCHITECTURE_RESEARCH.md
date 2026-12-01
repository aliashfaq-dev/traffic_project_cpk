# CPK Vehicle Detection: Architecture, GPU Containers, and Scale Research

**Prepared:** 1 December 2026  
**Purpose:** Technical baseline and presentation brief for a reliable, GPU-enabled deployment.  
**Status:** Research and recommendation only. No Dockerfiles or Compose stack have been implemented or load-tested yet.

**Production-host assumption:** the final production server is Linux. Windows remains a development/demo environment. The current root `run.bat`/`run.ps1` workflow is Windows-specific and starts portable Windows PostgreSQL; it is not the Linux production launcher.

## Executive summary

- The repository is a multi-service system, not one application process: PostgreSQL, Pipeline 1, Pipeline 2, the Next.js dashboard, and an RTSP test publisher.
- The recommended deployment is **one Docker Compose project with multiple service containers**, not one large container. Keep the database and application processes independently restartable, observable, and upgradeable.
- Pass the NVIDIA GPU only to the inference services. The web server and database do not need GPU access.
- On Windows, Docker GPU passthrough for Linux containers uses Docker Desktop's **WSL 2 backend** and NVIDIA GPU paravirtualization. For a dedicated production host, native Linux with the NVIDIA Container Toolkit is the simpler operational target.
- The current camera limit of 50 is a software assignment cap, **not measured capacity**. Neither an RTX 5060 Ti 16 GB nor any other card can be promised to process 10 cameras without measuring this project's actual decode, inference, and per-camera worker behavior.
- The immediate runtime blocker reported on the second PC is a database-schema mismatch: the dashboard queries `events.snapshot_context`, but that column is missing there. Pipeline 1's schema contains an idempotent `ADD COLUMN IF NOT EXISTS`; the target database must actually receive that schema before dashboard testing.
- The proposed "one logical instance, workers grow/shrink from demand" is a good direction for a single host, but it does not mean unlimited capacity. The current supervisor starts per-camera processes up to a fixed cap; it does not autoscale from GPU/queue pressure, and per-camera model copies can multiply VRAM use.
- P1 events and P2 analysis already merge into the same PostgreSQL event row. P2 is designed as later asynchronous enrichment; live P1 does not have a final "finished" point. The WebSocket's 20 FPS setting is for annotated preview frames, not a 20-event/second guarantee. Current full-frame rendering and synchronous JPEG encoding can reduce effective throughput even though the relay queue drops stale frames.
- Camera-level annotated MP4 output is an existing optional Pipeline 1 feature, disabled by the DB supervisor unless a camera opts in. The repository does not yet provide a Next.js recording archive/search/playback feature, a production retention policy, or a Linux Compose recording-volume setup.
- The target hardware described by the owner is a Linux server with Xeon Silver CPU, 128 GB RAM, and two NVIDIA L4 24 GB GPUs; the aspirational capacity is 50 cameras per L4 and 2,500 total. This is a target to validate, not an observed benchmark result. A 2,500-camera fleet at 50 measured cameras/L4 would arithmetically require at least 50 L4 cards before failover/headroom; it cannot be achieved merely by attaching two cards to one host.
- First establish a reproducible one-camera end-to-end baseline, then load-test 1, 2, 4, 8, and 10 streams on the intended GPU. Do not design around 2,500 cameras on one host. That scale requires distributed camera/GPU workers and shared storage/queueing.

## 1. What exists in the repository

### Current services and responsibilities

| Component | Current responsibility | Data and runtime notes |
|---|---|---|
| PostgreSQL | Camera assignments, event rows, analysis state, user accounts, and application settings | Workspace launcher starts portable PostgreSQL on `127.0.0.1:5433`. Pipeline 1 owns core tables; Next.js adds its app tables/view/indexes. |
| Pipeline 1 supervisor | Reads enabled DB camera assignments, reconciles workers, and applies the configured per-instance camera limit | Current implementation starts a separate worker/model set per camera. `MAX_STREAMS_PER_INSTANCE` defaults to 50 and has a hard cap of 50; this is not a benchmark result. |
| Pipeline 1 API/relay | FastAPI health/API and WebSocket relay for live annotated previews | The workspace launcher starts it separately from the supervisor. |
| Pipeline 2 worker | Claims pending Pipeline 1 events, loads the vehicle snapshot, and runs color, make/model, and damage analysis | Writes analysis stages back to the same event row and merges `output/events/<event_id>.json`. A PostgreSQL advisory lock currently enforces one worker for the database. |
| Next.js | Authenticated dashboard, camera settings, APIs, image cache, and live updates | Long-running Node.js server; uses PostgreSQL `LISTEN/NOTIFY` and SSE. It is not a serverless workload. |
| MediaMTX + FFmpeg publisher | Optional local RTSP source for demo/test footage | The root launcher starts the test publisher. Production camera streams are configured through the dashboard and stored in PostgreSQL. |

### Current data flow

```mermaid
flowchart LR
  CAM[RTSP cameras] --> P1S[Pipeline 1 supervisor]
  P1S --> P1W[Per-camera detection workers]
  P1W -->|event rows| DB[(PostgreSQL)]
  P1W -->|vehicle / plate / context snapshots| FS[(Shared output/snapshots)]
  P1API[Pipeline 1 API + WebSocket relay] --> WEB[Next.js dashboard]
  P1W -->|annotated preview frames| P1API
  DB -->|pending events| P2[Pipeline 2 worker]
  FS --> P2
  P2 -->|analysis updates| DB
  P2 -->|merged event JSON| OUT[output/events]
  DB -->|LISTEN/NOTIFY| WEB
  WEB -->|SSE to browser| UI[Browser]
  TEST[FFmpeg test publisher] --> MTX[MediaMTX]
  MTX -->|RTSP test feed| P1S
```

PostgreSQL is currently both the durable event store and the hand-off mechanism for Pipeline 2. There is no separate Kafka/Redis queue in the observed design. Snapshot files are shared through local filesystem paths; Pipeline 2 currently does not support S3-only snapshots.

### Current startup flow

The root `run.bat` calls `run.ps1`, which starts portable PostgreSQL, builds Next.js, starts the RTSP demo publisher, launches Pipeline 1/API, waits for the API health check, launches Pipeline 2, then starts Next.js. The Pipeline 1 startup check applies `pipeline_1/sql/schema.sql`.

The dashboard build can pass even when the target database is missing a column: the failing query runs when an authenticated dashboard page is requested. In the reported error, PostgreSQL returned `42703: column e.snapshot_context does not exist`. This is a runtime schema/deployment failure, not a TypeScript or Next.js compilation failure. Running only `npm start` bypasses the rest of the root startup flow.

The repository currently has a Windows root `run.bat` plus `run.ps1`; **there is no root Linux `run.sh` or root Docker Compose production stack yet**. `pipeline_1/run.sh` is a Pipeline 1-only launcher, not a whole-product Linux launcher. The production target should have one canonical Compose definition, a root `run.sh` on Linux, and a small `run.bat` Windows wrapper invoking the same Compose workflow when Docker Desktop is used. The existing root `run.bat` still launches the current native Windows stack; it does not yet invoke Compose. Do not present either it or `pipeline_1/run.sh` as an already-integrated Linux launcher.

### Live preview and durable event path are different

- The camera worker renders the annotated frame in its processing loop when the relay is enabled. The workspace supervisor passes `--preview-fps 20` and `--preview-width 0`: **20 is a maximum publish rate**, and width `0` leaves the frame at source resolution.
- `RelaySink.publish_frame()` resizes only when configured, then JPEG-encodes synchronously in the camera worker before queuing the bytes. Its frame queue has capacity one and replaces stale frames, which bounds queued frame age but does not remove rendering/encoding CPU cost.
- Pipeline 1 sends binary JPEG previews over its internal WebSocket. Next.js proxies the newest frame to the browser as an MJPEG stream and only keeps the latest frame while the browser is slow.
- These preview frames are not the durable event feed. Pipeline 1 persists detection events in PostgreSQL; Pipeline 2 updates the same row with color/make/model/damage; PostgreSQL notifications feed Next.js SSE. This keeps detection metadata durable and independently replayable from preview video.
- Pipeline 2's make/model/color/damage results currently update event metadata; they do not re-render the already-streamed Pipeline 1 annotated frame. The live overlay is based on Pipeline 1 detections/tracks/plate results.

```mermaid
sequenceDiagram
  participant Cam as RTSP camera
  participant P1 as Pipeline 1
  participant WS as API/WebSocket relay
  participant DB as PostgreSQL
  participant P2 as Pipeline 2
  participant Next as Next.js
  participant UI as Browser
  Cam->>P1: continuous frames
  P1->>DB: persist detection event + snapshot references (priority)
  P1->>WS: annotated JPEG preview, max 20 FPS/camera
  WS->>Next: binary JPEG WebSocket
  Next->>UI: latest-frame MJPEG preview
  DB-->>P2: pending event becomes available
  P2->>DB: update same event.analysis by stage
  DB-->>Next: events_changed notification
  Next->>UI: SSE event/analysis update
```

**Performance answer:** drawing boxes does not inherently change a model's weights or prediction accuracy. However, the current overlay render plus full-resolution JPEG encode is additional work on the camera worker's frame path. It can lower effective processed FPS, increase frame age, or lead to more skipped input frames under load. Accuracy/recall can then be affected indirectly if fewer source frames are actually processed. Measure identical streams with preview on/off; report both inference FPS and preview FPS. The 20 FPS limit is per camera, so the aggregate preview rate can reach `camera_count × 20` frames/second before considering payload size or browser count.

### Can all recordings be displayed in the web application?

**Yes, architecturally—but the archive feature is not complete in the current Next.js app.** Current UI can show live annotated camera MJPEG previews and vehicle/plate/context event snapshots. Camera-level `save_annotated_video` controls an optional MP4 writer in Pipeline 1. The source code writes annotated output under the shared output directory when enabled. The current Next.js routes can list test input videos; they do not list/search/play/download saved annotated camera recordings as an archive.

If recordings are required:

1. **Decide which recording product is needed.** Raw camera archive preserves the incoming source feed. Annotated recording is a derived video that requires decode, overlay, and usually re-encode. These are not interchangeable. Recommended default: continuous/raw archival only if retention policy requires it; otherwise short event clips with configurable pre/post-event buffers, plus optional annotated exports.
2. **Do not store recordings in a container's writable layer.** A container restart/replacement can remove that layer, and write-heavy overlay storage is not the right durability boundary. Write to a dedicated host-mounted filesystem or persistent Docker volume, ideally a separate recording/NAS/object-storage tier. Mount it into the recorder at a stable path such as `/recordings`; mount only the required paths into the web/API service, preferably read-only.
3. **Separate archive ingest from inference.** Prefer a recorder/remux tier that stores compressed source segments without decoding/re-encoding when possible. Keep P1 focused on analytics and event snapshots. If annotated recordings are enabled, measure their extra render/encode/GPU/CPU, disk, and network load and do not let archival backpressure block event persistence.
4. **Use segment files and a catalogue.** Store camera ID, start/end timestamps, path/object key, codec, size, checksum, retention deadline, and event links in a recording index/table. Write segments atomically and mark them available only after finalization. Use explicit retention, free-space thresholds, quotas, and cleanup jobs; alert before a disk fills.
5. **Build an authenticated Next.js archive workflow.** Add a recordings page with camera/time filters, timeline/event links, playback, download, retention/status indicators, and admin controls. Add authorized APIs that stream files with HTTP byte-range support (seekable playback) or issue short-lived signed object URLs. Never expose a filesystem path or unrestricted object-store key to the browser. Restrict cameras/roles and audit access where policy requires it.
6. **Keep live and archived delivery separate.** Current live annotated MJPEG is suitable for a demo, but at large camera/viewer counts use a video gateway/protocol designed for playback fan-out (for example WebRTC for low-latency interaction or HLS for broader playback) and bound each viewer's bandwidth. Do not make every viewer pull a new full-resolution JPEG stream from every camera.
7. **Protect and back up the archive.** Persistent volumes are not backups or redundancy. Define replication, backup/off-site copy, retention/legal access policy, storage encryption, and restore drills. Database rows should index the media, not contain the video blobs.

MediaMTX is present for the local demo publisher and its upstream project supports segmented recording, configurable segment duration/retention, and remote upload hooks. That capability is a possible recorder option to evaluate; it is not currently configured as the project's production archive. Any implementation must verify codec compatibility, segment recovery, storage permissions, and load at the required camera count.

### Recording capacity is a first-class hardware/storage requirement

Approximate decimal storage for constant-bitrate video before filesystem/object overhead, replicas, indexes, or backups:

| Average bitrate per camera | Per camera per day | 50 cameras per day | 2,500 cameras per day | 2,500 cameras for 30 days |
|---:|---:|---:|---:|---:|
| 2 Mbps | 21.6 GB | 1.08 TB | 54 TB | 1.62 PB |
| 4 Mbps | 43.2 GB | 2.16 TB | 108 TB | 3.24 PB |
| 8 Mbps | 86.4 GB | 4.32 TB | 216 TB | 6.48 PB |

These are planning examples only; actual camera bitrate, variable-bitrate peaks, audio, metadata, replication, and retention change the totals. At 2,500 cameras, recording bandwidth and storage economics may dominate the GPU decision. The architecture must not assume a single server disk or one Docker volume is the entire long-term archive.

### Network and machine-portability policy

The current local demo uses loopback addresses such as `127.0.0.1`; these are appropriate only within one host/process namespace. In Docker, `127.0.0.1` inside an app container points back to that container, not to PostgreSQL, Pipeline 1, or MediaMTX. Use stable Compose service DNS names for container-to-container calls (`db`, `pipeline1-api`, `mediamtx`) and internal ports; use relative URLs from the browser to the web app. Never bake one server's LAN IP into image code.

For a Linux production host:

- Give the server a stable DNS name or DHCP reservation; publish the dashboard behind a stable DNS name/reverse proxy and TLS. Bind only the intended web/gateway ports to the LAN, not PostgreSQL.
- Keep camera RTSP URLs in the camera database/settings UI (as current design intends), and give cameras stable reserved addresses or DNS names. If a camera network/VLAN changes, update routing/DNS or that camera source record—not every application's connection string.
- Store only environment-specific secrets and deliberate deployment settings in a private runtime `.env`/secret store. Internal service endpoints should be Compose service names, so moving the stack to a different machine does not require replacing source-code IPs.
- The browser should call same-origin relative `/api/...` endpoints. Configure one canonical public origin/trusted origin for auth/CORS, rather than separately hard-coding it throughout the app.
- A changed host domain, public TLS origin, port mapping, or isolated camera subnet may require a deployment/DNS/firewall update. No application can remove the need for correct network routing or stable camera reachability; the goal is to centralize those values, not promise that zero network configuration is ever needed.
- Mount the same persistent snapshot root into Pipeline 1, Pipeline 2, and Next.js at their configured container paths. A valid DB URL with a missing/inaccessible shared snapshot mount still produces missing images.

### Next.js: what is present and what production still needs

**Already present:** authenticated dashboard and camera settings; live annotated MJPEG proxy for active streams; event insert/update refresh via PostgreSQL `LISTEN/NOTIFY` and SSE; event snapshots served as resized WebP with an on-server cache; cache is capped and disk-backed; browser thumbnails use immutable per-event URLs and lazy/priority loading.

### Was the reported Next.js error fixed?

**No remote/target-PC fix has been verified, and the recent work did not modify Next.js code.** Earlier local validation passed the production build, type-check, lint, and 16 tests. The reported other-PC runtime error was PostgreSQL `42703: column e.snapshot_context does not exist`; the Pipeline 1 schema defines that column and the Pipeline 1 supervisor applies its schema on startup. That points to a target database/schema mismatch, not a demonstrated Next.js source-code defect.

Starting Next.js alone does not apply Pipeline 1's schema. Run the integrated launcher against the **intended** `DATABASE_URL`, confirm Pipeline 1 starts and applies the schema successfully, then verify the same database used by Next.js contains `events.snapshot_context`. If the launcher points to a different DB, or the schema application failed, the dashboard error can persist. So the honest status is: local app/build was validated previously; the reported remote database error remains unconfirmed as resolved.

**Must be validated/improved for the production target:**

- Confirm event/snapshot atomicity: write snapshot files before advertising the event; only show an image as ready when its referenced file/object exists. Mount the same snapshot volume in Next.js. New event IDs make new image URLs, while immutable caching remains safe for already-final snapshots.
- For image feeds that are still being written, do not mark them immutable too early. If replacing an image for an existing event is allowed, version its URL/ETag or use a short-lived revalidation policy.
- In a clean multi-container deploy, Next.js image cache should be a bounded per-instance cache or shared cache only if concurrency/permissions justify it. Keep the source snapshots as the authoritative media; cache loss must be recoverable.
- Test browser display with real event volume, concurrent viewers, slow networks, expired sessions, SSE reconnect/catch-up, stream disconnects, and full-size context images. Limit full-resolution image requests; thumbnails should use the smallest useful WebP width.
- Implement recordings catalogue/playback as a separate feature (above); the existing `/api/pipeline/videos` is for workspace test input videos and is not an archive API.
- For multiple Next.js replicas, verify long-lived SSE lifecycle, reverse-proxy buffering/timeouts, per-replica Postgres listener connections, and reconnect behavior. Production must remain a long-lived Node process; serverless execution is not compatible with the current SSE/MJPEG and local disk cache model.

## 2. Recommendation: one logical instance with managed worker pools

### Verdict on removing "instance"

**Recommended for the UI/demo:** operate one logical CPK deployment and automatically assign enabled cameras to it; users should not need to hand-pick `instance_id` for a single workstation.

**Do not remove all host/instance identity from the architecture or database yet.** The current `pipeline_id`/`instance_id` identifies which supervisor owns a camera. On one host, that can stay hidden and default to one logical worker pool. If a second GPU host is later added, the system still needs a stable node/lease identity to avoid two supervisors both opening the same camera. Remove manual assignment from the user experience, not the ownership invariant needed for safe multi-node operation.

### What "self-scaling" can mean

1. **One machine:** a supervisor can create/stop camera workers within tested CPU, GPU-memory, decoder, network, and disk limits. This is bounded local elasticity; it cannot create more GPU capacity than is installed.
2. **Several GPUs in one machine:** a scheduler can assign camera groups and analysis work to a specific GPU, with memory headroom and per-GPU queues. Simply setting a container to see all GPUs does not balance work automatically.
3. **Several machines:** a fleet scheduler/control plane must discover healthy GPU nodes, assign cameras/queues, route frames/events, and recover ownership when a node fails. That is a later distributed-systems project, not a Compose `replicas` toggle.

The current Pipeline 1 supervisor does **not** make a demand-based scaling decision: it reads the enabled camera list and starts a separate `run.py` process for each camera up to the configured cap. Pipeline 1's documentation says each camera worker has its own model set. The current Pipeline 2 worker is explicitly singleton-per-database because it takes a global PostgreSQL advisory lock. Neither component currently auto-scales from utilization or queue age.

### Suggested runtime scheduling policy

- **Priority 1 — Pipeline 1 ingest and detection:** preserve RTSP reads, tracking state, event creation, and required snapshots first. A live camera stream does not "finish"; protect each frame/event deadline rather than waiting for all of Pipeline 1 to complete before allowing P2 to start.
- **Priority 2 — Pipeline 2 enrichment:** consume pending event snapshots asynchronously. It can run when capacity is available, but a pure strict-priority policy could starve it forever under continuous camera load. Set a maximum acceptable P2 queue age and reserve a small minimum service budget or a separate GPU when required.
- **Preview is best-effort:** bound it, reduce resolution/FPS when the network/GPU/CPU is under pressure, and always discard stale frames rather than accumulating latency. Do not block event persistence to deliver every preview frame.
- **Initial 1-GPU deployment:** prefer one GPU-aware inference scheduler/owner that loads models deliberately and coordinates P1/P2 requests, rather than many independent Python processes each loading duplicate models. Keep per-camera trackers/state separate. This refactor is not present today and must be benchmarked against the current per-camera model processes before adoption.
- **Separate GPU where affordable:** dedicate one GPU to real-time P1 and another to P2, or keep P2 on CPU/low duty when the single GPU is saturated. This is the most predictable way to protect P1 latency; test whether CPU P2 meets its queue-age objective before selecting that mode.

### Autoscaling controller requirements

Scale on a combination of **demand and service health**, not just a GPU-utilization percentage:

- P1: enabled streams waiting for a worker, per-camera decoded/inference FPS, oldest frame age, frame-drop/reconnect rate, CPU decode saturation, GPU utilization **and VRAM headroom**.
- P2: pending-event count, oldest pending event age, completed events/second, retry/failure rate, and GPU/CPU availability.
- Shared: database latency/connections, disk free space/write latency, memory, network throughput, and worker health.

Use explicit minimum/maximum workers, hysteresis, cooldown, warm-up/readiness checks, graceful worker drain, and overload behavior. Without hysteresis the controller can repeatedly start/stop workers as utilization oscillates. Without a hard ceiling it can load duplicate model copies until the GPU runs out of memory. When capacity is exhausted, apply backpressure: retain durable P1 events, drop only stale preview frames, and report lag instead of silently pretending all cameras are real time.

Docker Compose is suitable for the initial fixed single-host stack and GPU device access, but its `scale` command sets an explicit replica count; it is not a GPU-metric autoscaler. If multi-host autoscaling becomes justified, use an orchestrator/scheduler with GPU-aware node scheduling and monitored metrics. Kubernetes GPU scheduling exposes allocatable GPU devices to workloads; it does not design this application's camera assignment or P1/P2 priority policy. NVIDIA DCGM Exporter can expose GPU metrics to Prometheus; application-level camera FPS and P2 queue-age metrics still need to be added by this project.

An inference server such as NVIDIA Triton is a possible later optimization: its dynamic batcher can combine compatible stateless inference requests and configure queue delay/priorities. That may improve throughput, but queue delay can add latency. It is not a drop-in replacement for this project's RTSP capture, per-camera ByteTrack state, ALPR/event logic, or output persistence. Prototype the model calls separately and keep the P1 frame deadline bounded before considering adoption.

NVIDIA CUDA MPS can enable cooperative multi-process CUDA workloads and improve utilization in some underfilled-kernel cases. It is not an autoscaler, it does not remove this code's duplicate model loads, and it should not be treated as a general VRAM partition or P1/P2 priority controller.

### Pipeline 2 concurrency and safe merge

The existing data merge is already conceptually sound:

1. P1 creates the canonical `events` row with event ID, camera/time/type, and snapshot references.
2. P2 claims a pending row, reads the shared vehicle snapshot, and runs color → make/model → damage.
3. P2 writes each completed stage into `events.analysis` JSONB plus `analysis_stage/status`, keyed by event/time/camera. That means partial work can resume and the UI can show P1 results before P2 is done.
4. The database notify trigger fires on event updates; Next.js listens and streams changed records over SSE. Keep the event ID as the join key; do not make a best-effort WebSocket preview message the source of truth.

To scale P2 beyond one worker, redesign the global advisory lock and prove concurrent claims, leases, retries, and idempotent stage writes. `FOR UPDATE SKIP LOCKED` already exists for claiming candidates, but the current global lock intentionally prevents a second worker from entering the loop. Multiple model-serving processes may also duplicate all model weights in VRAM. Prefer a bounded queue and one deliberate model owner per GPU first; add multiple GPU-owned workers only after measuring.

### Throughput/correctness trade-offs for annotated preview

For each configured camera, the supervisor requests up to 20 annotated JPEG previews/second at source width. This is a UI ceiling, not a guarantee of inference rate. Approximate outbound payload demand is:

```text
preview bandwidth ≈ cameras × delivered preview FPS × average JPEG bytes × 8
```

Measure average JPEG size at the real resolution/quality and the number of simultaneous browser viewers; do not estimate from FPS alone. Safe optimization experiments, in order:

1. Keep event snapshots at the required original/context resolution, but independently cap preview width (for example 640 or 960 px) and quality.
2. Render/encode only the frames selected for preview when full-rate annotated recording is disabled; preserve a latest-only buffer.
3. Test 5/10/15/20 preview FPS and count render, JPEG encode, relay-send, and browser delivery time separately.
4. Keep a bounded send queue per client/stream and cancel slow or disconnected consumers; verify broadcast tasks cannot accumulate.
5. Compare detection recall, event counts, plate results, and frame-age distributions with identical source footage before calling an optimization safe.

None of these preview changes should alter model weights or event labels, but they can change which frames reach the browser. Preserve required event snapshots and database persistence independently from preview throttling.

## 3. Recommended container architecture

### Use a multi-container Compose stack

Do not put PostgreSQL, Python inference, API, and Node.js into one all-in-one container. A single container obscures service health, couples upgrades/restarts, and makes GPU ownership and logs harder to reason about. Build separate images where runtimes differ, then coordinate them with Compose.

```mermaid
flowchart TB
  subgraph Host[GPU workstation or Linux server]
    subgraph Compose[Docker Compose project]
      DB[(db: PostgreSQL + persistent named volume)]
      MIG[one-shot schema migration/check]
      API[Pipeline 1 API + WebSocket relay]
      SUP[Pipeline 1 supervisor + camera workers]
      P2[Pipeline 2 analysis worker]
      WEB[Next.js production Node server]
      MTX[MediaMTX - optional demo profile]
      PUB[FFmpeg publisher - optional demo profile]
      VOL[(shared snapshots / event files)]
    end
    GPU[NVIDIA GPU + host driver]
    CAM[RTSP cameras / camera network]
  end
  MIG --> DB
  API --> DB
  SUP --> DB
  P2 --> DB
  WEB --> DB
  SUP --> VOL
  P2 --> VOL
  API --> WEB
  WEB --> UI[Browser]
  CAM --> SUP
  SUP --> GPU
  P2 --> GPU
  PUB --> MTX
  MTX --> SUP
```

**Suggested service boundaries:**

1. `db`: PostgreSQL with a named persistent volume and health check. Do not publish the database port to public interfaces.
2. `migrate`: one-shot job that runs the source-controlled Pipeline 1 schema and frontend SQL in the documented order, then exits nonzero on failure. Avoid having every replica race to apply schema.
3. `pipeline1-api`: FastAPI and WebSocket relay; restart/health-check independently.
4. `pipeline1-supervisor`: DB-driven camera assignment and worker lifecycle; GPU-enabled. Initially run one supervisor per assigned GPU/host because current worker/model loading is not a centralized GPU scheduler.
5. `pipeline2-worker`: stage-2 analysis; GPU-enabled only if benchmarks show it benefits. Current advisory lock permits one Pipeline 2 worker per database.
6. `web`: Next.js production server; CPU-only, with persistent writable cache and long-lived SSE support.
7. `mediamtx` and `publisher`: optional demo/test profile, not required for production cameras.

The P1 API and supervisor can use the same source image with different entry commands, but must be separate service processes/containers. The worker containers need the same mounted snapshot directory. Keep logs on stdout/stderr so `docker compose logs` can collect them.

### GPU access and host choice

- **Windows development/demo:** Docker Desktop for Windows GPU passthrough to Linux containers requires the WSL 2 backend, an NVIDIA GPU and current WSL-capable NVIDIA drivers, and an updated WSL kernel. Verify this separately with Docker's documented `--gpus=all` sample before building the application images.
- **Dedicated GPU host:** Prefer native Linux for the demo/production GPU host when practical. Install the host NVIDIA driver and NVIDIA Container Toolkit; the host owns the driver, while containers include compatible CUDA user-space libraries/framework wheels.
- **Compose:** Declare GPU device reservations only on the inference services (`capabilities: [gpu]`). Do not give the database or Next.js a GPU reservation.
- A GPU reservation grants device access; it does **not** divide VRAM or guarantee per-container performance. Two inference containers can still contend for the same GPU memory and compute.
- On Linux, one container can be granted access to all host GPUs (`count: all`) or a selected set (`device_ids`). This only makes the devices visible inside that container; it does not automatically distribute models or camera work between them.
- Current Pipeline 1 selects Torch device `0`; Pipeline 2 chooses generic `cuda` (the default visible CUDA device). If one container sees both L4s today, these defaults send model work to logical GPU 0; they do not automatically use both cards. To use both, add explicit device assignment/dispatch and metrics, or run one service/container per GPU with each bound to a specific GPU. In the latter design, the same image can be reused while each replica sees only its assigned device.
- Model inference on CUDA does not by itself prove RTSP decoding is GPU-accelerated. Measure the actual OpenCV/FFmpeg decoder path; assume CPU decode until proven otherwise.

Official references:

- [Docker Desktop GPU support on Windows](https://docs.docker.com/desktop/features/gpu/)
- [Docker Compose GPU reservations](https://docs.docker.com/compose/how-tos/gpu-support/)
- [Docker Compose service scaling](https://docs.docker.com/reference/cli/docker/compose/scale/)
- [NVIDIA Container Toolkit installation](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
- [Docker storage and persistence](https://docs.docker.com/engine/storage/)
- [NVIDIA Triton dynamic batching](https://docs.nvidia.com/deeplearning/triton-inference-server/user-guide/docs/user_guide/batcher.html)
- [NVIDIA CUDA Multi-Process Service](https://docs.nvidia.com/deploy/mps/latest/)
- [Kubernetes GPU scheduling](https://kubernetes.io/docs/tasks/manage-gpus/scheduling-gpus/)
- [NVIDIA DCGM Exporter GPU metrics](https://docs.nvidia.com/datacenter/cloud-native/gpu-telemetry/latest/dcgm-exporter.html)

### Images, paths, secrets, and persistence

- Build a separate Python image for Pipeline 1 and Pipeline 2: their requirements, CUDA wheel choices, and model stacks differ. Build a Node image for Next.js and use `npm ci` from the lockfile.
- Keep model weights as versioned deployment artifacts or mount them read-only from host storage. Verify every required file on image startup; Pipeline 2 expects make/model, color, and damage checkpoints.
- Mount persistent storage for PostgreSQL, snapshots, merged event JSON, and any cache that must survive restart. Docker volumes survive container replacement; a container's writable layer does not.
- Use a named Docker volume for the live Postgres data directory. Back up/transfer with `pg_dump`/`pg_restore` or a tested database backup workflow; do not copy a running `pgdata` directory between machines.
- Use a shared volume for `output/snapshots` while P1 and P2 run on one host. For multi-host workers, replace local-only paths with shared object storage or a storage API; the current P2 worker cannot process S3-only snapshots.
- In Compose, use service DNS such as `db:5432` from containers. `127.0.0.1` inside a container means that same container, not the database container.
- Keep credentials out of Dockerfiles, source, image layers, and logs. Supply private runtime environment/secrets and restrict permissions. Do not bake the project `.env` into images.
- Exclude `.venv`, `node_modules`, `.next`, `.git`, `pgsql/pgdata`, output caches, and local logs from Docker build context. `.dockerignore` is required.
- Preserve the source-controlled schema/migration workflow; do not initialize production from ad hoc manual SQL or a copied raw database directory.

## 4. Scalability and capacity: what can be claimed

### Current bottlenecks and hard limits

1. **Pipeline 1 model replication:** The repository documents one worker/model set per camera. Memory and GPU contention may therefore grow with camera count; do not assume one shared model instance across streams.
2. **Pipeline 1 cap:** 50 is a configuration/code ceiling, not evidence that 50 cameras work on any particular GPU.
3. **Pipeline 2 is not currently elastic like the Pipeline 1 camera supervisor.** It runs one polling loop, claims one event at a time, and runs color → make/model → damage in sequence. It takes a database-wide PostgreSQL advisory lock, so a second worker against the same database exits rather than adding capacity. It does not currently watch backlog and create/stop workers.
4. **Pipeline 2 has useful groundwork, but not multi-worker operation yet:** claims use `FOR UPDATE SKIP LOCKED`, set an event to `processing`, reclaim stale work after a lease, retry failures up to a configured limit, and save each analysis stage. Those are useful for a competing-consumer design, but the global advisory lock blocks that design today. Removing the lock alone is not enough: test lease expiry, long model stages, stale-worker fencing, retries, and simultaneous row claims.
5. **Pipeline 2 GPU memory multiplies with worker processes:** each process lazily loads its own color, make/model, and damage model copies into module-level caches. More processes may improve throughput only until the GPU/CPU saturates, but can duplicate model VRAM and make OOM/latency worse. Workers currently do not select separate CUDA device IDs.
6. **Shared files:** P1 and P2 must see the same snapshots. A local path works on one host but prevents clean multi-host scaling without shared/object storage.
7. **DB as queue and event bus:** This is appropriate for the initial single-host/demo deployment. Measure event-write, claim/update, and `LISTEN/NOTIFY` load before introducing a separate broker.
8. **Video decoding and networking:** RTSP decode, image resize/encode, network jitter, reconnects, and disk I/O can bottleneck before neural-network inference does.
9. **Model artifacts/licensing:** Verify model files and their provenance/version as part of the image build. Pipeline 1 dependencies include Ultralytics, whose repository documentation flags AGPL-3.0; review applicable code/model licenses before redistributing a production image.

### Can Pipeline 2 be made dynamic and scalable like Pipeline 1?

**Yes, but it is not implemented that way today, and it should scale by analysis backlog—not by camera count.** Pipeline 1's current “dynamic” behavior means its supervisor listens for camera changes, reconciles the enabled DB camera list, and starts/stops a per-camera process up to its configured cap. It is not GPU-load-aware autoscaling. Pipeline 2 has no camera workers: it consumes persisted vehicle events, so adding a worker in response to every camera would be the wrong scaling unit.

Recommended progression:

1. **Make the single worker observable first:** expose pending/processing/failed counts, oldest pending-event age, events completed per minute, per-stage latency, GPU/VRAM, CPU, and failure/retry counts. Keep P1 priority and a bounded P2 backlog policy explicit.
2. **Make claims safely concurrent:** remove or replace the current one-worker advisory lock only after tests prove multiple workers can claim different rows, recover expired claims, avoid overwriting newer results, and handle a worker dying mid-stage. Keep `FOR UPDATE SKIP LOCKED` and compare-and-set/fencing conditions. Add an owner/lease token and heartbeat if any model stage can run longer than the lease; tune retries and failed-event visibility rather than retrying forever.
3. **Use a bounded GPU worker pool:** start with one long-lived P2 process per GPU, each loading the three models once and assigned to that GPU. Process events from a bounded shared queue. Add concurrency only when measurements show a throughput gain without VRAM exhaustion or harmful GPU contention. Do not fork a new process/model set for every camera or event.
4. **Autoscale on backlog signals:** a controller may add/remove workers based on oldest-event age, pending queue length, measured per-worker throughput, GPU memory/utilization, and CPU headroom. Include minimum/maximum workers, cooldown/hysteresis, backpressure, and graceful shutdown. Compose can run the services but does not implement this metrics-driven controller by itself.
5. **For multiple GPU hosts:** partition/schedule workers by node and GPU, retain camera/node ownership where P1 runs, use shared snapshot/object storage, and test DB claim throughput and failover. If P2 models are moved between GPUs, each worker must be explicitly given a device; automatic device discovery is not work scheduling.

P2 can therefore become horizontally scalable while preserving one logical product/database, but that is a code/design change and requires load/failure tests. The safest near-term path is one P2 worker on the current deployment, then two explicitly assigned GPU workers after concurrency protections and metrics are implemented—not simply raising a Compose replica count.

### Capacity model to use

For `N` cameras sampled at `F` inference frames per second per camera, the approximate detector demand is:

```text
required detector throughput = N × F inference frames/second
```

This is only the inference input rate. Add the separate costs for decoding each source stream, tracking, OCR/plate crops, snapshot encoding/writes, API preview frames, and Pipeline 2 work. Measure Pipeline 2 in completed events/second and oldest pending-event age. If event arrival rate stays at or above processing rate, its backlog grows without bound.

Do not translate GPU marketing TOPS into camera count. Benchmark using the actual detector/checkpoints, camera resolution/codec/FPS, target inference sampling, number of camera workers, and target host.

### Linux production target: two L4s, 40 cameras, then scale-out

The stated server—Xeon Silver, 128 GB RAM, and 2 × NVIDIA L4 24 GB—is a plausible test/production candidate, not a verified capacity result. Balanced evenly, 40 cameras would initially mean 20 cameras per L4. That is a more defensible starting test than assuming 50 per card, but it still needs testing with the actual RTSP profile and end-to-end software.

The official L4 specification lists 24 GB GDDR6, 300 GB/s memory bandwidth, and 72 W maximum board power. It is a passive card and requires suitable chassis airflow. NVIDIA's archived DeepStream 7.1 performance table reports **984 aggregate GPU FPS** on an L4 for its YOLOv8s INT8, 640×640, TensorRT + NvDCF configuration, and 893 FPS for YOLOv9t FP16 + NvDCF. The document describes its own sample/configuration and says peak results disable output rendering. These figures are *not* this project's YOLO11/plate OCR/Pipeline 2/Next.js workload, and should not be converted into a promised camera count.

As a useful warning rather than a prediction, 50 cameras each requiring detection on every 30 FPS frame would require 1,500 detector frames/second per L4 before extra project work. That already exceeds the cited 984 FPS result for NVIDIA's different YOLOv8s/NvDCF configuration. If the detector samples fewer frames per camera, the inference demand is lower (`cameras × inference FPS`), but decoding all source streams, plate OCR, tracking, snapshots, preview encoding, and CPU/network overhead remain. The project's current one-worker/model-set-per-camera design may also duplicate model memory and incur process overhead. **Do not promise 50 cameras/L4, nor treat the two-L4/40-camera plan as proven, until the project's own sustained test passes.**

Suggested implementation path toward higher density:

1. First measure the existing per-camera process baseline and its actual inference sampling. Profile CPU decode, model inference, plate OCR, tracking, snapshots, annotated JPEG, and Pipeline 2 separately.
2. Then optimize only measured bottlenecks: hardware decode where supported, reduced/resized preview separate from source snapshots, bounded JPEG/preview work, TensorRT/ONNX only with a parity check, batched/shared inference only after safely changing the per-camera process design, and asynchronous Pipeline 2 queues with age/priority limits.
3. Assign each worker group explicitly to one GPU; monitor GPU utilization, VRAM, temperature/throttling, CPU, frame age, dropped frames, inference throughput, event latency, and Pipeline 2 queue age. Compose GPU reservations grant access but do not autoschedule cameras between devices or nodes.
4. For many hosts, add a scheduler/worker agent with leases and health checks, camera ownership/failover, GPU-aware placement, backpressure, and a shared media/event storage strategy. Keep camera ownership identity even if the UI presents one logical system.

At the target of **50 measured cameras per L4**, 2,500 cameras would be 50 L4 cards before headroom. With two L4s per host, that arithmetic is 25 fully loaded hosts; it gives no room for a host outage or maintenance, so production would require additional spare capacity based on the measured per-GPU service level and an N+1 failure policy. Two L4s in one server would represent only 100 cameras at that aspirational density—not 2,500. Standardizing on L4 simplifies driver/runtime/model testing, but each server still needs appropriate PCIe lanes, power, chassis airflow, CPU decode capacity, network ingress, storage, and monitoring. Kubernetes or another real multi-host orchestrator may eventually schedule GPU worker pods; Compose is a single-host deployment tool, not the 2,500-camera scheduler.

If full continuous recording is also required, size storage and ingress independently from GPU count. At 2,500 cameras and a nominal 4 Mbps each, incoming recording traffic is about 10 Gbps (before overhead) and storage is about 108 TB/day or 3.24 PB per 30 days. This is a separate distributed storage/NVR project, not a local Docker volume sizing tweak.

### 5060 Ti / 4060 Ti decision

The RTX 5060 Ti 16 GB is a reasonable **candidate** for the first 10-camera GPU trial; the RTX 4060 Ti 16 GB is also a valid comparison card if substantially cheaper. Their equal VRAM means neither card automatically solves the model-memory footprint. The newer card's higher bandwidth may help some workloads, but no benchmark in this repository establishes either card's sustained camera capacity. Compare them on the same recorded test, precision, model versions, and camera profile before buying for a promised capacity.

## 5. Test plan before a camera-capacity claim

### Phase A — database and one-camera correctness

1. Start PostgreSQL and run the source-controlled Pipeline 1 schema check. Confirm the dashboard's required columns, including `events.snapshot_context`, exist on the **same database URL** used by Pipeline 1, Pipeline 2, and Next.js.
2. Run the existing root launcher once. Keep its service consoles and confirm the Pipeline 1 health endpoint, the Pipeline 2 worker startup, and Next.js production startup.
3. Use the existing Pakistan footage through the RTSP test publisher, not a direct-file-only shortcut, to exercise the real RTSP route.
4. Confirm one vehicle flows through: detection/tracking → event row → vehicle/plate/context snapshots → annotated live frame → Pipeline 2 color/make/model/damage stages → same event visible in dashboard.
5. Restart the services and confirm no duplicate event, lost snapshot, stuck `processing` event, or unbounded retry is created.

### Phase B — GPU and multi-camera load

Use the same real Pakistan footage, stream profile, model versions, and settings for each concurrency step: **1 → 2 → 4 → 8 → 10 cameras** on the test GPU. Run a warm-up, then a sustained test long enough to reveal memory growth, reconnect behavior, and queue backlog. Replay it through the actual RTSP path where applicable; repeated copies of one video measure load, not independent-scene accuracy. Record:

- Per-camera configured FPS and actual decoded/inference FPS; frame age and dropped-frame/reconnect count.
- P50/P95/P99 event-to-dashboard latency, event arrival rate, Pipeline 2 completion rate, and oldest pending-event age.
- GPU utilization, VRAM high-water mark, temperature/power throttling, CPU per core, RAM, disk throughput/free space, and database connection/latency.
- Snapshot/annotated-frame correctness and all six vehicle labels; duplicates and missed/partial vehicles on the Pakistan footage.
- Startup, GPU visibility, container restart recovery, DB restart recovery, and behavior when a camera/network is disconnected.

Set numerical acceptance targets with the project owner before the test (per-camera FPS, maximum event latency, allowable drops, and minimum free VRAM/disk). A run passes only if all targets hold for the sustained window and the backlog does not keep increasing. Publish the measured result with the exact host/GPU/driver/model/camera profile—not as a universal camera count.

### Phase C — 10-camera gate, then production capacity gates

- If one GPU sustains 10 streams within the agreed targets, save the Compose config, image tags, driver/CUDA versions, test logs, and monitoring snapshot as the reproducible demo baseline.
- If VRAM or inference saturates, reduce per-camera inference sampling only if detection recall on the Pakistan footage remains acceptable; otherwise distribute camera groups across additional GPU hosts.
- Before adding multiple Pipeline 2 replicas, redesign the global advisory lock into explicit queue ownership/shards or remove it with proven safe claims, then test concurrent workers. Do not simply increase Compose replicas.
- Before claiming the proposed hardware target, repeat the sustained test on the exact Linux host with **2 × L4 and 40 simultaneous RTSP cameras**, then run a separate 50-camera-per-L4 density test. A 40-camera pass does not prove 50 per card; test the complete workload, not just detector FPS.
- Only after one-node results, prove multi-host camera leases, failover, database/event throughput, storage/network capacity, and N+1 behavior at increasing fleet sizes. Do not extrapolate directly from one camera, a vendor benchmark, or one L4 to 2,500.
- For hundreds/thousands of cameras, use camera-to-edge/GPU-worker assignment, shared durable event/object storage, central monitoring, controlled backpressure, and a production scheduler. 2,500 cameras is a distributed system, not a single-GPU Compose target.

## 6. Proposed delivery roadmap

1. **Make the current Windows baseline healthy:** apply P1 schema on the target DB; use root `run.bat`; verify the full one-camera path and fix any startup blockers.
2. **Freeze reproducible inputs:** pin Node/Python/CUDA/framework versions and all model artifact hashes. Keep private secrets and live DB data out of source/image artifacts.
3. **Implement Linux production deployment:** multi-stage images; Compose services; source-controlled migration job; explicit health checks; persistent PostgreSQL and recording/snapshot volumes; demo-only MediaMTX/publisher profile. Provide one root `run.sh` and a Windows `run.bat` wrapper over the Compose definition; neither integrated Docker launcher exists yet.
4. **Validate CPU containers first:** ensure migrations, API, dashboard, one RTSP stream, snapshots, and Pipeline 2 work without GPU assumptions.
5. **Enable GPU in inference containers:** verify host passthrough, torch CUDA, ONNX Runtime provider (where used), model load, and inference output inside each container.
6. **Run the Pakistan-footage 1–10 camera load test:** tune only from measured bottlenecks; record accuracy and acceptance results.
7. **Validate recording separately:** select raw/annotated/event clip behavior and retention; test segment recovery, full-disk safeguards, persistent mount, authorized playback, and capacity with expected bitrates.
8. **Run the 40-camera/two-L4 and 50-camera-per-L4 tests before claiming production density.** Scale beyond one host only after measured single-host results; redesign queue/storage ownership and Pipeline 2 concurrency before adding replicas.

## 7. Tomorrow's presentation outline

1. **Goal:** one portable, GPU-capable, production-shaped CPK demo.
2. **Current architecture:** Pipeline 1 detects/tracks, PostgreSQL stores events, Pipeline 2 enriches events, Next.js shows live annotated output.
3. **Current known gap:** target PC schema is behind code (`snapshot_context`); fix schema and prove one-camera end-to-end before a GPU claim.
4. **Container design:** separate Compose services; shared persistent storage; GPU passed only to inference services.
5. **GPU setup:** Windows uses Docker Desktop + WSL2 GPU passthrough; dedicated deployment recommendation is native Linux + NVIDIA Container Toolkit.
6. **10-camera test:** benchmark RTX 5060 Ti 16 GB against 4060 Ti 16 GB with the actual Pakistan footage and full pipeline metrics.
7. **Validation plan:** test the full Pakistan-footage flow first, then 1–10 cameras on the test GPU and 40 cameras on the proposed two-L4 Linux server.
8. **Honest scale statement:** 40 cameras on two L4s and 50 cameras/L4 are unverified targets; DeepStream numbers are not transferable guarantees. At that target, 2,500 cameras means at least 50 L4s, multiple hosts, spare capacity, and PB-scale recording if continuous footage is retained.
9. **Decision / next step:** approve hardware test, capacity targets, retention profile, and Linux Compose implementation.

## 8. Repository evidence and external references

Repository sources reviewed: root `README.md`, `run.ps1`, `pipeline_1/README.md`, `pipeline_1/main.py`, `pipeline_1/sql/schema.sql`, `pipeline_2/run.bat`, `pipeline_2/worker.py`, `pipeline_2/model.py`, `next.js/README.md`, `next.js/src/lib/data-service.ts`, `next.js/sql/frontend.sql`, and the two existing Next.js Compose files.

External documentation (checked 1 December 2026):

- Docker Desktop GPU on Windows: <https://docs.docker.com/desktop/features/gpu/>
- Compose GPU device reservations: <https://docs.docker.com/compose/how-tos/gpu-support/>
- Compose startup health ordering: <https://docs.docker.com/compose/how-tos/startup-order/>
- Docker data persistence/volumes: <https://docs.docker.com/engine/storage/>
- MediaMTX recording/retention: <https://mediamtx.org/docs/features/record>
- NVIDIA L4 GPU specifications/datasheet: <https://www.nvidia.com/en-us/data-center/l4/>
- NVIDIA DeepStream 7.1 performance table (archived): <https://archive.docs.nvidia.com/metropolis/deepstream/7.1/text/DS_Performance.html>
- NVIDIA Container Toolkit: <https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html>
- Kubernetes GPU scheduling: <https://kubernetes.io/docs/tasks/manage-gpus/scheduling-gpus/>
