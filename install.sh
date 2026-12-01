#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fail() {
  echo "[ERROR] $*" >&2
  exit 1
}

for command_name in git npm node; do
  command -v "$command_name" >/dev/null 2>&1 || fail "$command_name is required; install it and rerun install.sh."
done

NODE_MAJOR="$(node --version | sed -E 's/^v([0-9]+).*/\1/')"
if [ "$NODE_MAJOR" -lt 20 ]; then
  fail "Node.js 20 or newer is required; found $(node --version)."
fi

if [ ! -f "$ROOT_DIR/.env" ]; then
  cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
  echo "[ENV] Created .env from .env.example. Fill in the required values before run.sh."
fi

ROOT_GIT="$(git -C "$ROOT_DIR" rev-parse --show-toplevel 2>/dev/null || true)"
if [ "$ROOT_GIT" = "$ROOT_DIR" ]; then
  git -C "$ROOT_DIR" lfs version >/dev/null 2>&1 || fail "Git LFS is required. Install git-lfs, then rerun install.sh."
  git -C "$ROOT_DIR" lfs pull
fi

for model in \
  "$ROOT_DIR/pipeline_2/models/best_model.pth" \
  "$ROOT_DIR/pipeline_2/models/efficientnet_b3_stanford300_augv2_best.pt" \
  "$ROOT_DIR/pipeline_2/models/car_damage.pt"; do
  [ -f "$model" ] || fail "Required model file is missing: ${model#"$ROOT_DIR"/}. Restore Git LFS files and rerun install.sh."
  [ "$(wc -c < "$model")" -ge 1048576 ] || fail "Model file is incomplete: ${model#"$ROOT_DIR"/}. Run 'git lfs pull' and rerun install.sh."
done

echo "[PIPELINE 1] Installing Python dependencies and selecting the available CPU/GPU runtime..."
bash "$ROOT_DIR/pipeline_1/run.sh" --install-only

echo "[PIPELINE 2] Installing Python dependencies and selecting the available CPU/GPU runtime..."
bash "$ROOT_DIR/pipeline_2/run.sh" --install-only

PYTHON="$ROOT_DIR/pipeline_1/.venv/bin/python"
eval "$("$PYTHON" -c 'import shlex,sys; from dotenv import dotenv_values; [print("export %s=%s" % (k, shlex.quote(v))) for k,v in dotenv_values(sys.argv[1]).items() if v is not None]' "$ROOT_DIR/.env")"

echo "[NEXT] Installing locked dependencies and building the production application..."
(
  cd "$ROOT_DIR/next.js"
  npm ci --no-audit --no-fund
  npm run build
)

echo "[OK] Installation complete. Configure the private .env, then run ./run.sh."
