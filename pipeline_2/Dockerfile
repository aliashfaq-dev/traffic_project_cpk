FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/app/.venv \
    PATH=/app/.venv/bin:$PATH

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates ffmpeg libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/pipeline_2
RUN python -m venv /app/.venv

COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir --upgrade pip setuptools wheel \
    && python -m pip install --no-cache-dir \
       torch==2.15.0 torchvision==0.29.2 \
       --index-url https://download.pytorch.org/whl/cu128 \
    && python -m pip install --no-cache-dir -r /tmp/requirements.txt

COPY . .
RUN python -c "from pathlib import Path; files = [Path('models/best_model.pth'), Path('models/efficientnet_b3_stanford300_augv2_best.pt'), Path('models/car_damage.pt')]; missing = [str(p) for p in files if not p.is_file() or p.stat().st_size < 1000000]; assert not missing, 'Missing or incomplete model weights: ' + ', '.join(missing)"

CMD ["python", "worker.py"]
