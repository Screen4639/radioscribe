# Phase 1 acceptance — engineering foundation

Implemented on 2026-08-26 for the unreleased post-2.8.0 work.

## Delivered

- Pinned runtime and development dependencies, package metadata, coverage
  threshold, and standard pytest/Ruff/mypy/build commands in `pyproject.toml`.
- Windows and Linux CI across Python 3.10 and 3.13 for tests, coverage,
  compile checks, lint/format, focused static typing, package builds,
  dependency audit, Bandit, and Gitleaks.
- Ordered SQLite schema migrations through schema version 2. Upgrades are
  backed up first, execute in one transaction, reject future schemas, and
  preserve the prior database when a migration fails.
- Configuration schema version 1, human-readable validation, rejection of
  future config formats, and atomic versioned saves.
- Automated coverage for config, parsing/channel resolution, persistence and
  upgrade/rollback, auth/role/CSRF rules, routes, queue transitions, restart
  recovery, and Flask session isolation.
- A release checklist and explicit platform/dependency support matrix.

## Verification

The local acceptance run uses only temporary configs and SQLite databases; it
does not open or modify the operator's live `config.yaml`, data, recordings,
users, or sessions.

- `python -m pytest --cov`: 62 tests; minimum coverage 35%.
- `python -m ruff check .`
- `python -m ruff format --check channels.py configedit.py logstore.py rsconfig.py`
- `python -m mypy`
- `python -m compileall -q .`
- `python -m build`

Dependency audit, Bandit, Gitleaks, and the second OS/Python combinations are
release gates in CI because those checks depend on the clean CI environment.
