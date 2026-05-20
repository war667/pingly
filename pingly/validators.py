import re
from calendar import monthrange
from datetime import datetime, timedelta
from typing import Optional, Tuple

VALID_RECURRENCES = ("none", "daily", "weekly", "monthly")

# E.164: + followed by 8-15 digits. Personal use, so we're permissive but sane.
_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")


def normalize_phone(phone: str) -> str:
    return re.sub(r"[\s\-\(\)\.]", "", (phone or "").strip())


def validate_phone(phone: str) -> Optional[str]:
    p = normalize_phone(phone)
    if not p:
        return "Phone number is required."
    if not _E164_RE.match(p):
        return "Phone number must be E.164 format, e.g. +14155551212."
    return None


def validate_message(message: str) -> Optional[str]:
    if not message or not message.strip():
        return "Message body is required."
    if len(message) > 1600:
        return "Message must be 1600 characters or fewer."
    return None


def validate_name(name: str) -> Optional[str]:
    if not name or not name.strip():
        return "Recipient name is required."
    return None


_AMPM_RE = re.compile(r"^(.+?)\s+(\d{1,2})(?::(\d{1,2}))?\s*(am|pm)\s*$", re.IGNORECASE)


def parse_send_at(send_at_str: str) -> Tuple[Optional[datetime], Optional[str]]:
    if not send_at_str or not send_at_str.strip():
        return None, "Send time is required."
    s = send_at_str.strip().replace("T", " ")
    # Accept 12-hour format: "9 AM", "9:30pm", "11:15 PM" -> 24h
    m = _AMPM_RE.match(s)
    if m:
        date_part, hh, mm, ampm = m.groups()
        h = int(hh); mi = int(mm or 0)
        if ampm.upper() == "PM" and h != 12:
            h += 12
        elif ampm.upper() == "AM" and h == 12:
            h = 0
        s = f"{date_part.strip()} {h:02d}:{mi:02d}"
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H"):
        try:
            return datetime.strptime(s, fmt), None
        except ValueError:
            continue
    return None, "Send time must be like '09:00' or '9:00 PM'."


def validate_send_at_not_past(dt: datetime) -> Optional[str]:
    if dt < datetime.now().replace(second=0, microsecond=0):
        return "Send time cannot be in the past."
    return None


def validate_contact_payload(name: str, phone: str, notes: str = ""):
    """Returns (cleaned_dict, errors_dict)."""
    errors = {}
    if e := validate_name(name):
        errors["name"] = e
    if e := validate_phone(phone):
        errors["phone"] = e
    cleaned = {
        "name": (name or "").strip(),
        "phone": normalize_phone(phone),
        "notes": (notes or "").strip() or None,
    }
    return cleaned, errors


def validate_recurrence(value: str) -> Tuple[str, Optional[str]]:
    v = (value or "none").strip().lower()
    if v not in VALID_RECURRENCES:
        return "none", f"Recurrence must be one of {', '.join(VALID_RECURRENCES)}."
    return v, None


def next_occurrence(dt: datetime, recurrence: str) -> Optional[datetime]:
    """Compute the next send time for a recurring message."""
    if recurrence == "daily":
        return dt + timedelta(days=1)
    if recurrence == "weekly":
        return dt + timedelta(days=7)
    if recurrence == "monthly":
        y, m = dt.year, dt.month + 1
        if m > 12:
            m = 1
            y += 1
        day = min(dt.day, monthrange(y, m)[1])
        return dt.replace(year=y, month=m, day=day)
    return None


def validate_message_payload(
    name: str,
    phone: str,
    message: str,
    send_at_str: str,
    send_now: bool = False,
    recurrence: str = "none",
):
    """Returns (cleaned_dict, errors_dict). If send_now=True, send_at is set to now()."""
    errors = {}
    if e := validate_name(name):
        errors["name"] = e
    if e := validate_phone(phone):
        errors["phone"] = e
    if e := validate_message(message):
        errors["message"] = e

    rec, e = validate_recurrence(recurrence)
    if e:
        errors["recurrence"] = e

    if send_now:
        send_at = datetime.now().replace(microsecond=0)
    else:
        send_at, e = parse_send_at(send_at_str)
        if e:
            errors["send_at"] = e
        elif send_at and (e := validate_send_at_not_past(send_at)):
            errors["send_at"] = e

    cleaned = {
        "name": (name or "").strip(),
        "phone": normalize_phone(phone),
        "message": (message or "").strip(),
        "send_at": send_at,
        "recurrence": rec,
    }
    return cleaned, errors
