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
  python scripts/build_public_dataset.py --dry-run --makes Suzuki,Toyota \
      --limit-per-model 200   # counts only, downloads/writes nothing
Then QA qa_queue.jsonl, fill/confirm labels, and run
scripts/build_classifier_dataset.py to make train/val/test splits.

Note: most usable Commons vehicle photos are CC BY-SA. They are kept (with
attribution recorded), but share-alike obligations need review before any
commercial deployment.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cpk_rfdetr.taxonomy import MAKE_MODELS  # noqa: E402

API = "https://commons.wikimedia.org/w/api.php"
PERMISSIVE = ("cc0", "public domain", "cc by ", "cc by-", "cc-by")
BLOCKED = ("nc", "nd", "noncommercial", "non-commercial", "no derivatives")
PAGE_SIZE = 50  # Commons imageinfo returns at most 50 pages per request.

# Relaxed queries: "{make} {model}" (the old "… car Pakistan" query returned
# 0-3 hits/model). Models whose plain name is scarce, ambiguous, or mostly
# matches non-vehicles (Bolan/Ravi are place/river names; Cultus results are
# mostly Swifts) get alias queries instead/additionally. Aliases are
# retrieval hints only — QA still confirms every label, and alias-sourced
# images (e.g. Maruti 800 for Mehran) need generation/shape checking.
ALIASES: dict[tuple[str, str], list[str]] = {
    ("Suzuki", "Mehran"): ["Suzuki Mehran", "Maruti 800", "Suzuki FX"],
    ("Suzuki", "Cultus"): ["Suzuki Cultus Pakistan", "Suzuki Cultus"],
    ("Suzuki", "Bolan"): ["Suzuki Carry van", "Suzuki Bolan van",
                          "Suzuki Super Carry"],
    ("Suzuki", "Ravi"): ["Suzuki Ravi pickup", "Suzuki Carry pickup",
                         "Suzuki Super Carry pickup"],
    ("Suzuki", "Every"): ["Suzuki Every van", "Suzuki Every"],
    ("Suzuki", "APV"): ["Suzuki APV van", "Suzuki APV", "Suzuki Mega Carry"],
    ("Toyota", "Passo"): ["Toyota Passo", "Daihatsu Boon"],
    ("Toyota", "Aqua"): ["Toyota Aqua", "Toyota Prius c"],
    ("Toyota", "Prado"): ["Toyota Land Cruiser Prado"],
    ("Honda", "City"): ["Honda City sedan", "Honda City"],
    ("Hyundai", "Santro"): ["Hyundai Santro", "Hyundai Atos"],
    ("Changan", "Karvaan"): ["Changan Karvaan", "Changan Honor"],
}
GENERIC_WORDS = {"car", "van", "pickup", "sedan", "pakistan"}


def licence_ok(licence: str) -> tuple[bool, str]:
    text = (licence or "").lower()
    if any(b in text for b in BLOCKED):
        return False, "blocked: non-commercial/no-derivatives"
    if "cc by-sa" in text or "cc-by-sa" in text:
        return True, "share-alike: attribution + SA obligations, review before commercial use"
    if any(p in text for p in PERMISSIVE):
        return True, "permissive with attribution"
    return False, f"unknown licence {licence!r}: skipped"


def queries_for(make: str, model: str) -> list[str]:
    return ALIASES.get((make, model), [f"{make} {model}"])


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _phrase_in_title(phrase: list[str], title_tokens: list[str]) -> bool:
    if not phrase:
        return False
    if "".join(phrase) in title_tokens:  # e.g. "WagonR", "H100"
        return True
    n = len(phrase)
    return any(title_tokens[i:i + n] == phrase
               for i in range(len(title_tokens) - n + 1))


# Model names that are also places/ordinary words: the filename must name
# the make too (or an alias), so "Bolan Pass" / "Ravi river" / "city
# skyline" do not pass on the model word alone.
AMBIGUOUS_MODELS = {("Suzuki", "Bolan"), ("Suzuki", "Ravi"),
                    ("Suzuki", "Every"), ("Honda", "City"),
                    ("Toyota", "Prado")}


def title_matches(title: str, make: str, model: str, query: str = "") -> bool:
    """Relevance pre-filter: filename must name the model or the alias used.

    Cuts place/river/museum and wrong-model hits (Bolan, Ravi, Cultus/Swift)
    before QA. It also drops valid photos with generic filenames, so it can
    be disabled with --no-title-filter.
    """
    title_tokens = _tokens(title)
    distinctive = [t for t in _tokens(query)
                   if t not in _tokens(make) and t not in GENERIC_WORDS]
    alias = [t for t in distinctive if t not in _tokens(model)]
    if alias and _phrase_in_title(alias, title_tokens):
        return True
    # "Suzuki Super Carry" should also accept a plain "Suzuki Carry" title.
    if len(alias) > 1 and alias[-1].isalpha() and len(alias[-1]) >= 4 \
            and _phrase_in_title(alias[-1:], title_tokens):
        return True
    if not _phrase_in_title(_tokens(model), title_tokens):
        return False
    if (make, model) in AMBIGUOUS_MODELS:
        return _phrase_in_title(_tokens(make), title_tokens)
    return True


def clean_text(value: str) -> str:
    """Attribution fields often contain raw HTML; store plain text."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value or ""))).strip()


class SearchError(RuntimeError):
    pass


def api_get(params: dict, retries: int = 3, sleep=time.sleep) -> dict:
    """GET the Commons API, retrying busy/rate-limit/transient failures.

    A busy search (cirrussearch-too-busy-error) must never look like
    "0 results": retry with backoff, warn on stderr, then raise.
    """
    url = API + "?" + urllib.parse.urlencode(params)
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "CPK-dataset-builder/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            error = data.get("error") or {}
            if not error:
                return data
            code = str(error.get("code", "api-error"))
            info = str(error.get("info", ""))
            last_error = SearchError(f"Commons API error {code}: {info}")
            if not any(k in code for k in ("busy", "ratelimit", "maxlag")):
                raise last_error
        except urllib.error.HTTPError as exc:
            last_error = SearchError(f"HTTP {exc.code} from Commons API")
            if exc.code not in (429, 500, 502, 503, 504):
                raise last_error from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = SearchError(f"Commons API request failed: {exc}")
        if attempt < retries:
            wait = 2 ** attempt
            print(f"WARNING: {last_error}; retry {attempt + 1}/{retries} "
                  f"in {wait}s", file=sys.stderr)
            sleep(wait)
    raise SearchError(f"{last_error} (after {retries} retries)")


def search_images(query: str, limit: int, page_size: int = PAGE_SIZE) -> list[dict]:
    """Search Commons, paginating past the 50-pages-per-request cap."""
    if limit <= 0:
        return []
    out: list[dict] = []
    seen_page_ids: set = set()
    offset = 0
    while len(out) < limit:
        params = {
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": f"filetype:bitmap {query}", "gsrnamespace": 6,
            "gsrlimit": min(page_size, limit - len(out)),
            "prop": "imageinfo",
            "iiprop": "url|size|extmetadata|sha1", "iiurlwidth": 1024,
        }
        if offset:
            params["gsroffset"] = offset
        data = api_get(params)
        pages = sorted(((data.get("query") or {}).get("pages") or {}).values(),
                       key=lambda p: p.get("index", 0))
        if not pages:
            break
        for page in pages:
            if page.get("pageid") in seen_page_ids:
                continue
            seen_page_ids.add(page.get("pageid"))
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
                "query": query,
            })
        next_offset = (data.get("continue") or {}).get("gsroffset")
        if next_offset is None or int(next_offset) <= offset:
            break
        offset = int(next_offset)
    return out[:limit]


def eligible(item: dict, make: str, model: str, min_width: int,
             require_title: bool = True) -> tuple[bool, str]:
    ok, note = licence_ok(item["licence"])
    if not ok or item["width"] < min_width or not item["url"]:
        return False, note
    if require_title and not title_matches(
            item["title"], make, model, item.get("query", "")):
        return False, "title does not name model/alias"
    return True, note


def collect_candidates(make: str, model: str, limit: int, min_width: int,
                       require_title: bool = True,
                       delay: float = 0.0) -> tuple[list[dict], list[str]]:
    """Merge alias-query results (deduped by page), stopping once enough
    eligible candidates are found. Returns (candidates, failure warnings);
    a failed query is warned about, never silently counted as zero."""
    candidates: list[dict] = []
    seen: set = set()
    failures: list[str] = []
    queries = queries_for(make, model)
    for i, query in enumerate(queries):
        try:
            results = search_images(query, limit)
        except Exception as exc:
            warning = f"{make} {model}: search failed for {query!r}: {exc}"
            print(f"WARNING: {warning}", file=sys.stderr)
            failures.append(warning)
            continue
        for item in results:
            key = item["page_id"] if item["page_id"] is not None else item["title"]
            if key not in seen:
                seen.add(key)
                candidates.append(item)
        n_eligible = sum(eligible(c, make, model, min_width, require_title)[0]
                         for c in candidates)
        if n_eligible >= limit:
            break
        if delay and i < len(queries) - 1:
            time.sleep(delay)
    return candidates, failures


def selected_models(makes_arg: str, models_arg: str) -> list[tuple[str, str]]:
    makes = [m.strip() for m in makes_arg.split(",") if m.strip()] or list(MAKE_MODELS)
    wanted = [m.strip().lower() for m in models_arg.split(",") if m.strip()]
    selected = []
    for make in makes:
        if make not in MAKE_MODELS:
            print(f"WARNING: unknown make {make!r} skipped "
                  f"(known: {', '.join(MAKE_MODELS)})", file=sys.stderr)
            continue
        for model in MAKE_MODELS[make]:
            if model == "Unknown":
                continue
            if wanted and model.lower() not in wanted \
                    and f"{make} {model}".lower() not in wanted:
                continue
            selected.append((make, model))
    if wanted and not selected:
        print(f"WARNING: --models {models_arg!r} matched no taxonomy model",
              file=sys.stderr)
    return selected


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/public_classifier")
    ap.add_argument("--limit-per-model", type=int, default=120)
    ap.add_argument("--min-width", type=int, default=640)
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--makes", default="", help="comma list, default all Karachi makes")
    ap.add_argument("--models", default="",
                    help="comma list of models (e.g. Alto,Corolla), default all")
    ap.add_argument("--dry-run", action="store_true",
                    help="report candidate/usable counts only; download and "
                         "write nothing")
    ap.add_argument("--no-title-filter", action="store_true",
                    help="keep licence-clean hits even if the filename does "
                         "not name the model/alias (more QA work)")
    args = ap.parse_args()
    require_title = not args.no_title_filter
    models = selected_models(args.makes, args.models)

    if args.dry_run:
        per_model, failures = {}, []
        for make, model in models:
            candidates, failed = collect_candidates(
                make, model, args.limit_per_model, args.min_width,
                require_title, delay=args.delay)
            failures += failed
            usable = [c for c in candidates
                      if eligible(c, make, model, args.min_width,
                                  require_title)[0]]
            titled = [c for c in candidates
                      if eligible(c, make, model, args.min_width, True)[0]]
            stats = {
                "queries": queries_for(make, model),
                "candidates": len(candidates),
                "licence_width_title_usable": len(usable),
                "titled_usable": len(titled),
                "would_keep": min(args.limit_per_model, len(usable)),
                "licences": dict(Counter(c["licence"] for c in usable)),
                "search_failed": bool(failed),
            }
            per_model[f"{make} {model}"] = stats
            print(f"{make} {model}: candidates {stats['candidates']}, "
                  f"usable {stats['licence_width_title_usable']}, "
                  f"would keep {stats['would_keep']}"
                  + ("  [SEARCH FAILED - count unreliable]" if failed else ""))
            time.sleep(args.delay)
        print(json.dumps({"dry_run": True, "per_model": per_model,
                          "search_failures": failures}, indent=1))
        print("Dry run: nothing downloaded or written. Counts are pre-QA "
              "and pre-SHA-dedupe; labels are search hints, not ground truth.")
        return

    out = Path(args.out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    rows, qa, register = [], [], []
    seen_sha: set[str] = set()
    failures: list[str] = []
    for make, model in models:
        candidates, failed = collect_candidates(
            make, model, args.limit_per_model, args.min_width,
            require_title, delay=args.delay)
        failures += failed
        kept = 0
        for item in candidates:
            if kept >= args.limit_per_model:
                break
            ok, note = eligible(item, make, model, args.min_width, require_title)
            if not ok:
                continue
            try:
                req = urllib.request.Request(
                    item["url"], headers={"User-Agent": "CPK-dataset-builder/1.0"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    blob = resp.read()
            except Exception as exc:
                print(f"WARNING: download failed {item['title']}: {exc}",
                      file=sys.stderr)
                continue
            sha = hashlib.sha256(blob).hexdigest()
            if sha in seen_sha:
                continue
            seen_sha.add(sha)
            suffix = Path(urllib.parse.urlparse(item["url"]).path).suffix.lower()
            ext = suffix if suffix in (".jpg", ".jpeg", ".png", ".webp") else ".jpg"
            name = f"{make}_{model}_{sha[:10]}{ext}".replace(" ", "_")
            (out / "images" / name).write_bytes(blob)
            kept += 1
            row = {"image": f"images/{name}", "make": make,
                   "model": f"{make} {model}", "type": "", "colour": "",
                   "group_id": f"commons_{item['page_id']}",
                   "split": "", "camera_id": "",
                   "source": "wikimedia-commons",
                   "licence": item["licence"],
                   "attribution": clean_text(item["artist"] or item["credit"]),
                   "source_url": item["description_url"],
                   "qa_status": "pending"}
            rows.append(row)
            qa.append({**row, "note": "verify make/model/type/colour; "
                       "search label is not ground truth"})
            register.append({"file": name, "licence": item["licence"],
                             "attribution": row["attribution"],
                             "source_url": item["description_url"],
                             "licence_note": note})
        print(f"{make} {model}: kept {kept}"
              + ("  [SEARCH FAILED - see warnings]" if failed else ""))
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
    per_model = {f"{make} {model}": balance.get(f"{make} {model}", 0)
                 for make, model in models}
    report = {"total": len(rows), "per_model": per_model,
              "models_with_lt_50": [m for m, c in per_model.items() if c < 50],
              "search_failures": failures}
    (out / "balance_report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))
    print("QA every image before training; then build_classifier_dataset.py")


if __name__ == "__main__":
    main()
