#!/usr/bin/env python3
"""Build a classifier bootstrap dataset from Wikimedia Commons (public data).

Ali has no camera footage yet, so this is the production-safe starting point:
only permissive licences (CC0 / CC BY / CC BY-SA flagged / public domain),
licence + attribution recorded PER IMAGE, SHA-256 dedupe, quality filters,
class-balance report, and a human-QA queue — search results are retrieval
hints, NOT ground truth.  Nothing is downloaded into Git; output stays local.

Extends the idea of pakistani_vehicle_ai/scripts/collect_images.py with
per-make/model queries from the Karachi taxonomy and a licence register.

  python scripts/build_public_dataset.py --out data/public_classifier \
      --limit-per-model 120
Then QA qa_queue.jsonl, fill/confirm labels, and run
scripts/build_classifier_dataset.py to make train/val/test splits.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cpk_rfdetr.taxonomy import MAKE_MODELS  # noqa: E402

API = "https://commons.wikimedia.org/w/api.php"
PERMISSIVE = ("cc0", "public domain", "cc by ", "cc by-", "cc-by")
BLOCKED = ("nc", "nd", "noncommercial", "non-commercial", "no derivatives")


def licence_ok(licence: str) -> tuple[bool, str]:
    text = (licence or "").lower()
    if any(b in text for b in BLOCKED):
        return False, "blocked: non-commercial/no-derivatives"
    if "cc by-sa" in text or "cc-by-sa" in text:
        return True, "share-alike: attribution + SA obligations, review before commercial use"
    if any(p in text for p in PERMISSIVE):
        return True, "permissive with attribution"
    return False, f"unknown licence {licence!r}: skipped"


def api_get(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "CPK-dataset-builder/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def search_images(query: str, limit: int) -> list[dict]:
    data = api_get({
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}", "gsrnamespace": 6,
        "gsrlimit": limit, "prop": "imageinfo",
        "iiprop": "url|size|extmetadata|sha1", "iiurlwidth": 1024,
    })
    pages = (data.get("query") or {}).get("pages") or {}
    out = []
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}

        def field(name):
            return (meta.get(name) or {}).get("value", "")

        out.append({
            "title": page.get("title", ""), "page_id": page.get("pageid"),
            "url": info.get("thumburl") or info.get("url", ""),
            "width": info.get("width", 0), "height": info.get("height", 0),
            "licence": field("LicenseShortName"),
            "artist": field("Artist"), "credit": field("Credit"),
            "description_url": info.get("descriptionurl", ""),
        })
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/public_classifier")
    ap.add_argument("--limit-per-model", type=int, default=120)
    ap.add_argument("--min-width", type=int, default=640)
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--makes", default="", help="comma list, default all Karachi makes")
    args = ap.parse_args()

    out = Path(args.out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    makes = [m.strip() for m in args.makes.split(",") if m.strip()] or list(MAKE_MODELS)
    rows, qa, register = [], [], []
    seen_sha: set[str] = set()
    for make in makes:
        for model in MAKE_MODELS.get(make, []):
            if model == "Unknown":
                continue
            query = f"{make} {model} car Pakistan"
            try:
                results = search_images(query, args.limit_per_model)
            except Exception as exc:
                print(f"search failed {query}: {exc}")
                continue
            kept = 0
            for item in results:
                ok, note = licence_ok(item["licence"])
                if not ok or item["width"] < args.min_width or not item["url"]:
                    continue
                try:
                    req = urllib.request.Request(
                        item["url"], headers={"User-Agent": "CPK-dataset-builder/1.0"})
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        blob = resp.read()
                except Exception:
                    continue
                sha = hashlib.sha256(blob).hexdigest()
                if sha in seen_sha:
                    continue
                seen_sha.add(sha)
                ext = ".jpg" if ".jpg" in item["url"].lower() else ".png"
                name = f"{make}_{model}_{sha[:10]}{ext}".replace(" ", "_")
                (out / "images" / name).write_bytes(blob)
                kept += 1
                row = {"image": f"images/{name}", "make": make,
                       "model": f"{make} {model}", "type": "", "colour": "",
                       "group_id": f"commons_{item['page_id']}",
                       "split": "", "camera_id": "",
                       "source": "wikimedia-commons",
                       "licence": item["licence"],
                       "attribution": item["artist"] or item["credit"],
                       "source_url": item["description_url"],
                       "qa_status": "pending"}
                rows.append(row)
                qa.append({**row, "note": "verify make/model/type/colour; "
                           "search label is not ground truth"})
                register.append({"file": name, "licence": item["licence"],
                                 "attribution": row["attribution"],
                                 "source_url": item["description_url"],
                                 "licence_note": note})
            print(f"{make} {model}: kept {kept}")
            time.sleep(args.delay)

    fields = ["image", "make", "model", "type", "colour", "group_id", "split",
              "camera_id", "source", "licence", "attribution", "source_url",
              "qa_status"]
    with (out / "manifest_raw.csv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader(); writer.writerows(rows)
    (out / "qa_queue.jsonl").write_text("\n".join(json.dumps(q) for q in qa) + "\n")
    (out / "licence_register.json").write_text(json.dumps(register, indent=1))
    balance = Counter(r["model"] for r in rows)
    report = {"total": len(rows), "per_model": dict(balance.most_common()),
              "models_with_lt_50": [m for m, c in balance.items() if c < 50]}
    (out / "balance_report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))
    print("QA every image before training; then build_classifier_dataset.py")


if __name__ == "__main__":
    main()
