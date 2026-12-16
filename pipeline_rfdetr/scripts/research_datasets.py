#!/usr/bin/env python3
"""Non-commercial datasets: BENCHMARK / RESEARCH ONLY.

Pakistani Cars/VMMR (CC BY-NC), BDD100K, CompCars, VeRi-776 and VehicleID
must never silently enter the production training path.  This script only
prints source/licence info, and only with an explicit --research-only flag.
Checkpoints trained on them are benchmark-only unless the authors grant
commercial permission in writing.
"""
from __future__ import annotations

import argparse
import sys

DATASETS = {
    "pakistani-cars": ("129k images, 94 make/model classes, CC BY-NC 4.0",
                       "https://www.kaggle.com/datasets/fhsabf/pakistani-cars-dataset"),
    "bdd100k": ("100k driving images, non-commercial/research",
                "https://huggingface.co/datasets/dronefreak/BDD100K"),
    "compcars": ("136k car images, non-commercial research only",
                 "https://mmlab.ie.cuhk.edu.hk/datasets/comp_cars/"),
    "veri-776": (">50k images/776 vehicles, non-commercial on request",
                 "https://github.com/JDAI-CV/VeRidataset"),
    "vehicleid": ("221k images, academic only", "https://www.pkuml.org/2016"),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--research-only", action="store_true",
                    help="acknowledge benchmark/research-only use")
    args = ap.parse_args()
    if not args.research_only:
        print("REFUSED: these datasets are non-commercial/research-only.\n"
              "Production path: Wikimedia Commons (permissive), audited CC BY "
              "Roboflow sets, synthetic plates, own footage.\n"
              "Re-run with --research-only for benchmark information.")
        sys.exit(2)
    print("WARNING: benchmark/research use only. Do not deploy checkpoints "
          "trained on these commercially without written permission.\n")
    for name, (desc, url) in DATASETS.items():
        print(f"- {name}: {desc}\n  {url}")
    print("\nMark manifest rows from these sources research_only=1 and "
          "licence=non-commercial so training scripts gate them.")


if __name__ == "__main__":
    main()
