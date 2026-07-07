import io
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

from . import db
from .auth import login_required
from .config import Config, load_config
from .csv_import import import_csv
from .validators import validate_contact_payload, validate_message_payload

log = logging.getLogger("pingly.web")

ROOT = Path(__file__).resolve().parent.parent


def _build_time_str(hour: str, minute: str, ampm: str) -> str:
    """Combine hour/minute/AM-PM dropdown values into a 24-hour HH:MM string."""
    try:
        h = int(hour); m = int(minute)
    except (TypeError, ValueError):
        return ""
    ampm = (ampm or "AM").upper()
    if ampm == "PM" and h != 12:
        h += 12
    elif ampm == "AM" and h == 12:
        h = 0
    return f"{h:02d}:{m:02d}"


def create_app(cfg: Config = None) -> Flask:
    cfg = cfg or load_config()
    app = Flask(
        __name__,
        template_folder=str(ROOT / "templates"),
        static_folder=str(ROOT / "static"),
    )
    app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY", "pingly-dev-secret")
    app.config["PINGLY"] = cfg
    # Idempotent: creates missing tables/columns. Safe to run on every startup.
    db.init_db(cfg.db_path)

    @app.context_processor
    def inject_globals():
        return {
            "live_sends_enabled": cfg.enable_live_sends,
            "now": datetime.now(),
            "logged_in": session.get("logged_in", False),
        }

    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            if (
                username == cfg.auth_username
                and cfg.auth_password_hash
                and check_password_hash(cfg.auth_password_hash, password)
            ):
                session["logged_in"] = True
                session.permanent = True
                return redirect(url_for("dashboard"))
            error = "Invalid username or password."
        return render_template("login.html", error=error)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/")
    @login_required
    def dashboard():
        status_filter = request.args.get("status") or None
        if status_filter and status_filter not in db.VALID_STATUSES:
            status_filter = None
        messages = db.list_messages(cfg.db_path, status=status_filter)
        counts = db.counts_by_status(cfg.db_path)
        return render_template(
            "dashboard.html",
            messages=messages,
            counts=counts,
            status_filter=status_filter,
            health_check_active=db.is_health_check_active(cfg.db_path),
        )

    @app.route("/health-check/toggle", methods=["POST"])
    @login_required
    def toggle_health_check():
        currently_active = db.is_health_check_active(cfg.db_path)
        if currently_active:
            db.cancel_health_checks(cfg.db_path)
            flash("Daily health check turned OFF.", "success")
        else:
            now = datetime.now()
            next_send = now.replace(hour=17, minute=30, second=0, microsecond=0)
            if next_send <= now:
                next_send += timedelta(days=1)
            db.insert_message(
                cfg.db_path,
                name="Health Check",
                phone="+18012309944",
                message="__health__",
                send_at=next_send,
                recurrence="daily",
            )
            flash(f"Daily health check turned ON — first send {next_send.strftime('%b %-d at %-I:%M %p')}.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/messages/new", methods=["GET", "POST"])
    @login_required
    def new_message():
        form = {
            "name": "", "phone": "", "message": "",
            "send_date": "",
            "send_hour": "9", "send_minute": "00", "send_ampm": "AM",
            "send_now": False,
            "recurrence": "none",
        }
        errors = {}
        # Prefill from a contact when arriving via ?contact_id=N
        if request.method == "GET":
            cid = request.args.get("contact_id", type=int)
            if cid:
                c = db.get_contact(cfg.db_path, cid)
                if c:
                    form["name"] = c["name"]
                    form["phone"] = c["phone"]
        if request.method == "POST":
            form["name"] = request.form.get("name", "")
            form["phone"] = request.form.get("phone", "")
            form["message"] = request.form.get("message", "")
            form["send_date"] = request.form.get("send_date", "")
            form["send_hour"] = request.form.get("send_hour", "9")
            form["send_minute"] = request.form.get("send_minute", "00")
            form["send_ampm"] = request.form.get("send_ampm", "AM")
            form["send_now"] = request.form.get("send_now") == "on"
            form["recurrence"] = request.form.get("recurrence", "none")
            time_str = _build_time_str(form["send_hour"], form["send_minute"], form["send_ampm"])
            send_at_str = f"{form['send_date']} {time_str}".strip()

            cleaned, errors = validate_message_payload(
                form["name"], form["phone"], form["message"], send_at_str,
                send_now=form["send_now"], recurrence=form["recurrence"],
            )

            if not errors:
                action = request.form.get("action", "preview")
                if action == "confirm":
                    mid = db.insert_message(
                        cfg.db_path,
                        cleaned["name"],
                        cleaned["phone"],
                        cleaned["message"],
                        cleaned["send_at"],
                        recurrence=cleaned["recurrence"],
                    )
                    rec = cleaned["recurrence"]
                    suffix = f" ({rec})" if rec != "none" else ""
                    flash(f"Message #{mid} queued for {cleaned['send_at']}{suffix}.", "success")
                    return redirect(url_for("message_detail", message_id=mid))
                # action == 'preview'
                return render_template("confirm_message.html", cleaned=cleaned, form=form)

        return render_template(
            "new_message.html",
            form=form,
            errors=errors,
            contacts=db.list_contacts(cfg.db_path),
        )

    @app.route("/messages/<int:message_id>")
    @login_required
    def message_detail(message_id: int):
        row = db.get_message(cfg.db_path, message_id)
        if not row:
            abort(404)
        return render_template("message_detail.html", m=row)

    @app.route("/messages/<int:message_id>/cancel", methods=["POST"])
    @login_required
    def cancel_message(message_id: int):
        if db.cancel_message(cfg.db_path, message_id):
            flash(f"Message #{message_id} cancelled.", "success")
        else:
            flash(f"Message #{message_id} could not be cancelled (not pending).", "error")
        return redirect(url_for("message_detail", message_id=message_id))

    @app.route("/messages/<int:message_id>/retry", methods=["POST"])
    @login_required
    def retry_message(message_id: int):
        if db.retry_message(cfg.db_path, message_id):
            flash(f"Message #{message_id} requeued.", "success")
        else:
            flash(f"Message #{message_id} could not be retried (not failed).", "error")
        return redirect(url_for("message_detail", message_id=message_id))

    @app.route("/import", methods=["GET", "POST"])
    @login_required
    def import_csv_view():
        summary = None
        error = None
        if request.method == "POST":
            file = request.files.get("file")
            if not file or not file.filename:
                error = "Please choose a CSV file."
            else:
                try:
                    data = file.read().decode("utf-8-sig")
                    summary = import_csv(cfg.db_path, io.StringIO(data))
                    flash(
                        f"Imported {summary.imported} message(s), {summary.failed} failed.",
                        "success" if summary.failed == 0 else "error",
                    )
                except Exception as e:
                    log.exception("CSV import failed")
                    error = f"CSV import failed: {e}"
        return render_template("import_csv.html", summary=summary, error=error)

    # ----- Address book -----
    @app.route("/contacts")
    @login_required
    def contacts_list():
        return render_template("contacts.html", contacts=db.list_contacts(cfg.db_path))

    @app.route("/contacts/new", methods=["GET", "POST"])
    @login_required
    def contact_new():
        form = {"name": "", "phone": "", "notes": ""}
        errors = {}
        if request.method == "POST":
            form["name"] = request.form.get("name", "")
            form["phone"] = request.form.get("phone", "")
            form["notes"] = request.form.get("notes", "")
            cleaned, errors = validate_contact_payload(form["name"], form["phone"], form["notes"])
            if not errors:
                cid = db.insert_contact(cfg.db_path, cleaned["name"], cleaned["phone"], cleaned["notes"])
                flash(f"Added contact #{cid}: {cleaned['name']}.", "success")
                return redirect(url_for("contacts_list"))
        return render_template("contact_form.html", form=form, errors=errors, contact=None)

    @app.route("/contacts/<int:contact_id>/edit", methods=["GET", "POST"])
    @login_required
    def contact_edit(contact_id: int):
        c = db.get_contact(cfg.db_path, contact_id)
        if not c:
            abort(404)
        form = {"name": c["name"], "phone": c["phone"], "notes": c["notes"] or ""}
        errors = {}
        if request.method == "POST":
            form["name"] = request.form.get("name", "")
            form["phone"] = request.form.get("phone", "")
            form["notes"] = request.form.get("notes", "")
            cleaned, errors = validate_contact_payload(form["name"], form["phone"], form["notes"])
            if not errors:
                db.update_contact(cfg.db_path, contact_id, cleaned["name"], cleaned["phone"], cleaned["notes"])
                flash(f"Updated contact #{contact_id}.", "success")
                return redirect(url_for("contacts_list"))
        return render_template("contact_form.html", form=form, errors=errors, contact=c)

    @app.route("/contacts/<int:contact_id>/delete", methods=["POST"])
    @login_required
    def contact_delete(contact_id: int):
        if db.delete_contact(cfg.db_path, contact_id):
            flash(f"Deleted contact #{contact_id}.", "success")
        else:
            flash(f"Contact #{contact_id} not found.", "error")
        return redirect(url_for("contacts_list"))

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("404.html"), 404

    return app
