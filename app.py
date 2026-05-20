#!/usr/bin/env python3
"""Pingly — personal SMS scheduling. CLI entrypoint."""
import argparse
import logging
import sys
from datetime import datetime

from pingly import db
from pingly.config import load_config
from pingly.csv_import import import_csv
from pingly.validators import (
    parse_send_at,
    validate_contact_payload,
    validate_message_payload,
)


def _setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def cmd_init_db(args, cfg):
    db.init_db(cfg.db_path)
    print(f"Initialized database at {cfg.db_path}")


def cmd_add(args, cfg):
    send_at_arg = args.send_at or ""
    cleaned, errors = validate_message_payload(
        args.name, args.to, args.message, send_at_arg,
        send_now=args.send_now, recurrence=args.recurrence,
    )
    if errors:
        for field, msg in errors.items():
            print(f"  {field}: {msg}", file=sys.stderr)
        sys.exit(2)
    mid = db.insert_message(
        cfg.db_path,
        cleaned["name"],
        cleaned["phone"],
        cleaned["message"],
        cleaned["send_at"],
        recurrence=cleaned["recurrence"],
    )
    suffix = f" [{cleaned['recurrence']}]" if cleaned["recurrence"] != "none" else ""
    print(f"Queued message #{mid} to {cleaned['name']} ({cleaned['phone']}) at {cleaned['send_at']}{suffix}")


def cmd_import_csv(args, cfg):
    summary = import_csv(cfg.db_path, args.path)
    print(f"Imported: {summary.imported}   Failed: {summary.failed}")
    for r in summary.results:
        if r.ok:
            print(f"  row {r.row_number}: OK (#{r.message_id})")
        else:
            print(f"  row {r.row_number}: FAILED -> {r.errors}")
    if summary.failed:
        sys.exit(1)


def cmd_list(args, cfg):
    rows = db.list_messages(cfg.db_path, status=args.status)
    if not rows:
        print("(no messages)")
        return
    print(f"{'id':>4} {'status':<10} {'send_at':<19} {'name':<20} {'phone':<16} message")
    print("-" * 100)
    for r in rows:
        preview = (r["message"][:40] + "…") if len(r["message"]) > 40 else r["message"]
        print(f"{r['id']:>4} {r['status']:<10} {str(r['send_at']):<19} {r['name'][:20]:<20} {r['phone'][:16]:<16} {preview}")


def cmd_cancel(args, cfg):
    ok = db.cancel_message(cfg.db_path, args.id)
    if ok:
        print(f"Cancelled message #{args.id}")
    else:
        print(f"Message #{args.id} could not be cancelled (not pending or does not exist).", file=sys.stderr)
        sys.exit(1)


def cmd_worker(args, cfg):
    from pingly.worker import run_worker
    run_worker(cfg, force_dry_run=args.dry_run)


def cmd_contact_add(args, cfg):
    cleaned, errors = validate_contact_payload(args.name, args.phone, args.notes or "")
    if errors:
        for field, msg in errors.items():
            print(f"  {field}: {msg}", file=sys.stderr)
        sys.exit(2)
    cid = db.insert_contact(cfg.db_path, cleaned["name"], cleaned["phone"], cleaned["notes"])
    print(f"Added contact #{cid}: {cleaned['name']} ({cleaned['phone']})")


def cmd_contact_list(args, cfg):
    rows = db.list_contacts(cfg.db_path)
    if not rows:
        print("(no contacts)")
        return
    print(f"{'id':>4} {'name':<24} {'phone':<18} notes")
    print("-" * 80)
    for r in rows:
        notes = (r["notes"] or "")
        if len(notes) > 30:
            notes = notes[:30] + "…"
        print(f"{r['id']:>4} {r['name'][:24]:<24} {r['phone'][:18]:<18} {notes}")


def cmd_contact_delete(args, cfg):
    if db.delete_contact(cfg.db_path, args.id):
        print(f"Deleted contact #{args.id}")
    else:
        print(f"Contact #{args.id} not found.", file=sys.stderr)
        sys.exit(1)


def cmd_variety(args, cfg):
    from pingly.variety import (
        get_daily_message, preview_rotation, reset_rotation, rotation_status,
        SENTINEL,
    )
    if args.reset_rotation:
        reset_rotation(cfg.db_path)
        print("Rotation state reset.")
        return
    if args.status:
        s = rotation_status(cfg.db_path)
        print(f"State file : {s['state_file']} ({'exists' if s['exists'] else 'not created yet'})")
        print(f"Phase      : {s['phase']}")
        print(f"Used       : {s['used']} / {s['total_in_phase']}")
        print(f"Remaining  : {s['remaining']}")
        return
    if args.test_message:
        from pingly.twilio_client import send_sms
        result = send_sms(cfg, args.to, args.test_message, force_dry_run=args.dry_run)
        if result.dry_run:
            print(f"[DRY-RUN] Would send to {args.to}: {args.test_message}")
        elif result.success:
            print(f"Sent to {args.to} (sid={result.sid}): {args.test_message}")
        else:
            print(f"Failed: {result.error}", file=sys.stderr)
            sys.exit(1)
        return
    n = args.preview or 8
    msgs = preview_rotation(cfg.db_path, n)
    print(f"Preview of next {n} message(s) (read-only, state unchanged):")
    for i, m in enumerate(msgs, 1):
        print(f"  {i:>2}. {m}")


def cmd_web(args, cfg):
    from pingly.web import create_app
    app = create_app(cfg)
    print(f"Starting Pingly web on http://{cfg.flask_host}:{cfg.flask_port}")
    print(f"Live sends: {'ENABLED' if cfg.enable_live_sends else 'DRY-RUN'}")
    app.run(host=cfg.flask_host, port=cfg.flask_port, debug=args.debug)


def cmd_hash_password(args, cfg):
    import getpass
    from werkzeug.security import generate_password_hash
    password = getpass.getpass("Enter password to hash: ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        print("Passwords do not match.", file=sys.stderr)
        sys.exit(1)
    print(generate_password_hash(password, method="pbkdf2:sha256"))


def build_parser():
    p = argparse.ArgumentParser(prog="pingly", description="Personal SMS scheduling via Twilio.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("init-db", help="Create the SQLite schema.")
    sp.set_defaults(func=cmd_init_db)

    sp = sub.add_parser("add", help="Queue a single message.")
    sp.add_argument("--to", required=True, help="Recipient phone in E.164, e.g. +14155551212")
    sp.add_argument("--name", required=True)
    sp.add_argument("--message", required=True)
    sp.add_argument("--send-at", dest="send_at", help="YYYY-MM-DD HH:MM (omit if using --send-now)")
    sp.add_argument("--send-now", dest="send_now", action="store_true", help="Queue immediately; worker dispatches on next tick.")
    sp.add_argument("--recurrence", dest="recurrence", choices=["none", "daily", "weekly", "monthly"], default="none",
                    help="Repeat the message after each successful send.")
    sp.set_defaults(func=cmd_add)

    sp = sub.add_parser("import-csv", help="Bulk import messages from CSV.")
    sp.add_argument("path")
    sp.set_defaults(func=cmd_import_csv)

    sp = sub.add_parser("list", help="List messages.")
    sp.add_argument("--status", choices=sorted(db.VALID_STATUSES), default=None)
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("cancel", help="Cancel a pending message by id.")
    sp.add_argument("--id", type=int, required=True)
    sp.set_defaults(func=cmd_cancel)

    sp = sub.add_parser("worker", help="Run the scheduler/worker loop.")
    sp.add_argument("--dry-run", action="store_true", help="Force dry-run even if ENABLE_LIVE_SENDS=true.")
    sp.set_defaults(func=cmd_worker)

    sp = sub.add_parser("web", help="Run the Flask web UI.")
    sp.add_argument("--debug", action="store_true")
    sp.set_defaults(func=cmd_web)

    sp = sub.add_parser("hash-password", help="Generate a password hash for PINGLY_PASSWORD_HASH.")
    sp.set_defaults(func=cmd_hash_password)

    sp = sub.add_parser("variety", help="Manage the daily message variety engine.")
    sp.add_argument("--preview", type=int, metavar="N", help="Preview next N messages without changing state (default 8).")
    sp.add_argument("--status", action="store_true", help="Show current rotation state.")
    sp.add_argument("--reset-rotation", dest="reset_rotation", action="store_true", help="Delete rotation-state.json and start fresh.")
    sp.add_argument("--test-message", dest="test_message", metavar="TEXT", help="Send a specific test message right now.")
    sp.add_argument("--to", metavar="PHONE", help="Recipient phone for --test-message (E.164).")
    sp.add_argument("--dry-run", action="store_true", help="Force dry-run for --test-message.")
    sp.set_defaults(func=cmd_variety)

    # Address book
    sp = sub.add_parser("contact-add", help="Add a contact to the address book.")
    sp.add_argument("--name", required=True)
    sp.add_argument("--phone", required=True)
    sp.add_argument("--notes")
    sp.set_defaults(func=cmd_contact_add)

    sp = sub.add_parser("contact-list", help="List contacts.")
    sp.set_defaults(func=cmd_contact_list)

    sp = sub.add_parser("contact-delete", help="Delete a contact by id.")
    sp.add_argument("--id", type=int, required=True)
    sp.set_defaults(func=cmd_contact_delete)

    return p


def main(argv=None):
    _setup_logging()
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_config()
    args.func(args, cfg)


if __name__ == "__main__":
    main()
