"""Karachi vehicle taxonomy: fine-grained labels + mapping to the DB schema.

The existing ``events.vehicle_type`` CHECK constraint only allows
car/rickshaw/htv/van/pickup/bike/bus/truck.  The classifier/detector work with
finer labels (hatchback, sedan, SUV, minibus, motorcycle, ...); the fine label
is stored in ``analysis.fine_vehicle_type`` and the coarse DB value in
``vehicle_type`` so the dashboard keeps working unchanged.
"""
from __future__ import annotations

FINE_VEHICLE_TYPES = [
    "car_hatchback", "car_sedan", "suv_crossover", "pickup", "van",
    "minibus", "bus", "truck", "htv", "rickshaw", "motorcycle",
    "bicycle", "other_vehicle",
]

# fine label -> events.vehicle_type value allowed by pipeline_1/sql/schema.sql
DB_VEHICLE_TYPE = {
    "car_hatchback": "car", "car_sedan": "car", "car": "car",
    "suv_crossover": "car", "suv": "car",
    "pickup": "pickup", "van": "van", "minibus": "van",
    "bus": "bus", "truck": "truck", "htv": "htv",
    "rickshaw": "rickshaw", "auto_rickshaw": "rickshaw",
    "motorcycle": "bike", "bike": "bike", "bicycle": "bike",
    "other_vehicle": "car", "other": "car",
}

# COCO-pretrained RF-DETR fallback class names -> fine label.
COCO_TO_FINE = {
    "car": "car_sedan", "motorcycle": "motorcycle", "bus": "bus",
    "truck": "truck", "bicycle": "bicycle",
}

COLOURS = [
    "white", "black", "silver", "grey", "red", "blue", "brown", "beige",
    "green", "maroon", "gold", "yellow", "orange", "other",
]

# Make -> models common in Karachi. Aligned with
# pakistani_vehicle_ai/configs/make_model_classes.yaml (generation suffixes are
# a training-time refinement; the runtime head predicts make+model).
MAKE_MODELS = {
    "Suzuki": ["Mehran", "Alto", "Cultus", "Wagon R", "Swift", "Bolan",
               "Ravi", "Every", "APV", "Jimny"],
    "Toyota": ["Corolla", "Yaris", "Vitz", "Passo", "Aqua", "Prius",
               "Hilux", "Fortuner", "Prado", "Land Cruiser", "Hiace"],
    "Honda": ["Civic", "City", "BR-V", "Vezel", "HR-V", "Accord"],
    "Kia": ["Picanto", "Sportage", "Sorento", "Stonic", "Carnival"],
    "Hyundai": ["Tucson", "Elantra", "Sonata", "Santro", "Porter", "H-100"],
    "Changan": ["Alsvin", "Oshan X7", "Karvaan", "M9"],
    "MG": ["HS", "ZS"],
    "Haval": ["Jolion", "H6"],
    "Proton": ["Saga", "X70"],
    "Isuzu": ["D-Max", "N-Series"],
    "Daihatsu": ["Mira", "Move", "Hijet"],
    "Nissan": ["Dayz", "Note", "Sunny"],
    "Mitsubishi": ["Pajero", "Lancer", "Mirage"],
    "Other": ["Unknown"],
}

MAKES = list(MAKE_MODELS.keys())
# Flat model-head labels, e.g. "Suzuki Mehran".
MODEL_LABELS = [f"{make} {model}" for make, models in MAKE_MODELS.items()
                for model in models if model != "Unknown"]


def to_db_vehicle_type(fine_label: str | None) -> str:
    if not fine_label:
        return "car"
    return DB_VEHICLE_TYPE.get(fine_label.strip().lower().replace(" ", "_")
                               .replace("-", "_"), "car")


def normalize_detector_label(name: str | None) -> str | None:
    """Map a detector class name (COCO or fine-tuned) to a fine label."""
    if not name:
        return None
    key = name.strip().lower().replace(" ", "_").replace("-", "_")
    if key in FINE_VEHICLE_TYPES:
        return key
    if key in COCO_TO_FINE:
        return COCO_TO_FINE[key]
    aliases = {
        "auto_rickshaw": "rickshaw", "qingqi": "rickshaw",
        "motorbike": "motorcycle", "suv": "suv_crossover",
        "crossover": "suv_crossover", "hatchback": "car_hatchback",
        "sedan": "car_sedan", "minivan": "van", "coaster": "minibus",
        "dumper": "truck", "tanker": "htv", "trailer": "htv",
    }
    return aliases.get(key)


def split_make_model(label: str | None) -> tuple[str | None, str | None]:
    if not label:
        return None, None
    for make in sorted(MAKES, key=len, reverse=True):
        if label == make:
            return make, None
        if label.startswith(make + " "):
            return make, label[len(make) + 1:]
    return None, None
