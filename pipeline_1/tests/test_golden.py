import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "golden" / "stream_2.json"


def test_stream_2_golden():
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "run.py"),
            "--source",
            str(ROOT / "samples" / "stream_2.mp4"),
            "--plate-format",
            "GENERAL",
            "--no-preview",
            "--no-save-video",
            "--keep-output",
        ],
        cwd=ROOT,
        check=True,
        timeout=600,
    )

    actual = json.loads((ROOT / "output" / "events.json").read_text(encoding="utf-8"))
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))["events"]
    observed = [
        {
            "plate": event.get("number_plate"),
            "vehicle_type": event.get("vehicle_type"),
        }
        for event in actual
    ]
    expected = [
        {
            "plate": event["plate"],
            "vehicle_type": event["vehicle_type"],
        }
        for event in golden
    ]
    assert observed == expected
