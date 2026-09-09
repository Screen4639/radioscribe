# Data governance and lifecycle

RadioScribe is scoped as a self-hosted, single-workstation or small-team operational tool. It is not an evidence-management system. Deployments that treat recordings as official records or possible evidence need an approved legal-hold, chain-of-custody, access-review, and deletion policy before use.

## Records and accountability

Machine transcripts are stored in `calls.original_transcript` and are never replaced by an operator correction. The current corrected text remains in `calls.transcript`; each change also appends a row to `transcript_revisions` with the editor, UTC timestamp, reason, and complete revised text. Editors can retrieve this history from `GET /api/calls/<id>/transcript-history`.

Material web actions append structured rows to `audit_events`. Each event records the actor, action, target, outcome, UTC time, browser device tag, login-session tag, remote address, and non-secret structured details. Admins can retrieve the newest events from `GET /api/audit-events?limit=200`. Passwords, tokens, transcript bodies, and note bodies are deliberately excluded from audit details. Audit events are included in the normal SQLite backup.

When authentication is disabled, the actor is recorded as `local-operator`; individual attribution is impossible in that mode. Enable authentication when “who” must identify a person.

## Time

Canonical machine timestamps and audit/revision timestamps are stored in UTC. API timestamps use ISO 8601 with a trailing `Z`; retention uses Unix epoch seconds. Call display continues to use the configured/local display convention. Exports include the stored timestamp, so consumers must not infer a timezone from wall-clock-only fields such as `call_time`. The host should synchronize its clock through Windows Time or another trusted NTP source. UTC storage avoids ambiguous or nonexistent local times during daylight-saving transitions.

## Classification and access

- Configuration, account metadata, personnel names, radio assignments, transcripts, and audio are operational-sensitive data.
- Password hashes and notification credentials are restricted secrets and must not appear in exports, diagnostics, or audit details.
- Viewer personnel access is denied unless granted per account; editors and admins have operational access. History exports require an authenticated user when authentication is enabled and are themselves audited.
- Backups inherit the highest classification of their contents. Store them on access-controlled media and delete obsolete copies according to the deployment policy.

## Retention and deletion

`retention.audio_days`, `transcript_days`, `logs_days`, `exports_days`, and `audit_days` are independent. Zero means keep indefinitely. A retention run permanently removes expired data; transcript deletion also removes its revision rows and any still-referenced audio so files are not orphaned. Audit expiry removes old database audit rows. Clear History permanently deletes calls and daily log files but appends an audit event describing the counts removed.

There is no legal-hold feature in this small-team scope. If a hold is required, stop scheduled/manual retention and preserve a verified backup before proceeding. Restore is an offline administrative operation; the restored database carries the audit history present at backup time.

