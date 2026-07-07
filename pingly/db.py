import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    phone         TEXT NOT NULL,
    message       TEXT NOT NULL,
    send_at       TIMESTAMP NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending',
    recurrence    TEXT NOT NULL DEFAULT 'none',
    series_id     INTEGER,
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at       TIMESTAMP,
    twilio_sid    TEXT,
    error_message TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_status_send_at ON messages(status, send_at);

CREATE TABLE IF NOT EXISTS contacts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    phone      TEXT NOT NULL,
    notes      TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_contacts_name ON contacts(name);
"""

VALID_STATUSES = {"pending", "sending", "sent", "failed", "cancelled"}
VALID_RECURRENCES = {"none", "daily", "weekly", "monthly"}


def _migrate(conn: sqlite3.Connection) -> None:
    """Idempotently add columns introduced after the original schema."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)").fetchall()}
    if "recurrence" not in cols:
        conn.execute("ALTER TABLE messages ADD COLUMN recurrence TEXT NOT NULL DEFAULT 'none'")
    if "series_id" not in cols:
        conn.execute("ALTER TABLE messages ADD COLUMN series_id INTEGER")


@contextmanager
def connect(db_path: str) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: str) -> None:
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)


def insert_message(
    db_path: str,
    name: str,
    phone: str,
    message: str,
    send_at: datetime,
    recurrence: str = "none",
    series_id: Optional[int] = None,
) -> int:
    if recurrence not in VALID_RECURRENCES:
        raise ValueError(f"Unknown recurrence: {recurrence}")
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO messages (name, phone, message, send_at, status, recurrence, series_id)
            VALUES (?, ?, ?, ?, 'pending', ?, ?)
            """,
            (name, phone, message, send_at, recurrence, series_id),
        )
        new_id = cur.lastrowid
        # First occurrence in a recurring series uses its own id as the series_id.
        if recurrence != "none" and series_id is None:
            conn.execute("UPDATE messages SET series_id = ? WHERE id = ?", (new_id, new_id))
        return new_id


def get_message(db_path: str, message_id: int) -> Optional[sqlite3.Row]:
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        return row


def list_messages(db_path: str, status: Optional[str] = None) -> List[sqlite3.Row]:
    query = "SELECT * FROM messages"
    params: tuple = ()
    if status:
        if status not in VALID_STATUSES:
            raise ValueError(f"Unknown status: {status}")
        query += " WHERE status = ?"
        params = (status,)
    query += " ORDER BY send_at ASC, id ASC"
    with connect(db_path) as conn:
        return conn.execute(query, params).fetchall()


def cancel_message(db_path: str, message_id: int) -> bool:
    """Cancel a pending message. Returns True if cancelled."""
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE messages
               SET status='cancelled', updated_at=CURRENT_TIMESTAMP
             WHERE id = ? AND status = 'pending'
            """,
            (message_id,),
        )
        return cur.rowcount == 1


def retry_message(db_path: str, message_id: int) -> bool:
    """Move a failed message back to pending. Returns True if updated."""
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE messages
               SET status='pending',
                   error_message=NULL,
                   updated_at=CURRENT_TIMESTAMP
             WHERE id = ? AND status = 'failed'
            """,
            (message_id,),
        )
        return cur.rowcount == 1


def claim_due_messages(db_path: str, now: datetime) -> List[sqlite3.Row]:
    """
    Atomically mark all due pending messages as 'sending' and return them.
    This is the duplicate-send guard: a row can only be claimed once.
    """
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            """
            SELECT * FROM messages
             WHERE status = 'pending' AND send_at <= ?
             ORDER BY send_at ASC
            """,
            (now,),
        ).fetchall()
        if not rows:
            conn.execute("COMMIT")
            return []
        ids = [r["id"] for r in rows]
        placeholders = ",".join("?" * len(ids))
        conn.execute(
            f"""
            UPDATE messages
               SET status='sending', updated_at=CURRENT_TIMESTAMP
             WHERE id IN ({placeholders}) AND status='pending'
            """,
            ids,
        )
        conn.execute("COMMIT")
        return rows


def mark_sent(db_path: str, message_id: int, twilio_sid: Optional[str]) -> None:
    now = datetime.now()
    with connect(db_path) as conn:
        conn.execute(
            """
            UPDATE messages
               SET status='sent',
                   twilio_sid=?,
                   sent_at=?,
                   updated_at=?,
                   error_message=NULL
             WHERE id = ?
            """,
            (twilio_sid, now, now, message_id),
        )


def mark_failed(db_path: str, message_id: int, error: str) -> None:
    now = datetime.now()
    with connect(db_path) as conn:
        conn.execute(
            """
            UPDATE messages
               SET status='failed',
                   error_message=?,
                   updated_at=?
             WHERE id = ?
            """,
            (error, now, message_id),
        )


def list_contacts(db_path: str) -> List[sqlite3.Row]:
    with connect(db_path) as conn:
        return conn.execute("SELECT * FROM contacts ORDER BY name COLLATE NOCASE").fetchall()


def get_contact(db_path: str, contact_id: int) -> Optional[sqlite3.Row]:
    with connect(db_path) as conn:
        return conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()


def get_contact_by_phone(db_path: str, phone: str) -> Optional[sqlite3.Row]:
    with connect(db_path) as conn:
        return conn.execute("SELECT * FROM contacts WHERE phone = ?", (phone,)).fetchone()


def insert_contact(db_path: str, name: str, phone: str, notes: Optional[str] = None) -> int:
    with connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO contacts (name, phone, notes) VALUES (?, ?, ?)",
            (name, phone, notes or None),
        )
        return cur.lastrowid


def update_contact(db_path: str, contact_id: int, name: str, phone: str, notes: Optional[str]) -> bool:
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE contacts SET name=?, phone=?, notes=?, updated_at=CURRENT_TIMESTAMP
             WHERE id=?
            """,
            (name, phone, notes or None, contact_id),
        )
        return cur.rowcount == 1


def delete_contact(db_path: str, contact_id: int) -> bool:
    with connect(db_path) as conn:
        cur = conn.execute("DELETE FROM contacts WHERE id=?", (contact_id,))
        return cur.rowcount == 1


def is_health_check_active(db_path: str) -> bool:
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM messages WHERE message = '__health__' AND status = 'pending' LIMIT 1"
        ).fetchone()
        return row is not None


def cancel_health_checks(db_path: str) -> int:
    with connect(db_path) as conn:
        cur = conn.execute(
            "UPDATE messages SET status='cancelled', updated_at=CURRENT_TIMESTAMP "
            "WHERE message = '__health__' AND status = 'pending'"
        )
        return cur.rowcount


def counts_by_status(db_path: str) -> dict:
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM messages GROUP BY status"
        ).fetchall()
        counts = {s: 0 for s in VALID_STATUSES}
        for r in rows:
            counts[r["status"]] = r["n"]
        return counts
