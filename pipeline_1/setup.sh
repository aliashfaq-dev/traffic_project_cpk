#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON=/usr/bin/python3.12
if [ ! -x "$PYTHON" ]; then PYTHON=python3.12; fi
if [ ! -d .venv ]; then
  "$PYTHON" -m venv .venv || "$PYTHON" -m venv --without-pip .venv
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
  .venv/bin/python -m pip install --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cu128
  .venv/bin/python -m pip install "onnxruntime-gpu[cuda,cudnn]"
else
  echo "[WARN] NVIDIA GPU not detected; CPU fallback"
  .venv/bin/python -m pip install --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cpu
  .venv/bin/python -m pip install onnxruntime
fi

mkdir -p models samples cache logs
read -rsp "DATABASE_URL: " DATABASE_URL
echo
printf 'DATABASE_URL=%s\n' "$DATABASE_URL" > .env
.venv/bin/python tools/verify_db.py