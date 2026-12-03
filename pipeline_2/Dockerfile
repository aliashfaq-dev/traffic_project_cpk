FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/app/.venv \
    PATH=/app/.venv/bin:$PATH

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates curl ffmpeg libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/pipeline_2
RUN python -m venv /app/.venv

COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir --upgrade pip setuptools wheel \
    && python -m pip install --no-cache-dir \
       torch==2.15.0+cpu torchvision==0.29.2+cpu \
       --index-url https://download.pytorch.org/whl/cpu \
    && python -m pip install --no-cache-dir -r /tmp/requirements.txt

COPY . .
# GitHub stores these checkpoints as Git LFS pointers. Fetch the real public LFS objects
# into the image so the daemon does not try to load the tiny pointer text files.
RUN set -eux; \
    curl -fL --retry 3 --retry-all-errors --retry-delay 2 \
      https://media.githubusercontent.com/media/aliashfaq-dev/traffic_project_cpk/main/pipeline_2/models/best_model.pth \
      -o models/best_model.pth; \
    curl -fL --retry 3 --retry-all-errors --retry-delay 2 \
      https://media.githubusercontent.com/media/aliashfaq-dev/traffic_project_cpk/main/pipeline_2/models/efficientnet_b3_stanford300_augv2_best.pt \
      -o models/efficientnet_b3_stanford300_augv2_best.pt; \
    curl -fL --retry 3 --retry-all-errors --retry-delay 2 \
      https://media.githubusercontent.com/media/aliashfaq-dev/traffic_project_cpk/main/pipeline_2/models/car_damage.pt \
      -o models/car_damage.pt; \
    python -c "from pathlib import Path; files = [Path('models/best_model.pth'), Path('models/efficientnet_b3_stanford300_augv2_best.pt'), Path('models/car_damage.pt')]; missing = [str(p) for p in files if not p.is_file() or p.stat().st_size < 1000000]; assert not missing, 'Missing or incomplete model weights: ' + ', '.join(missing)"

CMD ["python", "worker.py"]
