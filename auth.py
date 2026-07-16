"""Optional login system for the dashboard -- off by default (config.yaml's
`auth.enabled: false`), for LAN-only single-user setups that don't want a
login wall. When enabled, every route requires an account; a `role` of
"editor" additionally unlocks mutating/administrative actions, while
"viewer" can only look.

Deliberately small: two roles, no separate permissions table, accounts
stored in a flat JSON file rather than the per-session SQLite database
(an account isn't tied to which scanner session you're viewing). Password
hashing and the session cookie itself lean entirely on Flask/Werkzeug,
already a dependency -- no new package.
"""

import functools
import json
import secrets
import time
from pathlib import Path

from flask import jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

_RATE_LIMIT_WINDOW_SECONDS = 900  # 15 minutes
_RATE_LIMIT_MAX_ATTEMPTS = 5

_login_attempts: dict[str, list[float]] = {}


def _users_path(app_root: Path) -> Path:
    return app_root / "users.json"


def _secret_key_path(app_root: Path) -> Path:
    return app_root / "secret_key"


def get_or_create_secret_key(app_root: Path) -> str:
    """Persists a random Flask session-signing key so restarting the
    dashboard doesn't invalidate everyone's login. Generated once, gitignored
    like config.yaml/users.json."""
    path = _secret_key_path(app_root)
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    path.write_text(key, encoding="utf-8")
    return key


def load_users(app_root: Path) -> list[dict]:
    path = _users_path(app_root)
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def save_users(app_root: Path, users: list[dict]) -> None:
    _users_path(app_root).write_text(json.dumps(users, indent=2), encoding="utf-8")


def find_user(app_root: Path, username: str) -> dict | None:
    username = username.strip().lower()
    for user in load_users(app_root):
        if user["username"] == username:
            return user
    return None


def create_user(app_root: Path, username: str, password: str, role: str) -> None:
    if role not in ("viewer", "editor"):
        raise ValueError(f"Invalid role: {role!r}")
    username = username.strip().lower()
    users = load_users(app_root)
    if any(u["username"] == username for u in users):
        raise ValueError(f"User {username!r} already exists")
    users.append({
        "username": username,
        "password_hash": generate_password_hash(password),
        "role": role,
    })
    save_users(app_root, users)


def delete_user(app_root: Path, username: str) -> bool:
    username = username.strip().lower()
    users = load_users(app_root)
    remaining = [u for u in users if u["username"] != username]
    if len(remaining) == len(users):
        return False
    save_users(app_root, remaining)
    return True


def set_password(app_root: Path, username: str, new_password: str) -> bool:
    username = username.strip().lower()
    users = load_users(app_root)
    for user in users:
        if user["username"] == username:
            user["password_hash"] = generate_password_hash(new_password)
            save_users(app_root, users)
            return True
    return False


def verify_login(app_root: Path, username: str, password: str) -> dict | None:
    user = find_user(app_root, username)
    if user and check_password_hash(user["password_hash"], password):
        return user
    return None


def is_rate_limited(ip: str) -> bool:
    attempts = _login_attempts.get(ip, [])
    cutoff = time.time() - _RATE_LIMIT_WINDOW_SECONDS
    attempts = [t for t in attempts if t > cutoff]
    _login_attempts[ip] = attempts
    return len(attempts) >= _RATE_LIMIT_MAX_ATTEMPTS


def record_login_failure(ip: str) -> None:
    _login_attempts.setdefault(ip, []).append(time.time())


def clear_login_failures(ip: str) -> None:
    _login_attempts.pop(ip, None)


def generate_csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


def csrf_valid() -> bool:
    submitted = (
        request.headers.get("X-CSRF-Token")
        or request.form.get("csrf_token")
        or (request.get_json(silent=True) or {}).get("csrf_token")
    )
    return bool(submitted) and secrets.compare_digest(submitted, session.get("csrf_token", ""))


def require_role(role: str):
    """Route decorator enforcing an elevated role (only "editor" is used
    today) on top of the blanket "must be logged in" gate already applied
    globally by webapp.py's before_request hook. A complete no-op when
    `auth.enabled` is false (the default) -- reads that flag at request time,
    not decoration time, so toggling it in Preferences takes effect without
    restarting the process."""
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            from flask import current_app
            if not current_app.config["RS_CONFIG"].get("auth", {}).get("enabled", False):
                return view(*args, **kwargs)

            if session.get("role") != role:
                if request.path.startswith("/api/"):
                    return jsonify(error="This action requires an editor account"), 403
                return redirect(url_for("live"))

            return view(*args, **kwargs)
        return wrapped
    return decorator
