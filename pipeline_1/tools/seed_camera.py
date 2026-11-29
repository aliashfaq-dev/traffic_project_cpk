"""Insert or update a local test camera in the schema v2 cameras table."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import Database


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default="samples/stream_2.mp4")
    parser.add_argument("--camera-id", default="CAM-TEST")
    parser.add_argument("--loop", action="store_true")
    args = parser.parse_args()

    file_name = str((Path(args.file).resolve()))
    db = Database()
    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cameras
                    (camera_id,name,source_type,file_name,loop_file,plate_format,enabled,is_active)
                VALUES (%s,%s,'file',%s,%s,'GENERAL',TRUE,TRUE)
                ON CONFLICT (camera_id) DO UPDATE SET
                    file_name=EXCLUDED.file_name, loop_file=EXCLUDED.loop_file,
                    enabled=TRUE, is_active=TRUE, updated_at=now()
                """,
                (args.camera_id, "Stream 2 test camera", file_name, args.loop),
            )
    print(f"OK seeded {args.camera_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
