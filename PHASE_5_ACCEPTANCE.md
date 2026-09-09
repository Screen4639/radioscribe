# Phase 5 acceptance — governance, audit, and data lifecycle

Implemented for the documented self-hosted single/small-team scope:

- SQLite-backed append-oriented audit events with UTC time, actor, action, target, outcome, login-session/browser context, remote address, and redacted structured details.
- Auditing for login/logout, account and role/access changes, configuration changes, transcript/note edits, exports, history deletion, session changes, retries, backups, retention, and shutdown.
- Immutable original machine transcripts plus attributed, timestamped, reasoned revision history and an editor-only history API.
- An admin-only audit-event API with a bounded result limit.
- Database-backed audit retention and cascading revision cleanup when transcript records expire.
- Explicit UTC, daylight-saving, clock synchronization, data classification, backup handling, access, and deletion documentation in `DATA_GOVERNANCE.md`.

Deliberately deferred:

- Legal holds and evidentiary chain of custody. The roadmap requires a real deployment requirement before adding these, and RadioScribe currently identifies itself as a single/small-team operational tool rather than an evidence system.
- Multi-organization policy and field-level export policy. Existing personnel access grants remain the small-team privacy boundary.

Verification: `python -m pytest`, `python -m ruff check .`, `python -m mypy`, and `python -m build`.

