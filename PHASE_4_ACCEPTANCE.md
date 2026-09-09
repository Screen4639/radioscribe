# Phase 4 acceptance — operator-grade UX

Implemented:

- Operations, Review, and Administration navigation groups.
- Live connection status, explicit pause/catch-up, new-call count, newest-first/newest-last modes, and keyboard shortcuts (`P`/Space pause, `S` sort, `L` jump to live edge).
- Persistent per-browser operator preferences for sort, audio, and channel filtering.
- A consistent call row across Live and History with source, transcription state, radio/person, audio, notes, location, and edited status.
- A History review workspace with URL-backed date/time ranges, talkgroup, transcript, person, channel, state, and sort filters.
- Per-user saved searches, result counts, page/bulk selection, and filtered or selected PDF, CSV, and JSON exports.
- Visible keyboard focus, semantic labels, polite live announcements, reduced-motion support, and text alongside status colors.
- An accessible, focus-trapped destructive-action dialog for clearing history that states its full scope and recovery consequence.
- Responsive desktop and phone layouts using the existing compact design tokens.

Deliberately deferred:

- Incident/collection grouping. The roadmap requires a validated operator workflow before implementing it.
- A formal third-party WCAG 2.2 AA audit. The implementation includes the roadmap's concrete accessibility mechanics, but formal certification requires an audit with representative users and assistive technology.
- Server-roaming saved searches. Searches are namespaced by signed-in username and persist in that browser; cross-device roaming would require a new storage and lifecycle policy.

Verification: `python -m pytest`, `python -m ruff check .`, `python -m mypy`, `node --check static/app.js`, and `python -m build`.
