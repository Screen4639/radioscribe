# Claude Code Review Brief: RadioScribe Professionalization

Use this file as the prompt for Claude Code while its working directory is the RadioScribe repository root.

## Assignment

Perform a **read-only independent review** of this repository and return a revised, implementation-ready professionalization plan. Do not edit source files, discard changes, create commits, or implement features in this pass.

Start by reading:

1. `PROFESSIONALIZATION_PLAN.md`
2. `README.md`, especially the Roadmap
3. `RELEASE_NOTES.md`
4. `CHANGELOG.md`
5. `git status --short` and `git diff` (the working tree contains important in-progress work)
6. The application code, templates, static assets, configuration example, launch scripts, and service files

The current plan was prepared after a repository audit, but it is a proposal—not ground truth. Challenge it with direct code evidence.

The owner has made one product decision that should be treated as fixed for planning: native capture that does not require SDRTrunk should be developed **Windows first, Linux second, and macOS third**. SDRTrunk compatibility must remain available during the transition. Challenge feasibility and sequencing details, but do not replace this order with a Linux-first strategy.

## Required review areas

- Product positioning and the meaning of “professional” for this application
- Current architecture and process boundaries
- Correctness and data-loss risks, especially the uncommitted Monitoring Groups/priority queue work
- Database migration and concurrency behavior
- Configuration validation, mutation, compatibility, and secret handling
- Authentication, authorization, CSRF, sessions, rate limiting, proxy trust, filesystem access, and audio access
- Production deployment on Windows and Linux
- Capture/transcription lifecycle, recovery, retries, shutdown, and duplicate handling
- Observability, health, support diagnostics, backup/restore, retention, and low-disk behavior
- Operator/supervisor/admin workflows, information architecture, accessibility, and mobile behavior
- Test strategy, CI, packaging, dependency reproducibility, upgrades, and release process
- Plugin boundaries and the existing roadmap items
- A Windows-first cross-platform native-capture architecture that can eventually replace the SDRTrunk requirement, followed by Linux and macOS ports
- Documentation accuracy versus current code

## Commands and evidence

You may run safe, read-only checks and test/compile commands. Do not assume the working tree is clean. Do not reset, checkout, stash, format, or rewrite anything. Clearly separate:

- confirmed findings with file and line references;
- reasonable inferences;
- unanswered product questions;
- suggestions that depend on deployment scale or compliance needs.

Avoid generic advice. Tie each recommendation to a concrete failure mode, operator need, or maintainability constraint in this repository.

## Response format

Return one report in Markdown with these exact sections:

### 1. Executive verdict

State the top five changes needed to make RadioScribe professionally supportable and whether the proposed phase ordering is correct.

### 2. Existing plans found

List every roadmap/plan source in the workspace and note contradictions, stale statements, or overlap.

### 3. Evidence-backed findings

Use a table with: severity (`P0`–`P3`), area, finding, evidence (`path:line`), consequence, and recommendation. Include positive findings worth preserving.

### 4. Critique of `PROFESSIONALIZATION_PLAN.md`

List what you agree with, what you would change, what is missing, what is premature, and which claims are unsupported.

### 5. Revised phased plan

For each phase provide objective, exact deliverables, dependencies, likely files/modules, verification method, exit criteria, and effort size (`S`, `M`, `L`, or `XL`). Keep phases small enough to review and release independently.

### 6. First three implementation slices

Define the first three pull-request-sized slices. For each include files likely touched, tests added, migration/compatibility concerns, risks, and a precise definition of done. Preserve and account for the current uncommitted changes.

### 7. Test matrix

Cover unit, integration, end-to-end, migration, security, recovery/fault injection, performance/soak, accessibility, and Windows/Linux checks. Identify the minimum merge gate versus nightly/release-only tests.

### 8. Decisions required from the owner

Ask only questions whose answers materially change architecture, security, data handling, or scope. Recommend a default for each question and explain the tradeoff.

### 9. Plan for Codex hand-back

End with a compact block titled `CODEX_HANDOFF` containing:

- `verdict`
- `top_priorities`
- `plan_changes`
- `first_slice`
- `owner_decisions`
- `files_to_read_first`
- `commands_to_verify`

This block should be concise enough to paste back into Codex unchanged.

## Review constraints

- Do not suggest a framework rewrite without evidence that incremental separation is insufficient.
- Do not label the product compliant with CJIS, HIPAA, evidentiary, or life-safety standards.
- Do not prioritize new integrations ahead of correctness, tests, migrations, secure deployment, health, and recovery.
- Preserve offline-first operation as the default unless repository evidence or an owner decision says otherwise.
- Preserve the owner-decided native-capture platform order: Windows, then Linux, then macOS.
- Keep SDRTrunk as a supported transitional/fallback integration until native capture reaches measured parity for each declared hardware/protocol combination.
- Treat recordings, transcripts, radio/personnel identities, configuration credentials, and exports as sensitive.
- Treat audio deletion/retention rules and database migrations as data-loss-sensitive changes.
