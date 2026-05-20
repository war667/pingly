import csv
import io
from dataclasses import dataclass, field
from typing import IO, List, Union

from . import db
from .validators import validate_message_payload

REQUIRED_COLUMNS = {"name", "phone", "message", "send_at"}


@dataclass
class RowResult:
    row_number: int
    ok: bool
    message_id: int = 0
    errors: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)


@dataclass
class ImportSummary:
    imported: int = 0
    failed: int = 0
    results: List[RowResult] = field(default_factory=list)


def import_csv(db_path: str, source: Union[str, IO[str]]) -> ImportSummary:
    """
    Import a CSV file (path or file-like with text content) of scheduled messages.
    """
    if isinstance(source, str):
        f = open(source, "r", newline="", encoding="utf-8-sig")
        owned = True
    else:
        # Wrap bytes in text if needed
        mode = getattr(source, "mode", "")
        if isinstance(mode, str) and "b" in mode:
            data = source.read()
            f = io.StringIO(data.decode("utf-8-sig"))
        else:
            f = source
        owned = False

    summary = ImportSummary()
    try:
        reader = csv.DictReader(f)
        if reader.fieldnames is None or not REQUIRED_COLUMNS.issubset({c.strip() for c in reader.fieldnames}):
            raise ValueError(
                f"CSV must have header columns: {sorted(REQUIRED_COLUMNS)}; got {reader.fieldnames}"
            )
        for i, raw in enumerate(reader, start=2):  # start=2 -> header is row 1
            cleaned, errors = validate_message_payload(
                raw.get("name", ""),
                raw.get("phone", ""),
                raw.get("message", ""),
                raw.get("send_at", ""),
                recurrence=raw.get("recurrence", "none") or "none",
            )
            if errors:
                summary.failed += 1
                summary.results.append(RowResult(i, False, errors=errors, raw=raw))
                continue
            mid = db.insert_message(
                db_path,
                cleaned["name"],
                cleaned["phone"],
                cleaned["message"],
                cleaned["send_at"],
                recurrence=cleaned["recurrence"],
            )
            summary.imported += 1
            summary.results.append(RowResult(i, True, message_id=mid, raw=raw))
    finally:
        if owned:
            f.close()

    return summary
