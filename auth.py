"""Optional login system for the dashboard -- off by default (config.yaml's
`auth.enabled: false`), for LAN-only single-user setups that don't want a
login wall. When enabled, every route requires an account; a `role` of
"editor" additionally unlocks mutating/administrative actions, "admin" is
an editor plus the ability to change any account's role, while "viewer"
can only look.

Deliberately small: three roles ranked by ROLE_RANK below, no separate
permissions table, accounts stored in a flat JSON file rather than the
per-session SQLite database (an account isn't tied to which scanner
session you're viewing). Password hashing and the session cookie itself
lean entirely on Flask/Werkzeug, already a dependency -- no new package.
"""

import functools
import json
import os
import secrets
import threading
import time
from pathlib import Path

from flask import jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

ROLE_RANK = {"viewer": 0, "editor": 1, "admin": 2}

_RATE_LIMIT_WINDOW_SECONDS = 900  # 15 minutes, applies to both login buckets below

# Login lockout is primarily per-*device* (a random cookie each browser carries),
# so one person fat-fingering their password only locks their own browser -- not
# everyone else sharing the same office IP behind NAT. A much looser per-IP
# backstop still sits underneath it: a determined attacker can rotate/clear the
# device cookie freely, so without the IP cap the device budget would be trivial
# to bypass for brute-force. The IP ceiling is set high enough that a whole team
# on one connection won't trip it from honest typos, but a bot hammering logins
# from a single address still gets stopped.
_DEVICE_MAX_ATTEMPTS = 5
_IP_MAX_ATTEMPTS = 30

_REGISTER_RATE_LIMIT_WINDOW_SECONDS = 3600  # 1 hour
_REGISTER_RATE_LIMIT_MAX_ATTEMPTS = 3

_device_attempts: dict[str, list[float]] = {}
_ip_attempts: dict[str, list[float]] = {}
_register_attempts: dict[str, list[float]] = {}

# users.json is a flat file with an unlocked read-modify-write today, which
# was fine when only editors touched it sequentially via Preferences. A
# public /register route makes concurrent writes a real (if small) risk
# under webapp.py's threaded=True -- this lock serializes every write.
_users_lock = threading.Lock()


class AccountPending(Exception):
    """Raised by verify_login for a disabled (not-yet-approved) account --
    raised before any password check happens at all, so a pending account
    never reveals whether the submitted password was correct."""


def _users_path(app_root: Path) -> Path:
    return app_root / "users.json"


def _secret_key_path(app_root: Path) -> Path:
    return app_root / "secret_key"


def get_or_create_secret_key(app_root: Path) -> str:
    """Persists a random Flask session-signing key so restarting the
    dashboard doesn't invalidate everyone's login. Generated once, gitignored
    like config.yaml/users.json."""
    env_key = os.environ.get("RADIOSCRIBE_SECRET_KEY")
    if env_key:
        if len(env_key) < 32:
            raise ValueError("RADIOSCRIBE_SECRET_KEY must contain at least 32 characters")
        return env_key
    path = _secret_key_path(app_root)
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    path.write_text(key, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key


def load_users(app_root: Path) -> list[dict]:
    path = _users_path(app_root)
    if not path.exists():
        return []
    try:
        users = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    for user in users:
        user.setdefault("enabled", True)  # accounts created before this field existed are still active
        user.setdefault("can_view_personnel", False)  # per-account grant, independent of role -- see set_personnel_access
        user.setdefault("session_version", 1)
    return users


def save_users(app_root: Path, users: list[dict]) -> None:
    path = _users_path(app_root)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(users, indent=2), encoding="utf-8")
    try:
        temporary.chmod(0o600)
    except OSError:
        pass
    temporary.replace(path)


def find_user(app_root: Path, username: str) -> dict | None:
    username = username.strip().lower()
    for user in load_users(app_root):
        if user["username"] == username:
            return user
    return None


def create_user(app_root: Path, username: str, password: str, role: str, enabled: bool = True) -> None:
    if role not in ROLE_RANK:
        raise ValueError(f"Invalid role: {role!r}")
    username = username.strip().lower()
    with _users_lock:
        users = load_users(app_root)
        if any(u["username"] == username for u in users):
            raise ValueError(f"User {username!r} already exists")
        users.append({
            "username": username,
            "password_hash": generate_password_hash(password),
            "role": role,
            "enabled": enabled,
            "session_version": 1,
        })
        save_users(app_root, users)


def register_user(app_root: Path, username: str, password: str) -> None:
    """Self-service registration -- always role="viewer" (only an existing
    editor can promote someone, via delete+recreate through create_user) and
    always created disabled, revealing and granting nothing until an editor
    approves it from Preferences."""
    create_user(app_root, username, password, role="viewer", enabled=False)


def approve_user(app_root: Path, username: str) -> bool:
    username = username.strip().lower()
    with _users_lock:
        users = load_users(app_root)
        for user in users:
            if user["username"] == username:
                user["enabled"] = True
                user["session_version"] = int(user.get("session_version", 1)) + 1
                save_users(app_root, users)
                return True
        return False


def delete_user(app_root: Path, username: str) -> bool:
    username = username.strip().lower()
    with _users_lock:
        users = load_users(app_root)
        remaining = [u for u in users if u["username"] != username]
        if len(remaining) == len(users):
            return False
        save_users(app_root, remaining)
        return True


def set_password(app_root: Path, username: str, new_password: str) -> bool:
    username = username.strip().lower()
    with _users_lock:
        users = load_users(app_root)
        for user in users:
            if user["username"] == username:
                user["password_hash"] = generate_password_hash(new_password)
                user["session_version"] = int(user.get("session_version", 1)) + 1
                save_users(app_root, users)
                return True
        return False


def set_user_role(app_root: Path, username: str, new_role: str) -> bool:
    """Changes an existing account's role. Callers (webapp.py) are
    responsible for business-rule guards like not stranding the system
    without an editor-or-above account left -- this just persists the
    change, matching set_password's shape."""
    if new_role not in ROLE_RANK:
        raise ValueError(f"Invalid role: {new_role!r}")
    username = username.strip().lower()
    with _users_lock:
        users = load_users(app_root)
        for user in users:
            if user["username"] == username:
                user["role"] = new_role
                user["session_version"] = int(user.get("session_version", 1)) + 1
                save_users(app_root, users)
                return True
        return False


def set_personnel_access(app_root: Path, username: str, allowed: bool) -> bool:
    """Grants (or revokes) a viewer's individual access to the Personnel page --
    independent of role, so an editor can hand this to one specific viewer
    without promoting them. Same shape as set_user_role/set_password."""
    username = username.strip().lower()
    with _users_lock:
        users = load_users(app_root)
        for user in users:
            if user["username"] == username:
                user["can_view_personnel"] = bool(allowed)
                user["session_version"] = int(user.get("session_version", 1)) + 1
                save_users(app_root, users)
                return True
        return False


def verify_login(app_root: Path, username: str, password: str) -> dict | None:
    """Returns the user dict on success, None on no-such-user/wrong-password.
    Raises AccountPending for a disabled account -- checked before any
    password comparison happens, so a pending account never leaks whether
    the submitted password was actually correct."""
    user = find_user(app_root, username)
    if not user:
        return None
    if not user.get("enabled", True):
        raise AccountPending()
    if check_password_hash(user["password_hash"], password):
        return user
    return None


def _recent_attempts(bucket: dict[str, list[float]], key: str) -> list[float]:
    """Return (and prune to) the attempts for `key` still inside the window."""
    cutoff = time.time() - _RATE_LIMIT_WINDOW_SECONDS
    attempts = [t for t in bucket.get(key, []) if t > cutoff]
    bucket[key] = attempts
    return attempts


def is_login_blocked(device_id: str, ip: str) -> bool:
    """Blocked if this browser has burned its own budget, OR the whole IP has
    hit the (much higher) backstop -- see the constants above for the why."""
    device_hits = len(_recent_attempts(_device_attempts, device_id))
    ip_hits = len(_recent_attempts(_ip_attempts, ip))
    return device_hits >= _DEVICE_MAX_ATTEMPTS or ip_hits >= _IP_MAX_ATTEMPTS


def record_login_failure(device_id: str, ip: str) -> None:
    now = time.time()
    _device_attempts.setdefault(device_id, []).append(now)
    _ip_attempts.setdefault(ip, []).append(now)


def clear_login_failures(device_id: str) -> None:
    """On a successful login, forgive this browser's failures. The IP backstop
    is intentionally left to decay on its own so one correct guess can't reset
    the ceiling protecting every other account reachable from that address."""
    _device_attempts.pop(device_id, None)


def is_registration_rate_limited(ip: str) -> bool:
    """Separate bucket from login -- counts every registration *attempt*
    (not just failures), since the concern here is unbounded users.json
    growth / a spam-filled pending-approval list, not password brute-force."""
    attempts = _register_attempts.get(ip, [])
    cutoff = time.time() - _REGISTER_RATE_LIMIT_WINDOW_SECONDS
    attempts = [t for t in attempts if t > cutoff]
    _register_attempts[ip] = attempts
    return len(attempts) >= _REGISTER_RATE_LIMIT_MAX_ATTEMPTS


def record_registration_attempt(ip: str) -> None:
    _register_attempts.setdefault(ip, []).append(time.time())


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
    """Route decorator enforcing a minimum role rank (see ROLE_RANK) on top
    of the blanket "must be logged in" gate already applied globally by
    webapp.py's before_request hook -- a session ranked at or above the
    required role passes, so e.g. an admin transparently satisfies every
    require_role("editor") gate too. A complete no-op when `auth.enabled`
    is false (the default) -- reads that flag at request time, not
    decoration time, so toggling it in Preferences takes effect without
    restarting the process."""
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            from flask import current_app
            if not current_app.config["RS_CONFIG"].get("auth", {}).get("enabled", False):
                return view(*args, **kwargs)

            if ROLE_RANK.get(session.get("role"), -1) < ROLE_RANK[role]:
                if request.path.startswith("/api/"):
                    return jsonify(error=f"This action requires a {role} account"), 403
                return redirect(url_for("live"))

            return view(*args, **kwargs)
        return wrapped
    return decorator


def require_personnel_view():
    """Gate for *viewing* the Personnel page/roster: passes for editor+ as
    usual, or for any account individually granted can_view_personnel (set
    from Preferences by an editor/admin) -- independent of role rank. Grants
    only visibility; see require_radio_edit for the separate, narrower gate
    on actually linking a radio to a person."""
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            from flask import current_app
            if not current_app.config["RS_CONFIG"].get("auth", {}).get("enabled", False):
                return view(*args, **kwargs)

            rank = ROLE_RANK.get(session.get("role"), -1)
            if rank >= ROLE_RANK["editor"] or session.get("personnel_access"):
                return view(*args, **kwargs)

            if request.path.startswith("/api/"):
                return jsonify(error="You don't have access to personnel info"), 403
            return redirect(url_for("live"))
        return wrapped
    return decorator


def require_radio_edit():
    """Gate for the *linking* actions (assign/return/reassign a radio) --
    never roster administration (adding/removing a person or a radio, which
    stays behind require_role("editor") unconditionally). Passes for editor+
    as usual; otherwise only when features.viewers_can_edit_radios is on AND
    this account was individually granted can_view_personnel -- a viewer
    can't be given radio-linking without also being able to see the roster."""
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            from flask import current_app
            cfg = current_app.config["RS_CONFIG"]
            if not cfg.get("auth", {}).get("enabled", False):
                return view(*args, **kwargs)

            rank = ROLE_RANK.get(session.get("role"), -1)
            if rank >= ROLE_RANK["editor"]:
                return view(*args, **kwargs)

            viewers_can_edit = bool(cfg.get("features", {}).get("viewers_can_edit_radios", False))
            if viewers_can_edit and session.get("personnel_access"):
                return view(*args, **kwargs)

            if request.path.startswith("/api/"):
                return jsonify(error="This action requires an editor account"), 403
            return redirect(url_for("live"))
        return wrapped
    return decorator
