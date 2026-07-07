import pathlib
from datetime import datetime

from . import db

HEALTH_SENTINEL = "__health__"
_HEARTBEAT_FILE = pathlib.Path("/tmp/pingly.heartbeat")


def get_health_message(db_path: str) -> str:
    counts = db.counts_by_status(db_path)
    now = datetime.now()

    if _HEARTBEAT_FILE.exists():
        age_secs = (now.timestamp() - _HEARTBEAT_FILE.stat().st_mtime)
        if age_secs < 120:
            worker_status = "OK"
        else:
            worker_status = f"stale ({int(age_secs // 60)}m)"
    else:
        worker_status = "unknown"

    return (
        f"Pingly health check {now.strftime('%-I:%M %p')} | "
        f"Worker: {worker_status} | "
        f"Pending: {counts['pending']} | "
        f"Sent: {counts['sent']} | "
        f"Failed: {counts['failed']}"
    )
