FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/app/pipeline_1/.venv \
    PATH=/app/pipeline_1/.venv/bin:$PATH \
    HOME=/opt/model-home

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       bash ca-certificates ffmpeg libgl1 libglib2.0-0 libgomp1 libsm6 libxext6 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/pipeline_1
RUN python -m venv /app/pipeline_1/.venv

COPY requirements.txt /tmp/requirements.txt
COPY requirements-worker.txt /tmp/requirements-worker.txt
RUN python -m pip install --no-cache-dir --upgrade pip setuptools wheel \
    && python -m pip install --no-cache-dir \
       torch==2.15.0 torchvision==0.29.2 \
       --index-url https://download.pytorch.org/whl/cu128 \
    && python -m pip install --no-cache-dir -r /tmp/requirements.txt -r /tmp/requirements-worker.txt \
    && (python -m pip uninstall -y onnxruntime onnxruntime-gpu || true) \
    && python -m pip install --no-cache-dir 'onnxruntime-gpu[cuda,cudnn]'

COPY . .
RUN python -c "from pathlib import Path; files = [Path('models/yolo11n.pt'), Path('models/yolo11m.pt')]; missing = [str(p) for p in files if not p.is_file() or p.stat().st_size < 1000000]; assert not missing, 'Missing or incomplete model weights: ' + ', '.join(missing)"
RUN mkdir -p "$HOME" \
    && chmod 1777 "$HOME" \
    && python -c "from fast_alpr import ALPR; ALPR(detector_model='yolo-v9-s-608-license-plate-end2end', detector_providers=['CPUExecutionProvider'], ocr_model='cct-s-v2-global-model', ocr_device='cpu', ocr_providers=['CPUExecutionProvider']); ALPR(detector_model='yolo-v9-t-384-license-plate-end2end', detector_providers=['CPUExecutionProvider'], ocr_model='cct-xs-v2-global-model', ocr_device='cpu', ocr_providers=['CPUExecutionProvider'])"

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "8000"]
