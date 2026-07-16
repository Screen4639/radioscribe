"""SQLite-backed store for transcribed calls, shared by radioscribe.py and webapp.py.

Both processes open the same database file concurrently (one writer, one or more
readers), so WAL mode is enabled to let reads and writes proceed without blocking
each other.
"""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    epoch REAL NOT NULL,
    call_date TEXT NOT NULL,
    call_time TEXT NOT NULL,
    system_name TEXT,
    talkgroup_id TEXT,
    talkgroup_name TEXT,
    radio_id TEXT,
    transcript TEXT NOT NULL,
    audio_file TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_calls_date ON calls(call_date);
CREATE INDEX IF NOT EXISTS idx_calls_talkgroup ON calls(talkgroup_id);
CREATE INDEX IF NOT EXISTS idx_calls_epoch ON calls(epoch);
"""


def connect(db_path: str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def insert_call(conn: sqlite3.Connection, record: dict) -> int | None:
    """Insert a transcribed call. Returns the new row id, or None if audio_file
    was already present (e.g. reprocessed after a restart)."""
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO calls
            (ts, epoch, call_date, call_time, system_name, talkgroup_id,
             talkgroup_name, radio_id, transcript, audio_file)
        VALUES (:ts, :epoch, :call_date, :call_time, :system_name, :talkgroup_id,
                :talkgroup_name, :radio_id, :transcript, :audio_file)
        """,
        record,
    )
    conn.commit()
    return cur.lastrowid if cur.rowcount else None


def clear_all_calls(conn: sqlite3.Connection) -> int:
    """Delete every logged call. Irreversible -- callers must confirm with
    the user before calling this. Returns the number of rows deleted.

    Doesn't VACUUM afterward -- that needs an exclusive lock and could block
    for a while (or fail) if the live watcher is concurrently writing;
    reclaiming disk space isn't worth that risk here."""
    cur = conn.execute("DELETE FROM calls")
    conn.commit()
    return cur.rowcount


def known_audio_files(conn: sqlite3.Connection) -> set:
    rows = conn.execute("SELECT audio_file FROM calls").fetchall()
    return {row["audio_file"] for row in rows}


def get_last_call(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM calls ORDER BY id DESC LIMIT 1").fetchone()


def get_recent_calls(conn: sqlite3.Connection, limit: int = 100) -> list:
    rows = conn.execute(
        "SELECT * FROM calls ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return list(reversed(rows))


def get_calls_since(conn: sqlite3.Connection, since_id: int, limit: int = 200) -> list:
    return conn.execute(
        "SELECT * FROM calls WHERE id > ? ORDER BY id ASC LIMIT ?",
        (since_id, limit),
    ).fetchall()


def search_calls(
    conn: sqlite3.Connection,
    date: str | None = None,
    talkgroup_id: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list, int]:
    clauses = []
    params: list = []
    if date:
        clauses.append("call_date = ?")
        params.append(date)
    if talkgroup_id:
        clauses.append("talkgroup_id = ?")
        params.append(talkgroup_id)
    if keyword:
        clauses.append("transcript LIKE ? ESCAPE '\\'")
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.append(f"%{escaped}%")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = conn.execute(f"SELECT COUNT(*) FROM calls {where}", params).fetchone()[0]

    offset = max(page - 1, 0) * page_size
    rows = conn.execute(
        f"SELECT * FROM calls {where} ORDER BY id DESC LIMIT ? OFFSET ?",
        [*params, page_size, offset],
    ).fetchall()
    return rows, total


def distinct_talkgroups(conn: sqlite3.Connection) -> list:
    return conn.execute(
        """
        SELECT DISTINCT talkgroup_id, talkgroup_name FROM calls
        WHERE talkgroup_id IS NOT NULL
        ORDER BY talkgroup_name COLLATE NOCASE
        """
    ).fetchall()


def compute_display(rows: list, active_window_seconds: int, header_silence_minutes: int, prev_row=None) -> list:
    """Attach `display_time` and `show_header` to each row based on the same
    grouping rules used for the plain-text daily logs: a short gap collapses to
    a bare time, a long silence re-prints the full date/time and talkgroup
    header.
    """
    out = []
    last_epoch = prev_row["epoch"] if prev_row else None
    last_tg = prev_row["talkgroup_id"] if prev_row else None

    for row in rows:
        row = dict(row)
        gap = row["epoch"] - last_epoch if last_epoch is not None else None

        row["display_time"] = (
            row["call_time"] if gap is not None and gap <= active_window_seconds
            else f"{row['call_date']} {row['call_time']}"
        )
        row["show_header"] = (
            gap is None
            or gap > header_silence_minutes * 60
            or row["talkgroup_id"] != last_tg
        )

        out.append(row)
        last_epoch = row["epoch"]
        last_tg = row["talkgroup_id"]

    return out
