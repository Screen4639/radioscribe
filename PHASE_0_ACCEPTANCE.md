# Phase 0 acceptance contract

This document freezes the behavior of the Monitoring Groups development
milestone. `VERSION` remains `2.8.0`; Monitoring Groups is unreleased work on
top of that version and must not be described as a shipped 2.8 feature.

## Call decision table

| Configuration and match | Keep audio | Transcribe | Queue priority | History row |
| --- | --- | --- | --- | --- |
| No Monitoring Groups configured (legacy mode) | Yes | Yes | Secondary | Complete after transcription |
| Matching channel: Record on, Transcribe on | Yes | Yes | Configured Primary/Secondary | Queued, transcribing, then complete or failed |
| Matching channel: Record on, Transcribe off | Yes | No | None | Complete with transcription off |
| Matching channel: Record off, Transcribe on | Until successful transcription | Yes | Configured Primary/Secondary | Queued, transcribing, then complete or failed |
| Configured groups, but no enabled channel matches | No | No | None | None |
| Channel belongs to a disabled group | No | No | None | None |
| Duplicate audio filename already in history | Existing file is unchanged | No second transcription | None | No duplicate row |
| Transcription fails | Keep audio for diagnosis/retry | Attempt ends failed | None | Failed |
| Audio disappears before queued transcription | Already missing | Attempt ends failed | None | Failed |

A channel with a `system_name` matches only that system. A blank system name
matches the talkgroup on any system. Duplicate system/talkgroup routes and
multiple Primary channels are invalid configuration.

Primary calls normally run before Secondary calls. A Secondary call older
than the configured fairness threshold runs first so sustained Primary
traffic cannot starve it. On restart, calls left in `transcribing` return to
`queued` before work resumes.

## Operator-visible states

| Stored state | Dashboard text |
| --- | --- |
| `queued` | Waiting for transcription |
| `transcribing` | Transcribing... |
| `complete` | Transcript text |
| `failed` | Transcription failed |
| `off` | Transcription off |

`/api/live` exposes call state and `/api/channel-status` exposes the current
rolled-up state for configured channels. Legacy mode has no channel-status
rows.

## Safe configuration and database upgrades

Preferences validates every submitted section before writing anything. The
new YAML is written to a same-directory temporary file, flushed, and atomically
replaced; validation or serialization failure leaves the original bytes
unchanged.

Before a schema-changing database migration, RadioScribe creates
`<database>.pre-migration-<timestamp>.bak` using SQLite's backup API. It does
not create a backup when the schema is already current.

To roll back a failed upgrade:

1. Stop both `radioscribe.py` and `webapp.py`.
2. Preserve the failed database for diagnosis; do not overwrite the backup.
3. Copy the newest matching `.pre-migration-*.bak` file to the configured
   `paths.db_path` filename.
4. Run the previously installed RadioScribe version and verify Live and
   History before restarting capture.

The automated migration tests cover both the original pre-`_ADDED_COLUMNS`
schema and an exact reconstruction of the v2.8.0 schema. The first exercises
the complete historical ALTER TABLE chain; the second verifies the actual
released upgrade boundary, including preservation of its added-column data.
Both tests open the generated backup and verify its pre-upgrade schema and
contents.

## Verification

All tests use temporary configurations, recording folders, and SQLite files:

```powershell
python -m unittest discover -s tests -v
python -m compileall -q .
```

Coverage includes channel resolution and retention decisions, queue fairness,
restart recovery, duplicates and failures, migration/restore, atomic config
writes, live/channel-status routes, every route's login and CSRF gate, all
role-gated routes, Personnel's separate permission, and audio path containment.
