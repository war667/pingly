import logging
import pathlib
import signal
import time
from datetime import datetime

from . import db
from .config import Config
from .twilio_client import send_sms
from .validators import next_occurrence
from .health import HEALTH_SENTINEL, get_health_message
from .variety import SENTINEL, get_daily_message

log = logging.getLogger("pingly.worker")

POLL_INTERVAL_SECONDS = 30
HEARTBEAT_FILE = pathlib.Path("/tmp/pingly.heartbeat")


def _maybe_schedule_next(cfg: Config, row) -> None:
    """If the just-sent message is recurring, queue its next occurrence."""
    recurrence = row["recurrence"] if "recurrence" in row.keys() else "none"
    if recurrence in (None, "", "none"):
        return
    nxt = next_occurrence(row["send_at"], recurrence)
    if not nxt:
        return
    # Roll forward past 'now' so we don't immediately re-fire if the worker was
    # paused for longer than one interval (e.g. a daily message that was missed
    # for 3 days only schedules the next future occurrence, not three past ones).
    now = datetime.now()
    while nxt <= now:
        bumped = next_occurrence(nxt, recurrence)
        if not bumped or bumped == nxt:
            break
        nxt = bumped
    series_id = row["series_id"] if "series_id" in row.keys() else row["id"]
    new_id = db.insert_message(
        cfg.db_path,
        row["name"], row["phone"], row["message"], nxt,
        recurrence=recurrence, series_id=series_id,
    )
    log.info("Recurrence: queued next occurrence id=%s at %s (from id=%s, %s)",
             new_id, nxt, row["id"], recurrence)


def _tick(cfg: Config, force_dry_run: bool) -> int:
    """Run one polling cycle. Returns number of messages processed."""
    now = datetime.now()
    claimed = db.claim_due_messages(cfg.db_path, now)
    if not claimed:
        return 0

    for row in claimed:
        mid = row["id"]
        log.info("Processing message id=%s to=%s", mid, row["phone"])
        try:
            body = row["message"]
            if body == SENTINEL:
                body = get_daily_message(cfg.db_path)
                log.info("Variety engine picked message for id=%s", mid)
            elif body == HEALTH_SENTINEL:
                body = get_health_message(cfg.db_path)
                log.info("Health report generated for id=%s", mid)
            result = send_sms(cfg, row["phone"], body, force_dry_run=force_dry_run)
        except Exception as e:
            log.exception("Worker crashed while sending message id=%s", mid)
            db.mark_failed(cfg.db_path, mid, f"Worker exception: {e}")
            continue

        if result.success:
            if result.dry_run:
                # Dry-run: keep the SID empty but still mark sent so we don't resend.
                db.mark_sent(cfg.db_path, mid, twilio_sid=None)
                log.info("[DRY-RUN] marked id=%s as sent (no real SMS dispatched)", mid)
            else:
                db.mark_sent(cfg.db_path, mid, twilio_sid=result.sid)
                log.info("Sent id=%s sid=%s", mid, result.sid)
        else:
            db.mark_failed(cfg.db_path, mid, result.error or "Unknown error")
            log.error("Failed id=%s: %s", mid, result.error)
        # Always schedule the next occurrence for recurring messages so a
        # transient send failure doesn't kill the entire series.
        _maybe_schedule_next(cfg, row)

    return len(claimed)


def run_worker(cfg: Config, force_dry_run: bool = False, poll_interval: int = POLL_INTERVAL_SECONDS) -> None:
    """Run the worker loop until interrupted."""
    # Idempotent migration on startup so the worker isn't tripped by an older schema.
    db.init_db(cfg.db_path)
    live = cfg.enable_live_sends and not force_dry_run
    banner = "LIVE SENDING ENABLED" if live else "DRY-RUN (no real SMS will be sent)"
    log.warning("=" * 60)
    log.warning("Pingly worker starting — %s", banner)
    log.warning("Polling every %s seconds. DB=%s", poll_interval, cfg.db_path)
    log.warning("=" * 60)

    stopping = {"flag": False}

    def _stop(signum, frame):
        log.warning("Received signal %s, shutting down after current tick.", signum)
        stopping["flag"] = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    while not stopping["flag"]:
        HEARTBEAT_FILE.touch()
        try:
            n = _tick(cfg, force_dry_run=force_dry_run)
            if n:
                log.info("Tick processed %s message(s).", n)
        except Exception:
            log.exception("Unexpected error in worker tick; continuing.")
        # Sleep in small chunks so signals are responsive.
        for _ in range(poll_interval):
            if stopping["flag"]:
                break
            time.sleep(1)

    log.warning("Worker stopped.")
