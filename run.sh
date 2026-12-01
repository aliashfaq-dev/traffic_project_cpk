#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$ROOT_DIR/pipeline_1/.venv/bin/python"
LOG_DIR="$ROOT_DIR/output/logs"
PIDS=()
NAMES=()
LOGS=()

fail() {
  echo "[ERROR] $*" >&2
  exit 1
}

[ -f "$ROOT_DIR/.env" ] || fail "Private .env is missing. Run ./install.sh and configure it first."
[ -x "$PYTHON" ] || fail "Pipeline 1 is not installed. Run ./install.sh first."
[ -f "$ROOT_DIR/next.js/.next/BUILD_ID" ] || fail "Next.js production build is missing. Run ./install.sh first."
command -v curl >/dev/null 2>&1 || fail "curl is required for the Pipeline 1 health check."
command -v setsid >/dev/null 2>&1 || fail "setsid is required to manage service process groups."

eval "$("$PYTHON" -c 'import shlex,sys; from dotenv import dotenv_values; [print("export %s=%s" % (k, shlex.quote(v))) for k,v in dotenv_values(sys.argv[1]).items() if v is not None]' "$ROOT_DIR/.env")"

[ -n "${DATABASE_URL:-}" ] || fail "DATABASE_URL is missing in .env."
[ -n "${SERVICE_TOKEN:-}" ] || fail "SERVICE_TOKEN is missing in .env."
if [ -n "${PIPELINE_TOKEN:-}" ] && [ "$PIPELINE_TOKEN" != "$SERVICE_TOKEN" ]; then
  fail "SERVICE_TOKEN and PIPELINE_TOKEN differ in .env."
fi
export PIPELINE_TOKEN="${PIPELINE_TOKEN:-$SERVICE_TOKEN}"
export PIPELINE_URL="${PIPELINE_URL:-${SERVICE_URL:-http://127.0.0.1:8000}}"
export SERVICE_WS_URL="${SERVICE_WS_URL:-ws://127.0.0.1:8000}"
export VIDEO_DIR="$ROOT_DIR/videos"
export PIPELINE_SNAPSHOT_ROOT="$ROOT_DIR/output/snapshots"
export CACHE_DIR="$ROOT_DIR/next.js/.cache/images"
export PYTHONPATH="$ROOT_DIR/pipeline_1${PYTHONPATH:+:$PYTHONPATH}"
export CPK_SKIP_SETUP=1

mkdir -p "$LOG_DIR" "$VIDEO_DIR" "$PIPELINE_SNAPSHOT_ROOT" "$CACHE_DIR"

start_service() {
  local name="$1"
  local directory="$2"
  local logfile="$3"
  shift 3
  (
    cd "$directory"
    exec setsid "$@"
  ) >"$logfile" 2>&1 &
  local pid=$!
  PIDS+=("$pid")
  NAMES+=("$name")
  LOGS+=("$logfile")
  echo "[$name] started (PID $pid); log: ${logfile#"$ROOT_DIR"/}"
}

stop_services() {
  local pid
  for pid in "${PIDS[@]}"; do
    kill -TERM -- "-$pid" 2>/dev/null || true
  done
  for pid in "${PIDS[@]}"; do
    wait "$pid" 2>/dev/null || true
  done
}
trap stop_services EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

start_service "P1 API/WebSocket" "$ROOT_DIR/pipeline_1" "$LOG_DIR/pipeline1-api.log" \
  "$PYTHON" -m service.app

HEALTHY=0
for attempt in $(seq 1 60); do
  if curl --silent --fail --max-time 2 http://127.0.0.1:8000/health >/dev/null; then
    HEALTHY=1
    break
  fi
  if ! kill -0 "${PIDS[0]}" 2>/dev/null; then
    tail -n 40 "${LOGS[0]}" >&2 || true
    fail "Pipeline 1 API exited before becoming healthy."
  fi
  sleep 1
done
[ "$HEALTHY" -eq 1 ] || fail "Pipeline 1 API did not become healthy at http://127.0.0.1:8000/health."

start_service "P1 supervisor" "$ROOT_DIR/pipeline_1" "$LOG_DIR/pipeline1-supervisor.log" \
  bash "$ROOT_DIR/pipeline_1/run.sh"

echo "[NEXT] Applying the frontend database schema..."
(
  cd "$ROOT_DIR/next.js"
  npm run db:migrate
)

start_service "P2 worker" "$ROOT_DIR/pipeline_2" "$LOG_DIR/pipeline2-worker.log" \
  bash "$ROOT_DIR/pipeline_2/run.sh" --worker
start_service "Next.js" "$ROOT_DIR/next.js" "$LOG_DIR/nextjs.log" npm start

echo "[OK] Services are running. Dashboard: http://localhost:3000"
echo "[INFO] Press Ctrl+C to stop the services. Linux run.sh expects PostgreSQL and RTSP cameras to be configured externally."

while true; do
  for index in "${!PIDS[@]}"; do
    if ! kill -0 "${PIDS[$index]}" 2>/dev/null; then
      set +e
      wait "${PIDS[$index]}"
      exit_code=$?
      set -e
      echo "[ERROR] ${NAMES[$index]} stopped (exit $exit_code)." >&2
      tail -n 60 "${LOGS[$index]}" >&2 || true
      exit "$exit_code"
    fi
  done
  sleep 2
done
