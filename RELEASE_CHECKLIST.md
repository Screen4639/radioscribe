# Release checklist

## Build and verification

- [ ] Start from a clean clone and a supported Python version.
- [ ] Install with `python -m pip install -e ".[dev]"`.
- [ ] Run `python -m pytest --cov`, compileall, Ruff, mypy, Bandit, and pip-audit.
- [ ] Build with `python -m build`; install the wheel in a clean virtual environment and import the application modules.
- [ ] Confirm Windows and Linux CI, including the Gitleaks job, is green.
- [ ] Upgrade copies of every supported database and config fixture; verify the pre-migration backup restores cleanly.

## Product acceptance

- [ ] Run the Phase 0 legacy and Monitoring Groups decision table.
- [ ] Smoke-test login/logout, each role, CSRF rejection, audio containment, Live, History, Preferences, and shutdown.
- [ ] Run an operator acceptance sample against the supported SDRTrunk output and Whisper model.
- [ ] Confirm `VERSION`, `pyproject.toml`, README, CHANGELOG, and release notes agree.
- [ ] Review dependency/security findings; document any accepted exception.

## Recovery and handoff

- [ ] Back up the production config, SQLite database (using SQLite backup semantics), user/session files, and logs.
- [ ] Record the previous artifact and rollback steps before deployment.
- [ ] Verify the upgraded database with `PRAGMA integrity_check` and retain the automatic pre-migration backup.
- [ ] Publish known limitations and the support matrix with the release.
