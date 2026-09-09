# Claude handoff — RadioScribe professionalization

Updated: 2026-08-25 (second pass)

## Current stopping point

This pass picked up from Codex's handoff below: it ran a 6-angle background
code review (correctness, removed-behavior, cross-file, line-by-line,
efficiency, reuse) across the uncommitted Monitoring Groups work plus
Codex's own pre-migration-backup change, fixed every confirmed correctness
bug, then implemented backlog item 3 (config schema validation + atomic
writes) end to end with tests. The live `config.yaml`, database, recordings,
accounts, and process were not modified or exercised — all verification used
temporary directories/configs and throwaway SQLite databases, per §0 of
`PROFESSIONALIZATION_PLAN.md`.

## Bugs found and fixed this pass

1. **`_transcription_worker` could die silently forever** (`radioscribe.py`).
   `logstore.next_queued_call()` was called outside any try/except, and the
   existing except-block's own `mark_transcription_failed()` fallback call
   was also unguarded. Any transient DB error (lock contention, disk
   hiccup) on either call would kill the daemon worker thread permanently —
   the watcher would keep recording and queuing calls forever with nothing
   left to transcribe them, and nothing short of noticing the thread was
   gone would reveal it. Now every iteration of the loop is guarded and
   logs-and-continues instead of dying.
2. **Monitoring group `enabled: false` was silently ignored** (`channels.py`).
   `rsconfig.validate_monitoring_groups()` fills in `group.setdefault("enabled",
   True)` implying groups can be toggled off, but `ChannelIndex.__init__`
   never checked it — every channel in a "disabled" group was still fully
   recorded/transcribed. `ChannelIndex` now skips disabled groups' channels
   entirely (they resolve as unlisted, same as being removed from config).
3. **Malformed `monitoring_groups` POST body caused an uncaught 500**
   (`webapp.py`). A non-list `monitoring_groups`, a non-dict group, or a
   non-dict channel raised `AttributeError`/`TypeError` before reaching the
   only `except ValueError` guard. Shape is now checked explicitly and
   rejected with a normal 400 + message.
4. **Preferences saves spuriously reported "restart needed" on almost every
   save once monitoring_groups was configured** (`webapp.py`). The
   restart-needed comparison ran on the *raw* POST body against the
   *normalized* (defaulted, int-coerced) stored config — a mismatch on
   nearly every save. Normalization/validation of `monitoring_groups` now
   runs before the restart-needed check, so both sides compare like-for-like.
5. **Stale `channel_status.last_call_id` after a call is deleted as noise**
   (`radioscribe.py` / `logstore.py`). A queued call's id was written into
   `channel_status.last_call_id` optimistically; if the transcript turned
   out empty/hallucinated and the row was deleted, `last_call_id` kept
   pointing at a row that no longer existed (the existing upsert's COALESCE
   can only fill in a missing value, never clear a stale one). Added
   `logstore.latest_call_id_for_channel()` and made
   `_refresh_channel_backlog_status()` recompute `last_call_id` from the
   `calls` table directly instead of trusting the earlier optimistic write.
6. **Daily `.log` file could print calls out of chronological order**
   (`logstore.py: compute_display`). The Primary/Secondary priority queue
   means the transcription worker can finish a more-recently-queued Primary
   call before an older Secondary call still waiting — so `LogWriter`'s
   "gap since last call" arithmetic could go negative. A negative gap was
   being treated like a short/contiguous gap (prints a bare time, no
   header), silently mixing unrelated calls together in the human-readable
   audit trail. Negative gaps now force a full date/time + header reprint,
   same as an unrelated/discontinuous call. (The live web view is unaffected
   — it's re-sorted by id server-side.)
7. **A typo'd `talkgroup_id` (e.g. `"52730a"`) silently created a dead
   channel route** (`rsconfig.py`). `validate_monitoring_groups()` only
   checked that `talkgroup_id` was present, not that it was numeric; a
   non-numeric value would never match a real parsed call, with zero error
   feedback to whoever configured it. Now coerced to `int` at validation
   time, raising a clear `ValueError` if it can't be.

All 16 of Codex's existing `tests/test_monitoring_groups.py` tests still
pass unchanged after these fixes (`python -m unittest discover -s tests -v`).

## Completed in this pass — backlog item 3 (config schema validation + atomic writes)

Per §5 item 3 of `PROFESSIONALIZATION_PLAN.md` and the "next safe
implementation slice" below from Codex's pass:

- **`rsconfig.py`**: added `validate_scalars()` (a declarative
  `_SCALAR_SCHEMA` covering every dotted key `static/app.js`'s Preferences
  save can send — paths, capture, whisper, logging, notifications,
  dashboard, debug, auth, features — with type/range checks), plus
  `validate_talkgroups()`, `validate_team_talkgroups()`, and
  `validate_notification_rules()`. Also hardened `validate_monitoring_groups()`
  to reject a non-numeric `talkgroup_id` (bug 7 above).
- **`configedit.py`**: `save()` is now atomic — writes to a temp file in the
  same directory, flushes, `os.fsync()`s, then `os.replace()`s onto the
  target path (atomic on both POSIX and Windows), cleaning up the temp file
  on any failure. Every setter (`update_scalars`, `set_talkgroups`,
  `set_notification_rules`, `set_team_talkgroups`, `set_monitoring_groups`)
  now validates via the matching `rsconfig.validate_*()` before ever opening
  the file for writing.
- **`webapp.py`**: `api_save_preferences()` now validates every section of
  the POST body up front (scalars, talkgroups, notification_rules,
  team_talkgroups, plus the existing monitoring_groups check) *before* any
  `configedit.set_*` call runs, so one invalid section can no longer leave
  config.yaml with only the earlier sections' changes applied. `ValueError`
  from validation now maps to 400 (was 500); genuine I/O failures
  (`OSError`/`KeyError`) still map to 500.
- **`tests/test_config_validation.py`** (new, 26 tests): valid/invalid
  scalars (including the `bool`-is-not-`int` trap), talkgroups, team
  talkgroups, notification rules, duplicate monitoring-group routes and
  non-numeric talkgroup_id, and three atomic-write tests — successful save
  updates the file with no leftover temp file, a failed dump (mocked)
  leaves the original file byte-for-byte untouched with no leftover temp
  file, and invalid scalars are rejected before the file is ever opened.

Total suite: **42 tests, all passing** (`python -m unittest discover -s
tests -v`); `python -m compileall -q .` passes; `python -c "import
configedit; import rsconfig"` confirms no import cycle from configedit's
new `import rsconfig`.

## Audio path containment — checked, already correct

`webapp.py`'s `/api/audio/<int:call_id>` (a backlog item 4 concern) already
resolves the looked-up filename against `recordings_dir` and rejects
anything whose resolved parent isn't exactly `recordings_dir` — proper
containment against traversal via a crafted `audio_file` value. No fix
needed; noted here so the next pass doesn't re-investigate it.

## Existing work that predates this pass

The worktree was already dirty when this pass began (the in-progress
Monitoring Groups feature across configuration, storage, pipeline,
dashboard, templates, JavaScript, and CSS) plus Codex's first-pass additions
(`tests/test_monitoring_groups.py`, the pre-migration backup in
`logstore.py`). `channels.py`, `PROFESSIONALIZATION_PLAN.md`, and
`CLAUDE_CODE_REVIEW_PROMPT.md` were already untracked. No commit was made —
the repository already contains one large mixed uncommitted change and the
owner did not explicitly request commits.

## Next safe implementation slice

Backlog item 4: **auth/authorization/CSRF/path-security route tests.**
`webapp.py` has ~30 routes gated by `@auth.require_role(...)`, a CSRF check
in a `before_request`-style hook (`auth.csrf_valid()`), and the audio-path
containment already verified above. This needs a Flask test-client fixture
(throwaway config + app root, per §0) exercising: each role tier can/can't
reach routes gated above it; POST routes reject a missing/invalid CSRF
token; session behavior around login/logout. This is a distinct PR-sized
slice from item 3 above — start it fresh rather than folding it in.

After that, continue down §5: CI for Windows/Linux (item 5), replace the
Flask dev server with Waitress (item 6), a minimal health endpoint (item 7),
shutdown reproduction (item 8), dashboard launch diagnostics (item 9), and
documentation reconciliation (item 10) — in that order, per
`PROFESSIONALIZATION_PLAN.md` §5.
