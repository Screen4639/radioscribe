# RadioScribe Professionalization Plan

Status: proposed for review — revised  
Prepared: 2026-08-25  
Revised: 2026-08-25 (Claude review pass — see reviewer notes below)  
Reviewed: 2026-08-25 (Codex reconciliation pass — marked below)  
Extended: 2026-08-25 (Claude — added Section 9, capability ideas beyond hardening)  
Extended: 2026-08-25 (Codex — reviewed Section 9 and added marked end-user capability recommendations)  
Amended: 2026-08-25 (Claude — consolidated Section 9 items that duplicated Phase 3/4 work; see marked amendments below)  
Scope: current workspace, including the uncommitted Monitoring Groups work

## Claude amendments (2026-08-25, second pass)

Codex's Section 9 additions (9.6-9.8) were sound but introduced duplication
against work already specified in Phases 3 and 4, and one priority-table
entry assumed an audience this plan hasn't confirmed yet. Marked
**[CLAUDE AMENDMENT N]** at each site so Codex's next pass can see exactly
what changed and why, same convention as the Codex reconciliation notes
above.

- **[CLAUDE AMENDMENT 1]** "One-click backup and support bundle" (9.6)
  restated Phase 3's "verified backup/restore" and "redacted diagnostic
  bundle" deliverables (§4, Phase 3) as if they were separate new work.
  Reframed as a UX requirement *on* those Phase 3 deliverables — a single
  button, a visible save location, restore instructions — rather than a
  duplicate line item, so there's one canonical place this gets built.
- **[CLAUDE AMENDMENT 2]** "Saved views and watchlists" (9.6) restated
  the "saved searches" deliverable already in Phase 4 (§4) and the
  saved-filters gap already listed under §3, P1 — Professional workflow.
  Reframed the same way: the useful new detail (one saved view can be a
  user's personal Live/History default without touching global config) is
  folded into the existing Phase 4 deliverable instead of standing alone.
- **[CLAUDE AMENDMENT 3]** Section 9.8's priority table ranked "Guided
  setup/preflight" #1 on the grounds that it "removes the largest barrier
  for a new user" — but whether there *is* a new-user audience beyond the
  current owner is still an open question in §7, the same question that
  already gates Phases 2 and 5 elsewhere in this document. Added a note
  tying that ranking to the §7 answer instead of assuming it, and noted
  vocabulary priming/the correction dictionary as the alternative #1 if the
  audience stays a single owner.

## Codex reconciliation notes (2026-08-25)

The following changes are explicitly marked so they can be distinguished
from Claude's edits:

- **[CODEX CHANGE 1]** Reclassified the proposed dashboard duplicate-instance
  guard. A second dashboard on the same host/port is already rejected by the
  operating system's port bind, the dashboard does not transcribe calls, and
  the live watcher has its own PID lock. A friendlier dashboard launch check
  may still be useful, but it is not a confirmed P0 corruption risk.
- **[CODEX CHANGE 2]** Reclassified shutdown as a P1 investigation. The route
  schedules `os._exit(0)` after its response closes, but reliability behind a
  tunnel has not been reproduced by this audit. Capture a failing test before
  choosing a fix.
- **[CODEX CHANGE 3]** Kept throwaway test isolation as a new safety rule but
  removed the unsupported claim that it was already documented as a standing
  workspace convention.
- **[CODEX CHANGE 4]** Kept a small security baseline for every deployment.
  Internet-facing controls remain conditional, but local/LAN deployments
  still require safe binding, authentication warnings, secret protection,
  and tests.
- **[CODEX CHANGE 5]** Reordered the first backlog around data-loss-sensitive
  Monitoring Groups behavior, migrations, configuration, and security tests.
  Dashboard singleton and shutdown work now follow evidence and reproduction.

All original Claude review notes remain below for traceability. Where a
Claude statement conflicts with a marked Codex change, the Codex change is
the accepted plan.

## Executive roadmap — accepted sequencing

**[CODEX CHANGE 11]** This is the controlling summary when later sections
appear to overlap:

1. **Stabilize the current Monitoring Groups work.** Define behavior and add
   tests before changing deletion, retention, queue, or migration behavior.
2. **Make releases safe.** Add versioned migrations, atomic configuration,
   security tests, CI, production serving, health, backup, and recovery.
3. **Improve the daily user workflow.** Prioritize setup/preflight,
   vocabulary assistance, audio review, bookmarks/review state, saved views,
   useful alerts, and faster search.
4. **Expose stable integrations.** Add webhooks and a scoped read-only API
   only after permissions and data schemas are stable.
5. **Build native capture Windows first.** Prove one declared SDR device and
   radio protocol/system without SDRTrunk, while retaining SDRTrunk fallback;
   port the proven boundary to Linux second and macOS third.

Release names are planning labels, not promises: the current stabilization
can ship as incremental v2.x releases; the professionally supportable product
defined in §8 is the v3.0 candidate; SDRTrunk-free Windows capture should be a
separately gated preview or later major release unless it reaches measured
parity early. This prevents the native-capture research effort from delaying
reliability and user improvements in the existing product.

## Reviewer notes (Claude, 2026-08-25)

The original draft was strategically sound but sized like an enterprise SaaS
transformation — CI matrices, WCAG 2.2 AA audits, a formal threat model,
append-only audit logging, service decomposition — for a project that
`README.md` describes as a self-hosted, single/small-team tool with "zero
manual steps after launch." That mismatch matters because this plan is
headed to an autonomous coding agent (Codex) next, and an agent will happily
execute 7 phases of enterprise process without ever questioning whether the
owner wanted that. This revision:

- Adds **Section 0**, ground rules for whoever implements this, including two
  safety constraints for implementation: tests must use throwaway
  config/port/DB rather than the owner's real pipeline, and no phase should
  leave the working application broken. **[CODEX CHANGE 3: these are adopted
  safeguards, not previously documented repository conventions.]**
- Folds in two concrete, already-known bugs that the original gap analysis
  described only in the abstract: `webapp.py` has no duplicate-instance
  guard, and `/api/shutdown` does not reliably terminate the process. A P0
  section that doesn't name the P0 bugs already on file isn't bulletproof.
- Marks Phases 4-6 as **scope to revisit**, not committed roadmap, and moves
  the "decisions needed from the owner" earlier and ties them to the phases
  they actually gate, since several (deployment scale, evidentiary status)
  change whether Phase 2 and Phase 5 are needed at all.
- Rewrites the first backlog (Section 5) as concrete, agent-executable tasks
  instead of narrative goals, since that's the part Codex will actually pick
  up first.
- Trims duplicated language across phases and tightens exit criteria that
  were unverifiable as written (e.g. "health within 30 seconds" with no
  stated measurement method).

Everything below is the original plan with these changes applied in place —
nothing was removed silently; scope that's now marked provisional is called
out where it stood before.

## 0. Ground rules for whoever implements this

These apply to every phase below and take priority over any deliverable
if they ever conflict.

1. **Never break the running instance.** This is not a greenfield app; the
   owner runs it against real SDRTrunk output today. Every phase must leave
   `main` runnable end-to-end. Land changes as small, reviewable commits, not
   one large rewrite per phase.
2. **Test against throwaway config/port/DB, never the real pipeline**, unless
   a task explicitly says otherwise. **[CODEX CHANGE 3: adopted by this plan
   as a safety rule; it was not found in the earlier workspace documentation.]**
3. **Don't silently resolve Section 7 decisions.** Several deliverables below
   (safe-default bind address, audience for viewer audio access, whether
   police/public-safety use is in scope) are product decisions, not
   engineering ones. If a task depends on one that hasn't been answered,
   stop and surface the question instead of picking an answer.
4. **Prefer the smallest change that meets the exit criteria.** Phases 4-6
   in particular contain enterprise-grade process (formal audits, service
   decomposition) that may be oversized for a single-maintainer tool — treat
   their deliverable lists as a menu to re-scope with the owner before
   starting, not a fixed checklist to complete in full.

## 1. Product direction

RadioScribe should evolve from a capable personal/LAN radio transcription tool into a dependable, operator-focused application for professional monitoring teams. The target is a product that can be installed predictably, operated continuously, audited, recovered, and trusted without requiring its operator to understand the source code.

The long-term product direction is **cross-platform native radio capture without requiring SDRTrunk**, delivered in this order:

1. Windows first, because it is the owner's primary development and operating environment.
2. Linux second, including a possible turnkey mini-PC/appliance edition.
3. macOS third, after the capture and decoder interfaces have proven portable.

SDRTrunk support remains an important, proven capture option throughout the transition. Native capture should be introduced incrementally rather than removing the existing integration before an equivalent path is validated.

This plan does **not** claim that RadioScribe is suitable for life-safety dispatch, evidentiary use, CJIS-regulated data, or public internet exposure. Those require explicit requirements, security review, policy controls, and validation beyond the current project.

### Proposed primary users

- Operator: monitors live traffic, listens to clips, searches calls, and records notes.
- Supervisor: reviews incidents, corrects transcripts, exports records, and manages assignments.
- Administrator: manages configuration, accounts, storage, updates, health, and recovery.
- Maintainer: diagnoses failures, tests releases, and supports deployments.

### Professional product principles

1. Never hide system health or transcription uncertainty.
2. Preserve original data; make edits and exports traceable.
3. Make destructive and high-impact controls deliberate and role-limited.
4. Prefer predictable recovery over clever automation.
5. Treat recordings, transcripts, personnel names, and credentials as sensitive.
6. Make the common live-monitoring workflow fast on desktop and mobile.

## 2. What exists today

RadioScribe is a Python application with two main processes: a recording watcher/transcription pipeline (`radioscribe.py`) and a Flask dashboard (`webapp.py`). It uses faster-whisper, SQLite/WAL, YAML configuration, Jinja templates, and plain JavaScript/CSS. It already includes live and historical views, PDF export, notifications, sessions, optional authentication and roles, personnel/radio assignment, PWA support, capture plugins, and Windows/Linux startup helpers.

There is active uncommitted work across the pipeline, database, configuration, UI, and a new `channels.py`. That work adds Monitoring Groups, channel priority, transcription queue state, and audio controls. It should be stabilized as its own milestone before broader refactoring.

Existing planning material found in this workspace:

- `README.md`, section **Roadmap**: DSD-FME, capture watchdog, GPS source, Rdio Scanner, multi-site support, and native capture/segmentation.
- `RELEASE_NOTES.md`: repeats remote access, Rdio Scanner playback, GPS, and multi-site ambitions, though parts are out of sync with the newer code.
- `CHANGELOG.md`: historical implementation notes and remaining placeholder work.
- Comments in `logstore.py` refer to the current Monitoring Groups plan, but no standalone plan document was found.

Baseline verification performed on 2026-08-25:

- `python -m compileall` passes.
- No automated test files were found.
- No `pyproject.toml`, CI workflow, container definition, or production WSGI configuration was found.
- Runtime secrets and local data are correctly ignored by Git in the current worktree.

## 3. Main gaps and priorities

### P0 — Release safety and correctness

- There is no automated regression safety net for parsing, configuration, migrations, queue priority, authentication, authorization, CSRF, path handling, or API behavior.
- **[CODEX CHANGE 1]** `webapp.py` has no friendly application-level
  duplicate-instance message, but this is not a confirmed P0 correctness
  defect. A second dashboard using the same host/port should fail its socket
  bind; the dashboard does not process recordings; SQLite WAL supports the
  intended web/worker concurrency; and `radioscribe.py` separately guards the
  live watcher with `live.pid`. Add a clearer launch diagnostic only if a
  reproducible operator problem remains.
- **[CODEX CHANGE 2]** `/api/shutdown` has a reported reliability concern,
  particularly when used through a tunnel, but the repository inspection did
  not reproduce it. First add a subprocess-level regression test that checks
  response delivery and bounded process exit; fix the route only if that test
  demonstrates the failure. Graceful multi-process shutdown remains Phase 3
  work regardless.
- The active Monitoring Groups change is large and cross-cutting. It changes when audio is retained or deleted, which calls enter history, and which calls are transcribed. These are data-loss-sensitive behaviors.
- Database schema changes are implemented as opportunistic `ALTER TABLE` statements without an explicit schema version or migration ledger.
- Configuration is mutable at runtime but lacks a formal schema, version, upgrade mechanism, and transactional validation workflow.
- Documentation and version/release notes can drift from actual routes and features.

### P0 — Secure and supportable deployment

- The dashboard uses Flask's development server. A professional deployment needs a supported production server, proxy guidance, trusted-proxy handling, timeouts, request-size limits, and TLS documentation.
- Authentication is optional and disabled by default while the dashboard defaults to `0.0.0.0`. The safe default and onboarding warnings need an explicit product decision.
- Login and registration rate limits are process-memory only and reset on restart. Account and personnel stores are JSON files, which limits concurrency, auditability, backup consistency, and permission enforcement.
- Sensitive SMTP and notification credentials are stored in YAML and rendered back into Preferences. Secret storage/redaction and file-permission checks are needed.
- There is no documented threat model, security support policy, dependency scanning, or release artifact verification.

### P1 — Operational trust

- Operators need a single health view covering capture process, recordings folder, transcription worker/model, queue age/depth, last successful call, database, disk capacity, notification channels, and clock/timezone.
- Current logs are useful but are not structured, correlated by call/job, or exposed through a support bundle.
- Backup, restore, retention, database integrity checks, and low-disk behavior are not first-class workflows.
- Transcription failures need a visible retry/dead-letter workflow rather than only a state value.
- There is no formal graceful-shutdown/drain contract between the web process, watcher, capture tool, and transcription worker.

### P1 — Professional workflow and information design

- Navigation is feature-oriented. Professional operators need situation-oriented views: Live Operations, Review/Search, Incidents/Collections, System Health, and Administration.
- A call should show source, time, transcription state, confidence/quality signal, audio availability, operator annotations, and edit history consistently.
- The UI needs consistent terminology, component states, keyboard/focus behavior, empty/error/loading states, and accessibility validation.
- Destructive controls such as Clear History, Stop Everything, and configuration changes need clear impact summaries, typed or step-up confirmation where justified, and audit records.
- Search/export should support saved filters, deterministic timezones, pagination at scale, CSV/JSON alongside PDF, and explicit export metadata.

### P2 — Maintainability and product delivery

- `webapp.py`, `radioscribe.py`, and `static/app.js` carry many unrelated responsibilities and will become difficult to test and change safely.
- Dependencies use broad minimum versions with no lockfile or reproducible release environment.
- There is no formal package, build, installer, upgrade/rollback workflow, compatibility matrix, or release checklist.
- Plugin contracts need fixture-based conformance tests, capability metadata, and version compatibility rules before adding more capture sources.

## 4. Phased implementation roadmap

### Phase 0 — Freeze and characterize the current work (1 milestone)

Goal: turn the active Monitoring Groups work into a reviewable, non-lossy change.

Deliverables:

- Record the intended behavior for legacy mode and configured Monitoring Groups in a decision table.
- Add fixture-based tests for channel resolution, allow-list behavior, record/delete decisions, Primary/Secondary fairness, restart recovery, duplicate files, failed transcription, and missing audio.
- Add Flask route tests for channel status, live updates, audio authorization/path containment, Preferences validation, and role/CSRF enforcement.
- Test database upgrades from a copy of the last released schema and validate rollback/backup instructions.
- Reconcile `README.md`, `RELEASE_NOTES.md`, `CHANGELOG.md`, `VERSION`, and the actual UI/routes.
- Split this feature into reviewable commits without discarding the user's existing uncommitted changes.

Exit criteria:

- All defined legacy and Monitoring Groups scenarios pass automatically.
- A failed migration or invalid config cannot damage the original database/configuration.
- Operators see queued, transcribing, complete, failed, and transcription-disabled states accurately.

### Phase 1 — Engineering foundation (1–2 milestones)

Goal: make every later change measurable and releasable.

Deliverables:

- Add `pyproject.toml` with supported Python versions, pinned/locked application dependencies, development dependencies, and standard commands.
- Establish `pytest` coverage for config, parsing, storage/migrations, auth/permissions, API routes, pipeline state transitions, and session isolation.
- Add linting, formatting, static typing on high-risk modules, dependency audit, and secret scan.
- Add CI on Windows and Linux for tests, lint, type checks, migration tests, and package/build validation.
- Introduce explicit schema versions and ordered, transactional SQLite migrations with pre-migration backup.
- Introduce versioned configuration validation with human-readable field errors and atomic saves.
- Add a release checklist and support matrix for Python, Windows, Linux, SDRTrunk, Whisper models, and browsers.

Exit criteria:

- A clean machine can build and test the same version reproducibly.
- Pull requests cannot merge with failing correctness/security checks.
- Old supported databases and configs upgrade through tested paths.

### Phase 2 — Security and deployment baseline (1 milestone) — scope depends on §7

Goal: define a deployment that can be responsibly supported.

Gated by the owner's answers in Section 7 — specifically the target
deployment (single workstation vs. small on-prem team vs. internet-facing
service) and whether the data counts as evidentiary. **[CODEX CHANGE 4]**
Every deployment still receives the production-server swap, safe binding and
authentication warnings, secret handling, route-security tests, and basic
security headers. Trusted-proxy configuration, TLS operations, durable
distributed rate limiting, and compliance-specific controls scale with the
chosen deployment. Do not build those expanded controls until the target is
confirmed.

Deliverables:

- Write a threat model covering LAN exposure, reverse proxies, malicious audio filenames, browser attacks, credential theft, local file access, and denial of service.
- Serve through a supported WSGI server (select and document Waitress for Windows or Gunicorn for Linux, or provide an equivalent platform-specific choice).
- Add explicit trusted-proxy configuration; never trust forwarded headers from arbitrary direct clients.
- Decide safe defaults for bind address and authentication. At minimum, show a blocking/high-visibility warning when binding beyond loopback without auth.
- Set cookie lifetime and renewal policy; invalidate active sessions after password, role, disablement, or secret rotation changes.
- Move users, durable rate-limit state, and audit events into SQLite or another transactional store.
- Add secret references/environment-variable support, masked Preferences fields, safe log redaction, restrictive permissions, and a credential-rotation guide.
- Add security headers and request limits, including CSP, clickjacking protection, content sniffing protection, and upload/body constraints where applicable.
- Add dependency/security reporting and a documented private vulnerability-reporting path.

Exit criteria:

- The supported remote-access path has TLS, authentication, trusted proxy boundaries, and a repeatable security checklist.
- A role change or account disablement takes effect for existing sessions promptly.
- Credentials never appear in normal HTML, logs, exports, or support bundles.

### Phase 3 — Reliability, observability, and recovery (1–2 milestones)

Goal: let an administrator know what is wrong and recover without source-level debugging.

Deliverables:

- Add `/health/live` and authenticated `/health/ready` checks with component-level results.
- Build a System Health page showing capture status, folder access, last call, queue depth/oldest age, model readiness, processing latency, failures, DB health, disk space, clock, and notification tests.
- Use structured logs with event names, severity, component, call/job correlation ID, and automatic secret/personnel redaction.
- Add bounded retries, retry classification, a visible failed-call queue, manual retry, and safe quarantine for malformed inputs.
- Define graceful shutdown: stop intake, drain or checkpoint work, commit state, then stop children within a timeout.
- Add scheduled retention, archive, and deletion policies separately for audio, transcripts, logs, exports, and audit events.
- Add verified backup/restore for database, config, users, roster, and session registry; include integrity checks and recovery drills.
- Implement low-disk thresholds and protective behavior before SQLite or recording storage fails.
- Add a redacted diagnostic bundle with versions, config shape, health snapshot, and recent logs.

Exit criteria:

- A non-developer can identify common failure modes from one page.
- Restart during any queue state causes no silent loss or duplicate final records.
- Backup and restore are tested automatically and documented operationally.

### Phase 4 — Operator-grade UX (1–2 milestones) — re-scope before starting

Goal: optimize the application around live monitoring and review.

Treat this list as a menu, not a checklist. Formal WCAG 2.2 AA review and a
full design-system pass are enterprise-scale efforts; for a single/small-team
tool, confirm with the owner which items address actual pain (e.g. mobile
live view, keyboard shortcuts) versus which are process for its own sake
before committing a milestone to them.

Deliverables:

- Conduct short workflow interviews or scenario walkthroughs for operator, supervisor, and administrator roles.
- Define a compact design system: typography, spacing, color tokens, status semantics, controls, tables/cards, dialogs, toasts, and responsive breakpoints.
- Redesign Live Operations with connection/health banner, filterable channel rail, clear newest/oldest mode, pause/catch-up behavior, unread/new-call count, keyboard shortcuts, and persistent per-user preferences.
- Standardize call cards/rows across Live and History with timestamp/timezone, channel/system/talkgroup, radio/person, transcription state, audio state, confidence/quality, notes, and edit marker.
- Redesign History as a scalable review workspace with URL-backed filters, saved searches, date/time ranges, sorting, result counts, bulk selection, and CSV/JSON/PDF exports.
- Add incident/collection grouping only after the exact operator workflow is validated; do not infer incidents automatically without a reviewable rule.
- Separate Operations, Review, and Administration navigation. Move shutdown, user management, system setup, and model management away from normal operator controls.
- Perform WCAG 2.2 AA-oriented review: keyboard operation, focus management, dialog behavior, contrast, labels, live-region announcements, reduced motion, and screen-reader names.
- Replace browser-native confirms for high-impact actions with consistent dialogs that state scope and recovery consequences.

Exit criteria:

- Core workflows are usable with keyboard, phone, and desktop layouts.
- Status is never communicated by color alone.
- An operator can find a recent priority call, play it, annotate it, and return to live monitoring without losing context.

### Phase 5 — Governance, audit, and data lifecycle (1 milestone) — scope depends on §7

Goal: make administrative actions and record changes accountable.

Gated by whether recordings/transcripts are operational-convenience data or
possible evidence (§7). If they're operational-convenience data for a
single/small team, a lighter subset (transcript edit history, basic
retention) likely covers it — full append-only audit events across every
action listed below is warranted mainly for the evidentiary or
multi-org case.

Deliverables:

- Add append-oriented audit events for authentication, account/role changes, configuration changes, transcript edits, notes, exports, deletion, session switches, retries, shutdowns, and restore operations.
- Store original transcript separately from corrected transcript; capture editor, timestamp, reason, and revision history.
- Define timezone and clock-sync behavior for display, storage, exports, and daylight-saving transitions.
- Add configurable retention/legal-hold primitives only if required by actual deployments.
- Add privacy controls for personnel identifiers and radio assignments, including least-privilege views and export rules.
- Add data classification, backup handling, deletion semantics, and operator/admin documentation.

Exit criteria:

- Every material mutation answers who, what, when, and from which session/device context.
- Original machine output remains recoverable after human correction.
- Deletion and retention behavior is documented and testable.

### Phase 6 — Architecture and ecosystem (later) — largest re-scope candidate

This phase is a multi-month-to-multi-year native-capture rewrite. Confirm
Phases 0-3 are actually done and stable, and confirm the SDR
device/protocol scope in §7, before turning any part of this into a
milestone. Until then it should stay a direction, not a backlog.

Goal: enable supported growth and deliver native, SDRTrunk-free capture after the foundation is stable.

Deliverables:

- Decompose Flask routes into blueprints and services; separate domain logic from HTTP and process launching.
- Split the JavaScript by page/component or adopt a modest build system only if UI complexity justifies it.
- Define typed domain objects for calls, channels, jobs, users, and audit events.
- Formalize the capture plugin API with capabilities, fixture packs, conformance tests, error contracts, and compatibility versions.
- Define an operating-system-neutral native capture boundary covering SDR device control, tuning, trunk-control following, call detection/segmentation, decoding, audio, and metadata events.
- Build the first native-capture proof of concept on **Windows**, supporting one explicitly selected SDR device and one explicitly selected radio system/protocol before expanding scope.
- Validate the Windows implementation against the same recordings and metadata produced through SDRTrunk; do not declare parity until loss, decode quality, call boundaries, and recovery have measurable acceptance results.
- Port the validated capture layer to **Linux second**, then consider a preconfigured Linux mini-PC/appliance image.
- Port to **macOS third**, accounting for driver distribution, code signing, notarization, permissions, and supported hardware.
- Keep the existing SDRTrunk plugin as a supported fallback and migration path on every platform where it works.
- Reassess the other roadmap items alongside this work: capture watchdog, Rdio Scanner/audio integration, validated DSD-FME support, multi-site operation, and GPS sources.
- Investigate decoder/codec licensing and distribution before selecting or bundling a P25 implementation.

Exit criteria:

- New capture plugins can be validated without live hardware.
- Web, worker, and storage components can be tested independently.
- Optional integrations cannot destabilize core capture and transcription.
- Native capture works on Windows without SDRTrunk for the declared hardware/protocol support matrix before Linux or macOS ports are treated as release commitments.

### Phase 7 — Native capture and protocol ecosystem

Goal: deliver the native-capture implementation prepared by Phase 6 while
retaining SDRTrunk as a supported fallback and supporting conventional as well
as trunked radio systems.

The complete Phase 7 scope, architecture, licensing gates, protocol order,
milestones NC-0 through NC-7, acceptance measurements, owner decisions, and
Claude review brief are maintained in `PHASE_7_PLAN.md`.

Phase 7 may begin with requirements, fixtures, licensing inventory, and the
offline service simulator. Hardware DSP and decoder implementation must not
bypass the NC-0 dependency and licensing gates documented in that plan.

Exit criteria:

- Native conventional capture is validated on the declared Windows hardware.
- Native P25 trunked capture meets the agreed SDRTrunk parity thresholds.
- Each additional advertised protocol/device combination has fixture and live
  validation with explicit limitations.
- SDRTrunk remains selectable and upgrade-safe throughout the migration.
- Distribution complies with the approved core and decoder-pack licensing
  model.

## 5. Recommended first backlog

The first implementation cycle should remain deliberately narrow. Each item
below is written as a concrete, independently verifiable task so it can be
picked up directly — per §0, use a throwaway config/port/DB for all of it,
never the owner's real pipeline, and land each as its own reviewable commit
rather than one combined change.

1. **Monitoring Groups acceptance tests.** Add fixture-based tests for
   channel resolution, allow-list behavior, record/delete decisions,
   Primary/Secondary fairness, restart recovery, duplicate files, failed
   transcription, and missing audio — covering both legacy mode and
   configured Monitoring Groups. Write these against the *current*
   uncommitted behavior first; do not change the feature to make tests pass.
2. **Migration safety.** Add an automatic pre-migration SQLite backup and a
   test that runs it against a copy of the last released schema, verifying
   both the upgrade and a restore-from-backup path.
3. **Config schema validation + atomic writes.** Reject invalid config with
   human-readable field errors before any write; make saves atomic (write
   temp file, then rename) so a crash mid-save can't corrupt `config.yaml`.
4. **Auth/authorization/CSRF/path-security route tests.** Cover role
   enforcement, CSRF tokens, and audio-path containment (no traversal
   outside the recordings folder) for every existing Flask route.
5. **CI for Windows and Linux.** Run the above tests, `python -m
   compileall`, and lint on every push, on both platforms.
6. **Replace the Flask dev server** in documented production launch paths
   with a supported WSGI server (Waitress on Windows is the natural
   default given this is the primary platform — see §2).
7. **Minimal health endpoint + page**: last call time, worker state, queue
   age, DB reachability, disk space.
8. **Shutdown reproduction and contract. [CODEX CHANGE 2]** Add a
   subprocess-level test that starts the dashboard on a throwaway port, calls
   `/api/shutdown`, verifies the response, and checks bounded process exit.
   Include a separate proxy/tunnel test design. Implement a fix only after a
   failure is reproduced, then fold it into the Phase 3 graceful-shutdown
   contract.
9. **Dashboard launch diagnostics. [CODEX CHANGE 1]** Verify the actual
   second-launch behavior on Windows. If the current port-bind error is not
   clear enough, improve the error message or launcher check; do not add a
   second PID-lock system unless it solves a demonstrated case.
10. **Reconcile documentation** (`README.md`, `RELEASE_NOTES.md`,
    `CHANGELOG.md`, `VERSION`) against actual routes/features, and produce a
    release checklist.

Do not start DSD-FME, GPS, multi-site, or native capture work until this
backlog is complete. Rdio Scanner integration can be investigated in
parallel only as a read-only design spike with no core pipeline coupling.

## 6. Proposed measurable targets

These are starting targets and should be adjusted using real deployment data:

- No silent call loss: every accepted file becomes complete, failed/retryable, quarantined, or explicitly discarded with a reason.
- Recovery: process restart preserves queue intent and produces no duplicate final call records.
- Health: a health-check poll interval of 30 seconds, so component failure surfaces in the UI within one poll cycle (define and document the actual poll interval when the health page is built — this is a target, not a promise about the current unbuilt system).
- Live freshness: expose median and p95 recording-to-transcript latency instead of promising an unmeasured number.
- Upgrade: every supported prior schema/config has an automated upgrade test.
- Backup: automated restore test verifies database integrity and essential configuration.
- Accessibility: no critical automated accessibility violations, plus manual keyboard/dialog testing.
- Security: no known high/critical dependency findings in a release without a documented exception.

## 7. Decisions needed from the owner

Claude Code should flag these rather than silently choosing them:

- Is the professional target a single workstation, a small on-premises team, or an internet-accessible multi-user service?
- Are recordings/transcripts operational convenience data, official records, or possible evidence?
- Which Windows versions must the first native-capture release support, followed by which Linux distributions and macOS versions?
- Which SDR device and radio protocol/system should define the first Windows native-capture proof of concept?
- What are the expected calls/day, concurrent users, audio retention period, and maximum database size?
- Is cloud connectivity acceptable for notifications, updates, maps, or backups, or must operation remain fully offline?
- Are police/public-safety deployments in scope, and if so, which security/compliance regimes actually apply?
- Should viewers be allowed to hear all audio and see personnel identities by default?
- Is zero-downtime capture during upgrades required?

## 8. Definition of a professional v3.0 candidate

A v3.0 candidate should not be defined primarily by new integrations. It should require:

- tested Monitoring Groups and legacy behavior;
- reproducible installation and production serving;
- versioned database/config migrations and rollback guidance;
- CI-backed tests on supported platforms;
- secure deployment defaults and documented remote access;
- system health, structured diagnostics, retry visibility, and low-disk handling;
- backup/restore and retention controls;
- operator-focused Live/History UX and accessibility review;
- audit history for material changes; and
- current administrator, operator, upgrade, and troubleshooting documentation.

## 9. Capability ideas — making RadioScribe more powerful

Everything above is about making the existing product dependable. This
section is different: net-new capability, grounded in the current code so
each idea is concrete enough to size rather than a generic wishlist.
Tiered by effort/leverage, most cheap and impactful first. None of this is
required for a v3.0 candidate (§8) — treat it as a separate backlog to draw
from once §5's first backlog is done, and re-check it against the owner
decisions in §7 before committing to any of the larger items.

### 9.1 Transcription accuracy — cheapest, highest leverage

- **Domain-vocabulary priming.** `transcribe()` at
  [radioscribe.py:78-84](radioscribe.py#L78-L84) passes only `beam_size` and
  `vad_filter` to `model.transcribe()` — faster-whisper's `initial_prompt`
  (and `hotwords`) go unused. Radio traffic is dense with 10-codes, unit
  call signs, and street names plain Whisper has never seen; priming
  decoding with a vocabulary list is a one-parameter change and is likely
  the single highest accuracy win available. Feed it per Monitoring Group
  (a fire channel and a police channel prime differently) rather than
  globally.
- **Capture and surface a per-call confidence score.** `transcribe()`
  currently discards each segment's `avg_logprob`/`no_speech_prob` and
  `info.language_probability`, keeping only the joined text. Persist an
  aggregate confidence with the call. Phase 4 already wants a
  "confidence/quality signal" in the UI (§3, P1 — Professional workflow)
  but nothing upstream currently produces one to bind it to.
  **[CODEX CHANGE 6]** Do not label this value "confidence" without
  calibration against representative radio recordings. `avg_logprob`,
  `no_speech_prob`, and language probability are useful quality signals but
  are not a trustworthy probability that the transcript is correct. Start
  with a neutral `quality: high/medium/review` indicator, retain the raw
  metrics for evaluation, and never hide a call solely because of the score.
- **Two-pass transcription.** A fast pass on ingest for the live feed, then
  a queued re-transcription with a larger model when the machine is idle,
  for calls kept in history. Only worth it if `small.en`/int8 accuracy is a
  known pain point in practice — verify before building it.
- **Audio preprocessing** (denoise/normalize) before transcription for
  weak-signal calls, if garbled calls are a common complaint.

### 9.2 Alerting — builds directly on notifier.py

- **Composable rules.** The match logic in
  [notifier.py:31-37](notifier.py#L31-L37) only matches by `"all"`,
  `"talkgroup"`, or `"keyword"` — mutually exclusive. Allowing them to
  combine (e.g. keyword X only on talkgroup Y) cuts alert noise without
  needing a full rule engine.
- **Fuzzy/phonetic keyword matching.** Keyword matching is exact substring
  today ([notifier.py:36](notifier.py#L36)) and will systematically miss
  keywords whenever Whisper mis-transcribes them ("structure fire" →
  "structura fire"), which is common on P25 audio. A basic fuzzy or
  phonetic (Soundex/Metaphone) match closes a real, measurable gap between
  what the alerting feature promises and what it actually catches.
  **[CODEX CHANGE 7]** Make fuzzy matching opt-in per rule, display why a
  notification matched, and provide an adjustable threshold plus test
  preview. False positives can create alert fatigue, while a permissive
  phonetic match on operational language can be worse than an exact miss.
  Never describe fuzzy alerts as guaranteed detection.
- **Digest notifications.** Bundle a busy period into one push ("14 calls on
  Fire Dispatch in the last hour") instead of one push per call — the
  practical failure mode of per-call alerting on a busy channel is that
  operators turn notifications off.

### 9.3 Search and analytics

- **Move transcript search off `LIKE`.** Search is a plain `LIKE` query
  today ([logstore.py:326](logstore.py#L326)); an SQLite FTS5 virtual table
  can add phrase search, prefix search, and relevance ranking and scale
  better than `LIKE '%...%'` as history grows. **[CODEX CHANGE 12]** This is
  not “free”: it requires a tested backfill, synchronization on inserts and
  transcript edits/deletes, migration/restore coverage, and verification
  that the packaged SQLite build includes FTS5.
- **Activity analytics.** Busiest talkgroups/times, alert-rule hit
  frequency, transcription failure rate over time — this mines data already
  being stored but never surfaced.
- **Manual incident grouping.** Let an operator pin a set of calls together
  as one incident for a shared timeline/notes view, instead of automatic
  inference — which Phase 4 already rules out as too risky to get wrong.
  This captures most of the value of "incidents" with none of the
  false-positive risk of guessing.

### 9.4 Integration

- **Generic outbound webhook**, alongside the existing ntfy/Telegram/email
  channels ([rsconfig.py:127-144](rsconfig.py#L127-L144) already has a
  clean per-channel config pattern to extend), so alerts can reach
  Discord/Slack/Matrix/a home-grown system without RadioScribe knowing
  about each one by name.
- **Read-only export/API surface** for pulling transcripts/calls into
  another tool programmatically, separate from the PDF/CSV exports meant
  for a human reader.

### 9.5 Bigger bets — size only after §5's backlog and the native-capture direction settle

- **True live-listen streaming** (hear a call as it happens, not after
  SDRTrunk finalizes the file). The current architecture is fundamentally
  file-based — `wait_for_stable_file` in `radioscribe.py` waits for a
  completed, no-longer-growing recording before touching it — so real
  streaming needs the capture layer to expose audio before a call closes.
  This is really a Phase 6 native-capture dependency, not a standalone
  feature; don't attempt it against SDRTrunk's file-drop model.
- **Speaker/voice clustering research spike** to assess whether voices can be
  grouped when radio IDs are unavailable. **[CODEX CHANGE 13]** Do not ship
  identity claims from voice clusters. Require representative accuracy and
  privacy evaluation, label clusters as uncertain, and keep this out of the
  committed roadmap unless a real workflow justifies it.
- **Natural-language querying over transcript history** ("what happened on
  Fire Dispatch in the last 30 minutes"). Worth a design spike once FTS5
  search (§9.3) exists as a foundation to query against — not before.
  **[CODEX CHANGE 8]** Preserve offline-first behavior: any natural-language
  layer must be optional, identify whether processing is local or remote,
  require explicit consent before sending transcripts off-device, cite the
  exact calls used in its answer, and state that summaries may be wrong.

**Sequencing note:** vocabulary priming and composable alert-rule design are
comparatively small, but they still require tests and configuration
validation. Everything else in this section should wait until the relevant
foundation in §5 is done. **[CODEX CHANGE 14]** This wording replaces the
earlier unsupported suggestion that a duplicate dashboard run is a confirmed
corruption mechanism; migration and retention behavior remain the demonstrated
data-loss-sensitive concerns.

### 9.6 End-user capability additions — Codex review

The items below are **[CODEX ADDITION 9]**. They fill practical workflow gaps
that are more valuable to most users than adding another integration.

- **Guided first-run setup and preflight.** Walk the user through recordings
  folder, capture plugin, SDRTrunk alias file, model availability, storage,
  authentication/network exposure, and a test recording. Finish with a clear
  ready/not-ready report. This turns installation errors into guided fixes
  instead of log-file troubleshooting.
- **Audio review controls.** Add play/pause, 5-second skip, playback speed,
  download permission, and clear missing/deleted-audio states. Later, optional
  word timestamps can synchronize transcript selection with playback, but
  only after measuring their CPU/storage cost.
- **Bookmarks, tags, and follow-up state.** Let an operator mark a call,
  assign simple tags, add a note, and set `needs review`/`reviewed`. Saved
  filters such as “bookmarked fire calls today” provide immediate value and
  form the safe foundation for manual incident grouping.
- **Saved views and watchlists. [CLAUDE AMENDMENT 2]** This is the same
  capability as Phase 4's "saved searches" deliverable (§4) and the
  saved-filters gap already listed under §3, P1 — Professional workflow;
  build it there, not as a separate item. The detail worth keeping from
  this entry: persist channel, talkgroup, radio/person, keyword, date
  range, sort, and review-state filters per user, and allow one saved view
  to be a user's personal Live/History default without changing global
  configuration.
- **Correction dictionary with feedback.** When an editor repeatedly changes
  the same phrase, offer—not automatically apply—a domain vocabulary entry.
  Feed approved terms into `initial_prompt`/`hotwords` per Monitoring Group.
  Keep original and corrected transcripts so improvements can be measured.
- **Notification control and accountability.** Add quiet hours, cooldowns,
  per-rule destinations, deduplication, test-preview, and a delivery log.
  For important rules, optional acknowledge/escalate behavior is more useful
  than simply sending additional messages.
- **One-click backup and support bundle. [CLAUDE AMENDMENT 1]** This is the
  same capability as Phase 3's "verified backup/restore" and "redacted
  diagnostic bundle" deliverables (§4); build it there, not as a
  separate item. The detail worth keeping from this entry: whatever Phase 3
  builds should be a single button for an administrator, a visible save
  location, and restore instructions — not just a script or endpoint. Never
  include audio, transcripts, personnel data, or secrets in diagnostics by
  default.
- **Safe update experience.** Show current/available version, release notes,
  compatibility checks, backup status, and whether watcher downtime is
  required. Do not implement unattended self-update until rollback is proven.

### 9.7 Operational intelligence additions — Codex review

These are **[CODEX ADDITION 10]** and should follow the end-user basics:

- **Radio/unit activity timeline.** Show the calls associated with a radio ID
  or assigned person across channels and time, with permissions protecting
  personnel identity. This uses existing metadata and helps supervisors
  reconstruct activity without speculative AI.
- **Channel workload and latency dashboard.** Display calls/hour, queue age,
  transcription latency, failure rate, and audio retention by channel. This
  makes Monitoring Groups tunable using evidence rather than guesswork.
- **Review queue.** Combine failed transcription, low-quality signals,
  operator flags, and unreviewed priority alerts into a single actionable
  list. Quality signals prioritize human review; they do not delete or
  suppress records.
- **Portable incident package.** Export a manually selected incident with a
  manifest, call metadata, transcripts, notes, permitted audio, timestamps,
  and integrity hashes. Label machine output versus human edits clearly. This
  is a convenience export, not an evidentiary-compliance claim.
- **Documented read-only API with scoped tokens.** Use pagination, stable
  schemas, rate limits, revocation, and per-token permissions. Do not expose
  the existing browser session API as the integration contract.

### 9.8 Capability priority after the hardening backlog — Codex review

**[CODEX ADDITION 15]** Recommended order based on end-user value, risk, and
fit with the current architecture:

| Order | Capability | Why it belongs here |
|---:|---|---|
| 1 | Guided setup/preflight | Removes the largest barrier for a new user and reduces support work. |
| 2 | Vocabulary priming and correction dictionary | Improves the core product—transcript usefulness—with modest architectural change. |
| 3 | Audio review controls, bookmarks, tags, and review state | Makes daily monitoring and correction substantially faster. |
| 4 | Composable notifications with preview, cooldown, and delivery log | Produces more useful alerts while controlling noise and false matches. |
| 5 | FTS5 search, saved views, and manual incident grouping | Makes growing archives usable without speculative automation. |
| 6 | Health/workload dashboard and one-click backup | Gives administrators confidence and measurable performance. |
| 7 | Webhooks and a scoped read-only API | Enables integrations after permissions and schemas are stable. |
| 8 | Windows-native SDR capture proof of concept | Advances the owner's long-term goal after the existing product is safe to extend. |
| 9 | Optional local natural-language summaries/querying | Useful only after reliable search, citations, privacy controls, and evaluation exist. |

**[CLAUDE AMENDMENT 3]** Ranking #1 assumes there's a new-user audience to
remove a barrier for, which is exactly the "single workstation vs. small
team vs. internet-accessible service" question still open in §7 — the same
question already gating Phases 2 and 5 elsewhere in this document. If §7
confirms the audience stays the current owner, swap the order: vocabulary
priming and the correction dictionary become #1, since they improve every
call for the user who already exists today, and guided setup drops lower
(still useful, just not urgent for an installation that's already running).
Don't build the setup wizard before that §7 answer is in.

The first native-capture user experience should include device discovery,
signal/tuner diagnostics, a supported-hardware check, guided system/channel
configuration, and an immediate fallback to SDRTrunk. Native capture is not
complete merely when it can decode a test call; an end user must be able to
configure, diagnose, update, and recover it without developer tools.
