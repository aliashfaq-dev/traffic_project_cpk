"""Collect openly licensed vehicle photos from Wikimedia Commons for human review.

Search terms are NOT ground-truth labels. Every downloaded image must be reviewed
before it is copied into an ImageFolder training class.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from PIL import Image, UnidentifiedImageError

API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "CPK-PakistaniVehicleAI-DatasetCollector/1.0 (research; contact: repository maintainer)"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}


def slugify(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return value[:70] or "vehicle_images"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_queries(path: Path) -> list[str]:
    queries = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            queries.append(line)
    if not queries:
        raise ValueError(f"No search queries found in {path}")
    return queries


def commons_search(session: requests.Session, query: str, limit: int) -> list[dict[str, Any]]:
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": 6,
        "gsrlimit": min(limit, 50),
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": 1200,
        "format": "json",
        "formatversion": 2,
    }
    response = session.get(API, params=params, timeout=40)
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", [])
    return pages if isinstance(pages, list) else list(pages.values())


def get_metadata(page: dict[str, Any]) -> dict[str, Any] | None:
    info_list = page.get("imageinfo") or []
    if not info_list:
        return None
    info = info_list[0]
    ext = info.get("extmetadata") or {}

    def meta(key: str) -> str | None:
        value = ext.get(key, {}).get("value")
        if not value:
            return None
        # Keep metadata as plain text; do not render Commons HTML.
        return re.sub(r"<[^>]+>", " ", str(value)).replace("&nbsp;", " ").strip()[:2000]

    return {
        "commons_title": page.get("title"),
        "description_page": info.get("descriptionurl"),
        "file_page_url": info.get("descriptionshorturl"),
        "download_url": info.get("url"),
        "mime": info.get("mime"),
        "width": info.get("width"),
        "height": info.get("height"),
        "license": meta("LicenseShortName"),
        "license_url": meta("LicenseUrl"),
        "usage_terms": meta("UsageTerms"),
        "artist": meta("Artist"),
        "credit": meta("Credit"),
        "attribution": meta("Attribution"),
        "description": meta("ImageDescription"),
        "date_original": meta("DateTimeOriginal"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Download Wikimedia Commons vehicle photos into a human-review inbox.")
    parser.add_argument("--queries-file", required=True, help="UTF-8 text file; one Commons search query per line.")
    parser.add_argument("--output", default="pakistani_vehicle_ai/datasets/collection_inbox")
    parser.add_argument("--limit-per-query", type=int, default=30)
    parser.add_argument("--min-width", type=int, default=320)
    parser.add_argument("--min-height", type=int, default=240)
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between downloads; be polite to Commons.")
    parser.add_argument("--max-total", type=int, default=500)
    args = parser.parse_args()

    if args.limit_per_query < 1 or args.max_total < 1:
        parser.error("limits must be positive")
    if args.delay < 0:
        parser.error("--delay cannot be negative")

    queries_path = Path(args.queries_file)
    if not queries_path.is_file():
        parser.error(f"Queries file not found: {queries_path}")

    output_root = Path(args.output)
    output_root.mkdir(parents=True, exist_ok=True)
    metadata_path = output_root / "metadata.jsonl"
    seen_hashes: set[str] = set()
    if metadata_path.exists():
        for line in metadata_path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
                if record.get("sha256"):
                    seen_hashes.add(record["sha256"])
            except json.JSONDecodeError:
                continue

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    downloaded = 0
    errors = 0

    for query in read_queries(queries_path):
        if downloaded >= args.max_total:
            break
        folder = output_root / slugify(query)
        folder.mkdir(parents=True, exist_ok=True)
        print(f"\n[SEARCH] {query}")
        try:
            pages = commons_search(session, query, args.limit_per_query)
        except requests.RequestException as exc:
            print(f"[WARN] Search failed: {exc}")
            errors += 1
            continue

        for page in pages:
            if downloaded >= args.max_total:
                break
            record = get_metadata(page)
            if not record:
                continue
            if (record.get("mime") not in {"image/jpeg", "image/png", "image/webp", "image/tiff"}
                    or not record.get("download_url")
                    or (record.get("width") or 0) < args.min_width
                    or (record.get("height") or 0) < args.min_height):
                continue

            source_name = Path(urlparse(record["download_url"]).path).name
            suffix = Path(source_name).suffix.lower()
            if suffix not in IMAGE_EXTENSIONS:
                suffix = {"image/jpeg": ".jpg", "image/png": ".png",
                          "image/webp": ".webp", "image/tiff": ".tiff"}.get(record["mime"], ".img")
            safe_name = slugify(Path(source_name).stem)[:55] or "commons_image"
            destination = folder / f"{safe_name}{suffix}"
            if destination.exists():
                destination = folder / f"{safe_name}_{page.get('pageid')}{suffix}"

            try:
                response = session.get(record["download_url"], timeout=60)
                response.raise_for_status()
                destination.write_bytes(response.content)
                try:
                    with Image.open(destination) as image:
                        image.verify()
                    with Image.open(destination) as image:
                        width, height = image.size
                        if width < args.min_width or height < args.min_height:
                            destination.unlink(missing_ok=True)
                            continue
                        image_format = image.format
                except (UnidentifiedImageError, OSError):
                    destination.unlink(missing_ok=True)
                    continue

                digest = sha256_file(destination)
                if digest in seen_hashes:
                    destination.unlink(missing_ok=True)
                    continue
                seen_hashes.add(digest)

                record.update({
                    "search_query": query,
                    "local_path": str(destination.as_posix()),
                    "sha256": digest,
                    "verified_width": width,
                    "verified_height": height,
                    "verified_format": image_format,
                    "review_status": "needs_human_review",
                    "label_warning": "Search query is not a verified class label. Review before training.",
                })
                with metadata_path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                downloaded += 1
                print(f"[OK] {downloaded}: {destination}")
                time.sleep(args.delay)
            except requests.RequestException as exc:
                destination.unlink(missing_ok=True)
                print(f"[WARN] Download failed: {exc}")
                errors += 1

    print(f"\nFinished. New images: {downloaded}; errors: {errors}")
    print(f"Review inbox: {output_root.resolve()}")
    print(f"Attribution/licence metadata: {metadata_path.resolve()}")
    print("Do not train directly from this inbox. Human-review labels and check each file's licence first.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(2)
