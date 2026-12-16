"""
config.py — central configuration (paths are absolute and env-overridable).
"""

import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_ROOT = os.path.abspath(os.path.join(BASE_DIR, "..", "output"))
CAMERA_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")
EVENT_ID_PATTERN = re.compile(r"[0-9]{8}_[0-9A-Z]{8}\Z")


def _path(env_name, default):
    return os.getenv(env_name, os.path.join(BASE_DIR, default))


MAKE_MODEL_PATH = _path("MAKE_MODEL_PATH", "models/efficientnet_b3_stanford300_augv2_best.pt")
COLOR_MODEL_PATH = _path("COLOR_MODEL_PATH", "models/best_model.pth")
DAMAGE_MODEL_PATH = _path("DAMAGE_MODEL_PATH", "models/car_damage.pt")

MAKE_IMAGE_SIZE = 300    # Existing baseline checkpoint
COLOR_IMAGE_SIZE = 380   # Existing baseline checkpoint

# Optional Pakistan-specific checkpoints produced by the local fine-tuning trainer.
# Baseline weights remain active when these files are not present.
PAKISTANI_MAKE_MODEL_PATH = _path("PK_MAKE_MODEL_PATH", "models/pakistani_make_model.pth")
PAKISTANI_COLOR_MODEL_PATH = _path("PK_COLOR_MODEL_PATH", "models/pakistani_color.pth")
PAKISTANI_TYPE_MODEL_PATH = _path("PK_TYPE_MODEL_PATH", "models/pakistani_vehicle_type.pth")
PAKISTANI_MAKE_MIN_CONF = float(os.getenv("PK_MAKE_MIN_CONF", "0.55"))
PAKISTANI_COLOR_MIN_CONF = float(os.getenv("PK_COLOR_MIN_CONF", "0.45"))
PAKISTANI_TYPE_MIN_CONF = float(os.getenv("PK_TYPE_MIN_CONF", "0.55"))

DAMAGE_CONF = float(os.getenv("DAMAGE_CONF", "0.25"))  # YOLO detection threshold

TEST_IMAGES_DIR = _path("TEST_IMAGES_DIR", "test_images")


def validate_camera_id(camera_id):
    if not isinstance(camera_id, str) or not CAMERA_ID_PATTERN.fullmatch(camera_id) or camera_id in {".", ".."}:
        raise ValueError("camera_id must contain only letters, numbers, '.', '_' or '-'")
    return camera_id


def results_file_for_camera(camera_id):
    validate_camera_id(camera_id)
    override = os.getenv("RESULTS_FILE")
    if override:
        return override
    return DEFAULT_RESULTS_FILE


def results_file_for_event(event_id):
    if not isinstance(event_id, str) or not EVENT_ID_PATTERN.fullmatch(event_id):
        raise ValueError("event_id must match YYYYMMDD_XXXXXXXX")
    return os.path.join(OUTPUT_ROOT, "events", f"{event_id}.json")


DEFAULT_RESULTS_FILE = os.getenv(
    "RESULTS_FILE",
    os.path.join(OUTPUT_ROOT, "_unassigned", "pipeline_2", "results.json"),
)
RESULTS_FILE = DEFAULT_RESULTS_FILE

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
