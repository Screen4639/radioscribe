"""SQLite-backed store for transcribed calls, shared by radioscribe.py and webapp.py.

Both processes open the same database file concurrently (one writer, one or more
readers), so WAL mode is enabled to let reads and writes proceed without blocking
each other.
"""

import sqlite3
import time
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 4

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
    original_transcript TEXT,
    audio_file TEXT NOT NULL UNIQUE,
    latitude REAL,
    longitude REAL,
    notes TEXT,
    edited INTEGER NOT NULL DEFAULT 0,
    assigned_name TEXT,
    channel_id TEXT,
    group_id TEXT,
    priority TEXT,
    transcription_state TEXT NOT NULL DEFAULT 'complete',
    queued_at REAL,
    retry_count INTEGER NOT NULL DEFAULT 0,
    next_retry_at REAL,
    last_error TEXT,
    quarantined_at REAL
);
CREATE INDEX IF NOT EXISTS idx_calls_date ON calls(call_date);
CREATE INDEX IF NOT EXISTS idx_calls_talkgroup ON calls(talkgroup_id);
CREATE INDEX IF NOT EXISTS idx_calls_epoch ON calls(epoch);
CREATE TABLE IF NOT EXISTS channel_status (
    channel_id TEXT PRIMARY KEY,
    group_id TEXT,
    recording_state TEXT NOT NULL DEFAULT 'idle',
    transcription_state TEXT NOT NULL DEFAULT 'off',
    last_call_id INTEGER,
    updated_epoch REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS transcript_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    transcript TEXT NOT NULL,
    editor TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_epoch REAL NOT NULL,
    FOREIGN KEY(call_id) REFERENCES calls(id) ON DELETE CASCADE,
    UNIQUE(call_id, revision)
);
CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    occurred_epoch REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT,
    target_id TEXT,
    outcome TEXT NOT NULL,
    session_id TEXT,
    device_id TEXT,
    remote_addr TEXT,
    details_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_audit_occurred ON audit_events(occurred_epoch);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_events(action);
"""

# Indexes on columns added by _migration_2 -- must run after _migrate()
# has actually added those columns (a brand-new database only gets them via
# ALTER TABLE, never via the CREATE TABLE above), so these live here instead
# of in SCHEMA.
_POST_MIGRATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_calls_channel ON calls(channel_id);
CREATE INDEX IF NOT EXISTS idx_calls_transcription_state ON calls(transcription_state);
CREATE INDEX IF NOT EXISTS idx_calls_retry ON calls(transcription_state, next_retry_at);
"""

# Columns added by each migration, in the schema-version-1 shipped release.
# SQLite has no "ADD COLUMN IF NOT EXISTS" -- _add_columns() adds each one
# inside a try/except, ignoring the "duplicate column" error on a database
# that already has it. Each migration owns its own explicit column list
# (rather than slicing one shared list by index) so a column inserted
# anywhere but the end can never silently shift which already-shipped
# migration claims it.
_MIGRATION_1_COLUMNS = [
    ("latitude", "REAL"),
    ("longitude", "REAL"),
    ("notes", "TEXT"),
    ("edited", "INTEGER NOT NULL DEFAULT 0"),
    ("assigned_name", "TEXT"),
]

# Monitoring Groups & Listening Workspace: channel_id/group_id/priority are
# NULL for calls logged before this feature (or in legacy mode, i.e. no
# monitoring_groups configured). transcription_state defaults to 'complete'
# so every pre-existing row -- already fully transcribed by definition,
# since rows were only ever inserted after transcription -- stays correct
# with no backfill needed. queued_at is deliberately separate from `epoch`
# (the transmission's own timestamp, parsed from its filename): the two are
# usually close in live mode, but aren't guaranteed to be (clock drift, a
# backlog of older files) -- next_queued_call()'s starvation check needs the
# real wait time, not the recording time.
_MIGRATION_2_COLUMNS = [
    ("channel_id", "TEXT"),
    ("group_id", "TEXT"),
    ("priority", "TEXT"),
    ("transcription_state", "TEXT NOT NULL DEFAULT 'complete'"),
    ("queued_at", "REAL"),
]

_MIGRATION_3_COLUMNS = [
    ("retry_count", "INTEGER NOT NULL DEFAULT 0"),
    ("next_retry_at", "REAL"),
    ("last_error", "TEXT"),
    ("quarantined_at", "REAL"),
]


def _migration_4(conn: sqlite3.Connection) -> None:
    _add_columns(conn, [("original_transcript", "TEXT")])
    # Rows still queued/transcribing at migration time have transcript=""
    # (see insert_pending_call); leave original_transcript NULL for those so
    # complete_call()'s COALESCE can still fill in the real first Whisper
    # output instead of getting stuck on the empty placeholder.
    conn.execute(
        "UPDATE calls SET original_transcript = transcript WHERE original_transcript IS NULL AND transcript != ''"
    )
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS transcript_revisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, call_id INTEGER NOT NULL,
            revision INTEGER NOT NULL, transcript TEXT NOT NULL, editor TEXT NOT NULL,
            reason TEXT NOT NULL, created_at TEXT NOT NULL, created_epoch REAL NOT NULL,
            FOREIGN KEY(call_id) REFERENCES calls(id) ON DELETE CASCADE,
            UNIQUE(call_id, revision)
        );
        CREATE TABLE IF NOT EXISTS audit_events (
            id TEXT PRIMARY KEY, occurred_at TEXT NOT NULL, occurred_epoch REAL NOT NULL,
            actor TEXT NOT NULL, action TEXT NOT NULL, target_type TEXT, target_id TEXT,
            outcome TEXT NOT NULL, session_id TEXT, device_id TEXT, remote_addr TEXT,
            details_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS idx_audit_occurred ON audit_events(occurred_epoch);
        CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_events(action);
    """)


def _needs_migration(conn: sqlite3.Connection) -> bool:
    """Return whether an existing calls database predates the current schema.

    Mirrors _migrate()'s own PRAGMA user_version check exactly, so the two
    can never disagree about whether a migration -- and therefore a
    pre-migration backup -- is about to run. (Column/table presence is not a
    reliable proxy: a future migration might not add any new column at all.)
    """
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "calls" not in tables:
        return False
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    return current < SCHEMA_VERSION


def _backup_before_migration(conn: sqlite3.Connection, db_path: Path) -> Path | None:
    """Create a consistent, restorable SQLite copy before changing an old schema.

    The SQLite backup API includes committed WAL content, unlike copying only
    the main database file. A new timestamped file is used for every upgrade
    attempt so an earlier known-good backup is never overwritten.
    """
    if not db_path.exists() or not _needs_migration(conn):
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = db_path.with_name(f"{db_path.name}.pre-migration-{stamp}.bak")
    backup_conn = sqlite3.connect(str(backup_path))
    try:
        conn.backup(backup_conn)
    finally:
        backup_conn.close()
    return backup_path


def _add_columns(conn: sqlite3.Connection, columns: list[tuple[str, str]]) -> None:
    for name, coltype in columns:
        try:
            conn.execute(f"ALTER TABLE calls ADD COLUMN {name} {coltype}")
        except sqlite3.OperationalError as exc:
            if "duplicate column name" not in str(exc):
                raise


def _migration_1(conn: sqlite3.Connection) -> None:
    _add_columns(conn, _MIGRATION_1_COLUMNS)


def _migration_2(conn: sqlite3.Connection) -> None:
    _add_columns(conn, _MIGRATION_2_COLUMNS)
    conn.execute("""CREATE TABLE IF NOT EXISTS channel_status (
        channel_id TEXT PRIMARY KEY, group_id TEXT,
        recording_state TEXT NOT NULL DEFAULT 'idle',
        transcription_state TEXT NOT NULL DEFAULT 'off',
        last_call_id INTEGER, updated_epoch REAL NOT NULL
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_calls_channel ON calls(channel_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_calls_transcription_state ON calls(transcription_state)")


def _migration_3(conn: sqlite3.Connection) -> None:
    _add_columns(conn, _MIGRATION_3_COLUMNS)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_calls_retry ON calls(transcription_state, next_retry_at)")


MIGRATIONS = {1: _migration_1, 2: _migration_2, 3: _migration_3, 4: _migration_4}


def _migrate(conn: sqlite3.Connection) -> None:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    if current > SCHEMA_VERSION:
        raise RuntimeError(
            f"Database schema version {current} is newer than this RadioScribe build supports ({SCHEMA_VERSION})."
        )
    if current == SCHEMA_VERSION:
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        for version in range(current + 1, SCHEMA_VERSION + 1):
            MIGRATIONS[version](conn)
            conn.execute(f"PRAGMA user_version = {version}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def connect(db_path: str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        existing = path.exists() and "calls" in {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        if existing:
            _backup_before_migration(conn, path)
            _migrate(conn)
        else:
            conn.executescript(SCHEMA)
            conn.executescript(_POST_MIGRATE_INDEXES)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.commit()
        return conn
    except BaseException:
        conn.close()
        raise


def insert_call(conn: sqlite3.Connection, record: dict) -> int | None:
    """Insert a transcribed call. Returns the new row id, or None if audio_file
    was already present (e.g. reprocessed after a restart).

    channel_id/group_id/priority are None and transcription_state stays at
    its 'complete' default for legacy-mode calls (no monitoring_groups
    configured) -- callers only need to pass them when a channel matched."""
    record = {
        "latitude": None,
        "longitude": None,
        "assigned_name": None,
        "channel_id": None,
        "group_id": None,
        "priority": None,
        "transcription_state": "complete",
        "queued_at": None,
        **record,
    }
    # A queued call is inserted with transcript="" as a placeholder before
    # transcription even starts (see insert_pending_call); original_transcript
    # must stay NULL in that case, not "", so complete_call()'s
    # COALESCE(original_transcript, ...) can still fill in the real first
    # Whisper output instead of getting stuck on the empty placeholder.
    record.setdefault("original_transcript", record["transcript"] or None)
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO calls
            (ts, epoch, call_date, call_time, system_name, talkgroup_id,
             talkgroup_name, radio_id, transcript, original_transcript, audio_file, latitude, longitude,
             assigned_name, channel_id, group_id, priority, transcription_state, queued_at)
        VALUES (:ts, :epoch, :call_date, :call_time, :system_name, :talkgroup_id,
                :talkgroup_name, :radio_id, :transcript, :original_transcript, :audio_file, :latitude, :longitude,
                :assigned_name, :channel_id, :group_id, :priority, :transcription_state, :queued_at)
        """,
        record,
    )
    conn.commit()
    return cur.lastrowid if cur.rowcount else None


def insert_pending_call(conn: sqlite3.Connection, record: dict) -> int | None:
    """Insert a call row at file-detection time, before transcription has
    even started -- this is what makes a recording's audio queryable/playable
    via /api/audio right away, regardless of how long it waits in the
    transcription queue (see the Monitoring Groups plan). `record` should
    set transcription_state to 'queued' (transcribe_enabled) or 'off'
    (transcribe disabled for this channel); transcript starts empty and is
    filled in later by complete_call(). Returns the new row id, or None if
    audio_file was already present."""
    record = {"transcript": "", **record}
    return insert_call(conn, record)


def mark_transcribing(conn: sqlite3.Connection, call_id: int) -> None:
    conn.execute("UPDATE calls SET transcription_state = 'transcribing' WHERE id = ?", (call_id,))
    conn.commit()


def complete_call(conn: sqlite3.Connection, call_id: int, transcript: str) -> None:
    conn.execute(
        "UPDATE calls SET transcript = ?, original_transcript = COALESCE(original_transcript, ?), transcription_state = 'complete' WHERE id = ?",
        (transcript, transcript, call_id),
    )
    conn.commit()


def mark_transcription_failed(conn: sqlite3.Connection, call_id: int, error: str = "") -> None:
    conn.execute(
        "UPDATE calls SET transcription_state = 'failed', last_error = ? WHERE id = ?",
        (error[:1000], call_id),
    )
    conn.commit()


def schedule_retry(conn: sqlite3.Connection, call_id: int, error: str, delay_seconds: float) -> None:
    conn.execute(
        "UPDATE calls SET transcription_state = 'queued', retry_count = retry_count + 1, "
        "next_retry_at = ?, last_error = ? WHERE id = ?",
        (time.time() + delay_seconds, error[:1000], call_id),
    )
    conn.commit()


def retry_failed_call(conn: sqlite3.Connection, call_id: int) -> bool:
    cur = conn.execute(
        "UPDATE calls SET transcription_state = 'queued', queued_at = ?, next_retry_at = NULL, "
        "quarantined_at = NULL WHERE id = ? AND transcription_state IN ('failed', 'quarantined')",
        (time.time(), call_id),
    )
    conn.commit()
    return bool(cur.rowcount)


def quarantine_call(conn: sqlite3.Connection, call_id: int, error: str) -> None:
    conn.execute(
        "UPDATE calls SET transcription_state = 'quarantined', quarantined_at = ?, last_error = ? WHERE id = ?",
        (time.time(), error[:1000], call_id),
    )
    conn.commit()


def failed_calls(conn: sqlite3.Connection, limit: int = 100) -> list:
    return conn.execute(
        "SELECT * FROM calls WHERE transcription_state IN ('failed', 'quarantined') ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()


def queue_metrics(conn: sqlite3.Connection) -> dict:
    row = conn.execute(
        "SELECT COUNT(*) count, MIN(queued_at) oldest, "
        "SUM(CASE WHEN transcription_state = 'failed' THEN 1 ELSE 0 END) failures, "
        "SUM(CASE WHEN transcription_state = 'quarantined' THEN 1 ELSE 0 END) quarantined "
        "FROM calls WHERE transcription_state IN ('queued', 'transcribing', 'failed', 'quarantined')"
    ).fetchone()
    queued = conn.execute("SELECT COUNT(*) FROM calls WHERE transcription_state = 'queued'").fetchone()[0]
    oldest = row["oldest"]
    return {
        "depth": queued,
        "oldest_age_seconds": round(max(0, time.time() - oldest), 1) if oldest else None,
        "failures": int(row["failures"] or 0),
        "quarantined": int(row["quarantined"] or 0),
    }


def delete_call(conn: sqlite3.Connection, call_id: int) -> None:
    conn.execute("DELETE FROM calls WHERE id = ?", (call_id,))
    conn.commit()


def has_queued_calls(conn: sqlite3.Connection, channel_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM calls WHERE channel_id = ? AND transcription_state = 'queued' LIMIT 1",
        (channel_id,),
    ).fetchone()
    return row is not None


def requeue_stuck_transcriptions(conn: sqlite3.Connection) -> int:
    """Call once at worker startup. Any row still marked 'transcribing'
    belongs to a worker that isn't running anymore (this process just
    started) -- put it back in the queue instead of leaving it stuck
    forever. Returns the number of rows requeued."""
    cur = conn.execute("UPDATE calls SET transcription_state = 'queued' WHERE transcription_state = 'transcribing'")
    conn.commit()
    return cur.rowcount


def next_queued_call(conn: sqlite3.Connection, max_secondary_wait_seconds: float = 60) -> sqlite3.Row | None:
    """Priority-aware, starvation-safe pick of the next call for the Whisper
    worker: the oldest Primary job normally jumps the queue, unless the
    oldest Secondary job has been waiting longer than
    max_secondary_wait_seconds -- then that Secondary job goes first, so a
    continuously busy Primary channel can never starve Secondary channels
    indefinitely (spec: "older Secondary jobs should eventually receive
    processing time"). Uses `queued_at` (wall-clock time the row was queued)
    rather than `epoch` (the transmission's own recorded timestamp) for the
    wait calculation -- the two are usually close in live mode, but aren't
    guaranteed to be, and starvation protection needs the real wait time."""
    oldest_secondary = conn.execute(
        "SELECT * FROM calls WHERE transcription_state = 'queued' AND priority = 'secondary' "
        "AND (next_retry_at IS NULL OR next_retry_at <= strftime('%s','now')) "
        "ORDER BY queued_at ASC LIMIT 1"
    ).fetchone()
    if oldest_secondary is not None and (time.time() - oldest_secondary["queued_at"]) > max_secondary_wait_seconds:
        return oldest_secondary

    oldest_primary = conn.execute(
        "SELECT * FROM calls WHERE transcription_state = 'queued' AND priority = 'primary' "
        "AND (next_retry_at IS NULL OR next_retry_at <= strftime('%s','now')) "
        "ORDER BY queued_at ASC LIMIT 1"
    ).fetchone()
    return oldest_primary if oldest_primary is not None else oldest_secondary


def latest_call_id_for_channel(conn: sqlite3.Connection, channel_id: str) -> int | None:
    """Most recent surviving call id for this channel, or None if it has none
    right now -- e.g. its only call so far turned out to be noise (empty
    transcript / hallucination) and was deleted by delete_call()."""
    row = conn.execute(
        "SELECT id FROM calls WHERE channel_id = ? ORDER BY id DESC LIMIT 1",
        (channel_id,),
    ).fetchone()
    return row["id"] if row else None


def get_all_channel_status(conn: sqlite3.Connection) -> list:
    return conn.execute("SELECT * FROM channel_status").fetchall()


def upsert_channel_status(
    conn: sqlite3.Connection,
    channel_id: str,
    group_id: str | None,
    recording_state: str | None = None,
    transcription_state: str | None = None,
    last_call_id: int | None = None,
) -> None:
    """Rolled-up per-channel summary for the (Phase 3) UI status strip --
    NOT the transcription queue itself. Any number of calls rows for the
    same channel_id can independently sit at transcription_state='queued';
    this table only tracks "what to show right now for this channel",
    upserted with whatever fields the caller knows about (unset fields keep
    their previous value via COALESCE)."""
    conn.execute(
        """
        INSERT INTO channel_status (channel_id, group_id, recording_state, transcription_state, last_call_id, updated_epoch)
        VALUES (:channel_id, :group_id, COALESCE(:recording_state, 'idle'), COALESCE(:transcription_state, 'off'), :last_call_id, :updated_epoch)
        ON CONFLICT(channel_id) DO UPDATE SET
            group_id = :group_id,
            recording_state = COALESCE(:recording_state, channel_status.recording_state),
            transcription_state = COALESCE(:transcription_state, channel_status.transcription_state),
            last_call_id = COALESCE(:last_call_id, channel_status.last_call_id),
            updated_epoch = :updated_epoch
        """,
        {
            "channel_id": channel_id,
            "group_id": group_id,
            "recording_state": recording_state,
            "transcription_state": transcription_state,
            "last_call_id": last_call_id,
            "updated_epoch": time.time(),
        },
    )
    conn.commit()


def update_call(
    conn: sqlite3.Connection,
    call_id: int,
    transcript: str | None = None,
    notes: str | None = None,
    *,
    editor: str = "system",
    reason: str = "Not specified",
) -> bool:
    """Edits a call's transcript and/or notes. `edited` flips to 1 only when
    the transcript itself changes (a note-only edit doesn't mean the
    transcription diverged from what whisper actually produced)."""
    row = conn.execute("SELECT transcript, original_transcript FROM calls WHERE id = ?", (call_id,)).fetchone()
    if row is None:
        return False

    sets = []
    params: dict = {"id": call_id}
    if notes is not None:
        sets.append("notes = :notes")
        params["notes"] = notes
    if transcript is not None:
        sets.append("transcript = :transcript")
        params["transcript"] = transcript
        if transcript != row["transcript"]:
            sets.append("edited = 1")
            sets.append("original_transcript = COALESCE(original_transcript, transcript)")
            revision = conn.execute(
                "SELECT COALESCE(MAX(revision), 0) + 1 FROM transcript_revisions WHERE call_id = ?", (call_id,)
            ).fetchone()[0]
            now = time.time()
            conn.execute(
                "INSERT INTO transcript_revisions "
                "(call_id, revision, transcript, editor, reason, created_at, created_epoch) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    call_id,
                    revision,
                    transcript,
                    editor,
                    reason.strip() or "Not specified",
                    datetime.fromtimestamp(now, timezone.utc).isoformat().replace("+00:00", "Z"),
                    now,
                ),
            )
    if not sets:
        return True

    conn.execute(f"UPDATE calls SET {', '.join(sets)} WHERE id = :id", params)
    conn.commit()
    return True


def transcript_history(conn: sqlite3.Connection, call_id: int) -> dict | None:
    call = conn.execute("SELECT id, original_transcript, transcript FROM calls WHERE id = ?", (call_id,)).fetchone()
    if call is None:
        return None
    revisions = conn.execute(
        "SELECT revision, transcript, editor, reason, created_at FROM transcript_revisions "
        "WHERE call_id = ? ORDER BY revision",
        (call_id,),
    ).fetchall()
    return {
        "call_id": call_id,
        "original_transcript": call["original_transcript"],
        "current_transcript": call["transcript"],
        "revisions": [dict(row) for row in revisions],
    }


def append_audit_event(
    conn: sqlite3.Connection,
    action: str,
    *,
    actor: str = "system",
    target_type: str | None = None,
    target_id: str | int | None = None,
    outcome: str = "success",
    session_id: str | None = None,
    device_id: str | None = None,
    remote_addr: str | None = None,
    details: dict | None = None,
) -> str:
    """Append a structured UTC audit event. Details must never contain secrets or full transcripts."""
    now = time.time()
    event_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO audit_events (id, occurred_at, occurred_epoch, actor, action, target_type, target_id, "
        "outcome, session_id, device_id, remote_addr, details_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            event_id,
            datetime.fromtimestamp(now, timezone.utc).isoformat().replace("+00:00", "Z"),
            now,
            actor,
            action,
            target_type,
            None if target_id is None else str(target_id),
            outcome,
            session_id,
            device_id,
            remote_addr,
            json.dumps(details or {}, sort_keys=True, separators=(",", ":")),
        ),
    )
    conn.commit()
    return event_id


def list_audit_events(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM audit_events ORDER BY occurred_epoch DESC LIMIT ?", (max(1, min(limit, 1000)),)
    ).fetchall()
    result = []
    for row in rows:
        event = dict(row)
        event["details"] = json.loads(event.pop("details_json"))
        result.append(event)
    return result


def prune_audit_events(conn: sqlite3.Connection, days: int, *, now: float | None = None) -> int:
    if days <= 0:
        return 0
    cur = conn.execute("DELETE FROM audit_events WHERE occurred_epoch < ?", ((now or time.time()) - days * 86400,))
    conn.commit()
    return cur.rowcount


def clear_all_calls(conn: sqlite3.Connection) -> int:
    """Delete every logged call. Irreversible -- callers must confirm with
    the user before calling this. Returns the number of rows deleted.

    Doesn't VACUUM afterward -- that needs an exclusive lock and could block
    for a while (or fail) if the live watcher is concurrently writing;
    reclaiming disk space isn't worth that risk here."""
    # foreign_keys isn't PRAGMA-enabled on this connection, so the calls ->
    # transcript_revisions ON DELETE CASCADE never fires on its own -- without
    # this, Clear History would leave every edited call's full revision text
    # (including corrected transcripts) behind in the database forever.
    conn.execute("DELETE FROM transcript_revisions")
    cur = conn.execute("DELETE FROM calls")
    conn.commit()
    return cur.rowcount


def known_audio_files(conn: sqlite3.Connection) -> set:
    rows = conn.execute("SELECT audio_file FROM calls").fetchall()
    return {row["audio_file"] for row in rows}


def get_last_call(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM calls ORDER BY id DESC LIMIT 1").fetchone()


def get_recent_calls(conn: sqlite3.Connection, limit: int = 100) -> list:
    rows = conn.execute("SELECT * FROM calls ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return list(reversed(rows))


def get_calls_since(conn: sqlite3.Connection, since_id: int, limit: int = 200) -> list:
    return conn.execute(
        "SELECT * FROM calls WHERE id > ? ORDER BY id ASC LIMIT ?",
        (since_id, limit),
    ).fetchall()


def _build_where_clause(
    date: str | None = None,
    talkgroup_id: str | None = None,
    keyword: str | None = None,
    person: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    time_from: str | None = None,
    time_to: str | None = None,
    channel_id: str | None = None,
    states: list[str] | None = None,
    call_ids: list[int] | None = None,
) -> tuple[str, list]:
    clauses = []
    params: list = []
    if date:
        clauses.append("call_date = ?")
        params.append(date)
    if date_from:
        clauses.append("call_date >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("call_date <= ?")
        params.append(date_to)
    if time_from:
        clauses.append("call_time >= ?")
        params.append(time_from)
    if time_to:
        clauses.append("call_time <= ?")
        params.append(time_to)
    if talkgroup_id:
        clauses.append("talkgroup_id = ?")
        params.append(talkgroup_id)
    if keyword:
        clauses.append("transcript LIKE ? ESCAPE '\\'")
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.append(f"%{escaped}%")
    if person:
        # Exact match against the already-resolved, baked-in assigned_name --
        # not a LIKE, since the dropdown feeding this offers exact known values.
        clauses.append("assigned_name = ?")
        params.append(person)
    if channel_id:
        clauses.append("channel_id = ?")
        params.append(channel_id)
    if states:
        placeholders = ", ".join("?" for _ in states)
        clauses.append(f"transcription_state IN ({placeholders})")
        params.extend(states)
    if call_ids:
        placeholders = ", ".join("?" for _ in call_ids)
        clauses.append(f"id IN ({placeholders})")
        params.extend(call_ids)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def search_calls(
    conn: sqlite3.Connection,
    date: str | None = None,
    talkgroup_id: str | None = None,
    keyword: str | None = None,
    person: str | None = None,
    page: int = 1,
    page_size: int = 50,
    date_from: str | None = None,
    date_to: str | None = None,
    time_from: str | None = None,
    time_to: str | None = None,
    channel_id: str | None = None,
    states: list[str] | None = None,
    sort: str = "newest",
) -> tuple[list, int]:
    where, params = _build_where_clause(
        date, talkgroup_id, keyword, person, date_from, date_to, time_from, time_to, channel_id, states
    )
    total = conn.execute(f"SELECT COUNT(*) FROM calls {where}", params).fetchone()[0]

    offset = max(page - 1, 0) * page_size
    rows = conn.execute(
        f"SELECT * FROM calls {where} ORDER BY id {'ASC' if sort == 'oldest' else 'DESC'} LIMIT ? OFFSET ?",
        [*params, page_size, offset],
    ).fetchall()
    return rows, total


def search_calls_all(
    conn: sqlite3.Connection,
    date: str | None = None,
    talkgroup_id: str | None = None,
    keyword: str | None = None,
    person: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    time_from: str | None = None,
    time_to: str | None = None,
    channel_id: str | None = None,
    states: list[str] | None = None,
    call_ids: list[int] | None = None,
    sort: str = "oldest",
) -> list:
    where, params = _build_where_clause(
        date, talkgroup_id, keyword, person, date_from, date_to, time_from, time_to, channel_id, states, call_ids
    )
    return conn.execute(
        f"SELECT * FROM calls {where} ORDER BY id {'DESC' if sort == 'newest' else 'ASC'}",
        params,
    ).fetchall()


def distinct_talkgroups(conn: sqlite3.Connection) -> list:
    return conn.execute(
        """
        SELECT DISTINCT talkgroup_id, talkgroup_name FROM calls
        WHERE talkgroup_id IS NOT NULL
        ORDER BY talkgroup_name COLLATE NOCASE
        """
    ).fetchall()


def distinct_assigned_names(conn: sqlite3.Connection) -> list:
    return conn.execute(
        """
        SELECT DISTINCT assigned_name FROM calls
        WHERE assigned_name IS NOT NULL
        ORDER BY assigned_name COLLATE NOCASE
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
        # A negative gap means this row is out of chronological order relative
        # to the previous one -- e.g. the transcription worker's Primary/Secondary
        # priority queue (logstore.next_queued_call) can finish a more-recently
        # queued call before an older one still waiting. Treat that the same as
        # "no relation to the previous row" rather than letting it look like a
        # contiguous short gap, which would print a bare time with no date and
        # skip a header reprint for an unrelated call.
        out_of_order = gap is not None and gap < 0

        row["display_time"] = (
            row["call_time"]
            if gap is not None and not out_of_order and gap <= active_window_seconds
            else f"{row['call_date']} {row['call_time']}"
        )
        row["show_header"] = (
            gap is None or out_of_order or gap > header_silence_minutes * 60 or row["talkgroup_id"] != last_tg
        )

        out.append(row)
        last_epoch = row["epoch"]
        last_tg = row["talkgroup_id"]

    return out
