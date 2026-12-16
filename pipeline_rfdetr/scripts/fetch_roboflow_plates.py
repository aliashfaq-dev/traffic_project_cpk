#!/usr/bin/env python3
"""Download a CC BY Roboflow Universe plate dataset (COCO export) for the
plate-detector bootstrap.  API key via ROBOFLOW_API_KEY env only.

AUDIT NOTE: CC BY on Roboflow means the uploader claims those terms; verify
the project page licence and spot-check images/labels before production use,
keep attribution, and record the audit in licence_register.json (written
next to the download).  Pakistani plate sets exist on Universe but size/
quality/rights vary — treat as bootstrap, replace with own crops over time.

  ROBOFLOW_API_KEY=... python scripts/fetch_roboflow_plates.py \
      --workspace <ws> --project <project> --version 1 --out data/plates/roboflow
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.request
import zipfile
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--project", required=True)
    ap.add_argument("--version", type=int, default=1)
    ap.add_argument("--out", default="data/plates/roboflow")
    args = ap.parse_args()

    key = os.environ.get("ROBOFLOW_API_KEY", "")
    if not key:
        raise SystemExit("set ROBOFLOW_API_KEY in env (never commit it)")
    api = (f"https://api.roboflow.com/{args.workspace}/{args.project}/"
           f"{args.version}/coco?api_key={key}")
    with urllib.request.urlopen(api, timeout=60) as resp:
        payload = json.loads(resp.read().decode())
    link = (payload.get("export") or {}).get("link")
    if not link:
        raise SystemExit(f"no export link in Roboflow response: {list(payload)}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    archive = out / "export.zip"
    urllib.request.urlretrieve(link, archive)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(out)
    register = {"source": "roboflow-universe",
                "workspace": args.workspace, "project": args.project,
                "version": args.version,
                "licence_claimed": "CC BY 4.0 (verify on project page)",
                "audit_status": "pending: spot-check images/labels + rights",
                "attribution_required": True}
    (out / "licence_register.json").write_text(json.dumps(register, indent=1))
    print(f"downloaded to {out}; complete the audit before production training")


if __name__ == "__main__":
    main()
