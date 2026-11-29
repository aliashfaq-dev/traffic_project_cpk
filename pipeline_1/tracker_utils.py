"""Small shared helpers copied from tracker.py without changing tracker logic."""

import secrets

CROCKFORD_BASE32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def generate_event_id(now) -> str:
    date_part = now.strftime("%Y%m%d")
    random_part = "".join(secrets.choice(CROCKFORD_BASE32) for _ in range(8))
    return f"{date_part}_{random_part}"
