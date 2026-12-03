# Pipeline 2 deployment (Vercel Daemon)

Pipeline 2 is a long-running PostgreSQL polling worker. It is deployed as a Vercel
Daemon, not as a Python HTTP service. The daemon is configured in the repository
root `vercel.json` and runs `python worker.py` from this directory.

## Required production environment variables

Configure these in the Vercel project's **Production** environment. Configure the
same S3 settings in the environment where Pipeline 1 runs:

- `DATABASE_URL`: the same PostgreSQL connection string used by Pipeline 1.
- `AWS_ENDPOINT_URL_S3`: S3-compatible endpoint. For Cloudflare R2, use
  `https://<account-id>.r2.cloudflarestorage.com`. For AWS S3, leave it empty.
- `AWS_ACCESS_KEY_ID`: storage access key.
- `AWS_SECRET_ACCESS_KEY`: storage secret key.
- `AWS_REGION`: use `auto` for R2, or the bucket's AWS region for S3.
- `S3_BUCKET`: the same bucket name used by Pipeline 1 (default: `alpr-snapshots`).

Never commit real credentials. Use Vercel's encrypted environment-variable settings.

## Frontend, API relay, and camera-host wiring

The Next.js service is the public entrypoint. The root `vercel.json` routes
`/internal/ingest/*` to the FastAPI `pipeline-one` service and all other paths
to `nextjs`. Next.js also has a private service binding named `PIPELINE_URL`
for server-side API calls to `pipeline-one`.

The camera supervisor must run on a persistent machine that can reach the
cameras (your PC or a VPS), not inside a request-driven Vercel Function. The
repository's `pipeline_1/main.py` is the DB-driven supervisor. It launches one
camera worker per enabled database camera and connects to the Vercel WebSocket
relay. Its worker command now uploads snapshots to S3 instead of forcing local
storage.

Configure these variables in the Vercel project's **Production** environment:

- `DATABASE_URL`: shared PostgreSQL connection string for Next.js, FastAPI,
  and the Pipeline 2 daemon.
- `SERVICE_TOKEN` and `PIPELINE_TOKEN`: use the same long random secret.
  FastAPI validates `SERVICE_TOKEN`; Next.js sends `PIPELINE_TOKEN`.
- `SESSION_SECRET`: at least 32 random characters.
- `ADMIN_BOOTSTRAP_EMAIL` and `ADMIN_BOOTSTRAP_PASSWORD`: initial dashboard
  administrator credentials.
- `SERVICE_AUTOSTART_STREAMS=false`: production cameras are started by the
  external DB supervisor, not by subprocesses inside the API Function.
- `DATABASE_URL_DIRECT`: direct Neon connection string if the dashboard
  needs PostgreSQL LISTEN/NOTIFY; otherwise it may be omitted.
- `GEMINI_API_KEY`: optional, only if the dashboard's AI assistant is enabled.
- The shared `AWS_ENDPOINT_URL_S3`, `AWS_ACCESS_KEY_ID`,
  `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, and `S3_BUCKET` values.

On the persistent camera host, configure the same `DATABASE_URL`,
`SERVICE_TOKEN`, and S3 variables, plus:

- `SERVICE_WS_URL=wss://cpkk-ali-4be7.vercel.app`

Then run `pipeline_1/run.sh` (Linux/macOS) or `pipeline_1/run.bat` (Windows).
The supervisor reads enabled camera assignments from PostgreSQL and pushes
frames/events through the Vercel WebSocket relay. Keep that host online and
ensure it can reach the RTSP cameras. Do not expose camera credentials in
frontend variables.

The project-level `DATABASE_URL` and S3 variables are shared by the Next.js
service, Pipeline 1 API, and Pipeline 2 daemon. The frontend reads event images
from S3; local snapshot directories are only a development fallback.

## Shared snapshot flow

Pipeline 1 uploads each vehicle image to S3 before inserting its event into
PostgreSQL. The PostgreSQL row stores `storage=s3`, `s3_bucket`, and
`vehicle_key`. Pipeline 2 downloads that object into a temporary local cache,
runs its models, persists each analysis stage to PostgreSQL, and removes the
temporary copy. This avoids depending on a local disk shared between Vercel
services; Vercel Daemons do not provide persistent shared local storage.

If Pipeline 1 has no working S3 credentials, its events are marked as local and
the remote daemon cannot read their images. Configure S3 before expecting the
daemon to process new events. Existing local-only events must be re-emitted or
their images uploaded and their database rows updated with the matching S3
metadata.

## Model checkpoints

The three model checkpoints are tracked with Git LFS. The daemon Dockerfile
downloads the real LFS objects during image build; the repository's small LFS
pointer files are not valid model weights.

## Local verification

From `pipeline_2/`:

```bash
python -m pip install -r requirements.txt
python -m pip install torch==2.15.0+cpu torchvision==0.29.2+cpu --index-url https://download.pytorch.org/whl/cpu
pytest -q tests/test_worker.py tests/test_event_results.py
```

The Vercel daemon runs in production only. Its instance map is currently empty
so it stays paused until the required production secrets are added and verified.
After configuring the variables above, set `daemons.pipeline-two.instances` to
`{ "iad1": 1 }` and deploy to production. The worker uses a PostgreSQL advisory
lock to prevent duplicate consumers. Its local cache is disposable; PostgreSQL
and S3 remain the durable sources of truth.

## Vercel Hobby plan limit

Vercel's published Hobby allowance includes 5 Daemon active-CPU hours and
420 GB-hours of provisioned memory per month. This daemon requests 2 GiB, so
running it continuously for a 30-day month would use about 1,440 GB-hours
(2 GiB x 720 hours), well above the Hobby allowance. Hobby cannot purchase
additional usage. That is why the daemon's `instances` map is empty for now.

To run Pipeline 2 24/7 on Vercel, review the Pro plan and usage charges, then
set `daemons.pipeline-two.instances` to `{ "iad1": 1 }` after adding all
production variables. Otherwise, run the same Docker image on a persistent VPS
or background-worker host and keep Vercel for the frontend/API.

The Vercel FastAPI service uses the lightweight `pipeline_1/requirements.txt`.
The camera host installs both `requirements.txt` and
`requirements-worker.txt`; the Windows and Linux launchers do this
automatically.
