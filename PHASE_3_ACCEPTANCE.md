# Phase 3 acceptance — reliability, observability, and recovery

Implemented:

- Public process liveness at `/health/live` and authenticated, component-level readiness at `/health/ready`.
- Admin-only System Health page with capture, folders, latest call, queue age/depth, failed/quarantined calls, model cache, database integrity, disk threshold, clock, notification test, manual retry, backup, retention, and diagnostic controls.
- JSON diagnostic logs with event, severity, component, correlation fields, exception details, and recursive credential redaction.
- Exponential, bounded transcription retry; missing/inaccessible audio is quarantined; exhausted failures remain visible and can be manually retried.
- Signal-driven shutdown stops intake, lets the active transcription checkpoint or finish within the configured drain timeout, stops the capture child, and uses force only after the supervisor timeout.
- Independent age policies for recordings, database transcripts, diagnostic logs, exports, and audit logs. Scheduled retention runs daily while live.
- Online SQLite backup plus config, accounts, roster, sessions, and secret registry in a checksummed ZIP. Every backup is reopened, checksummed, and database-integrity checked before publishing.
- Offline verify/restore commands with verification before atomic state-file replacement.
- Low-disk readiness warning and protective intake pause before the configured free-space threshold is crossed.
- Redacted diagnostic bundles containing version, configuration shape, health snapshot, and bounded recent logs.

Recovery drill:

1. Stop the live watcher from the dashboard.
2. Create a backup with `python reliability.py backup --config config.yaml`.
3. Verify it with `python reliability.py verify <archive.zip> --config config.yaml`.
4. Restore it with `python reliability.py restore <archive.zip> --config config.yaml`.
5. Restart RadioScribe and confirm `/health/ready` reports the database integrity result as `ok`.

Retention values are days; `0` keeps that category indefinitely. Backup archives are written under `logs/backups` by default. A restore replaces managed state and therefore must be run while the live watcher is stopped.

Verification: `python -m pytest`, `python -m ruff check .`, `python -m mypy`, and `python -m build`.
