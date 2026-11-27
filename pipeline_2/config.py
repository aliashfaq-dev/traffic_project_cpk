"""
config.py — central configuration (paths are absolute and env-overridable).
"""

import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _path(env_name, default):
    return os.getenv(env_name, os.path.join(BASE_DIR, default))


MAKE_MODEL_PATH = _path("MAKE_MODEL_PATH", "models/efficientnet_b3_stanford300_augv2_best.pt")
COLOR_MODEL_PATH = _path("COLOR_MODEL_PATH", "models/best_model.pth")
DAMAGE_MODEL_PATH = _path("DAMAGE_MODEL_PATH", "models/car_damage.pt")

MAKE_IMAGE_SIZE = 300    # TwinCar EfficientNet-B3
COLOR_IMAGE_SIZE = 380   # EfficientNet-B4

DAMAGE_CONF = float(os.getenv("DAMAGE_CONF", "0.25"))  # YOLO detection threshold

TEST_IMAGES_DIR = _path("TEST_IMAGES_DIR", "test_images")
RESULTS_FILE = _path("RESULTS_FILE", "outputs/results.json")

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
