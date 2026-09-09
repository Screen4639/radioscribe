# Phase 2 acceptance — universal baseline

Implemented without assuming an internet-facing or evidentiary deployment:

- Waitress production server on Windows and a loopback-safe example configuration.
- Explicit trusted-proxy hop configuration, disabled by default.
- High-visibility startup warning for non-loopback binding without authentication.
- Eight-hour cookie lifetime, secure-cookie behavior derived only from trusted request metadata, and active-session invalidation after account security changes.
- CSP, clickjacking, content-sniffing, referrer, permissions, HSTS-on-HTTPS, and 1 MiB request-body controls.
- Environment references for the Flask, Telegram, and SMTP secrets; secret Preferences fields never echo stored values.
- Threat model, deployment checklist, rotation guide, and private-reporting direction in `SECURITY.md`.
- Route/security regression tests and the existing dependency/security CI checks.

Expanded TLS operations, durable distributed rate limiting/audit storage, and compliance controls remain gated on the Section 7 owner decisions in `PROFESSIONALIZATION_PLAN.md`. They are explicitly outside this acceptance slice.

Verification: `python -m pytest`, `python -m ruff check .`, `python -m mypy`, and `python -m build`.
