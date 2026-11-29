"""Database and schema verification utility."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import Database, mask_database_url


def main() -> int:
    db = Database()
    if not db.database_url:
        print("FAIL DATABASE_URL is not set")
        return 1
    try:
        db.apply_schema()
        db.ensure_partitions()
        with db.connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.events'), to_regclass('public.cameras')")
                events, cameras = cur.fetchone()
        print(f"OK DB={mask_database_url(db.database_url)} events={events or '-'} cameras={cameras or '-'}")
        return 0
    except Exception as exc:
        print(f"FAIL DB={mask_database_url(db.database_url)} error={exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
