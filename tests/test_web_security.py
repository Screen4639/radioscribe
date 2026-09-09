import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

import logstore
import auth
import webapp


class WebSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        cfg = yaml.safe_load((Path(__file__).parents[1] / "config.example.yaml").read_text(encoding="utf-8"))
        cfg["paths"]["recordings_dir"] = str(self.root / "recordings")
        cfg["paths"]["logs_dir"] = str(self.root / "logs")
        cfg["paths"]["db_path"] = str(self.root / "calls.db")
        cfg["paths"]["whisper_model_dir"] = str(self.root / "models")
        cfg["capture"]["auto_launch"] = False
        cfg["auth"]["enabled"] = True
        cfg["features"]["audio_output_enabled"] = False
        self.config_path = self.root / "config.yaml"
        self.config_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        self.app = webapp.create_app(str(self.config_path))
        self.app.config.update(TESTING=True)
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def login_session(self, role="editor", personnel_access=False):
        with self.client.session_transaction() as session:
            session["user"] = role
            session["role"] = role
            session["personnel_access"] = personnel_access
            session["csrf_token"] = "known-token"

    @staticmethod
    def route_path(rule):
        values = {
            "call_id": 1, "username": "fixture-user", "session_id": "fixture-session",
            "person_id": "fixture-person", "radio_id": "fixture-radio",
        }
        return rule.build(values, append_unknown=False)[1]

    def test_every_private_route_requires_login(self):
        public = {"login_page", "register_page", "static", "service_worker", "health_live"}
        for rule in self.app.url_map.iter_rules():
            if rule.endpoint in public:
                continue
            method = "GET" if "GET" in rule.methods else sorted(rule.methods - {"HEAD", "OPTIONS"})[0]
            response = self.client.open(self.route_path(rule), method=method)
            with self.subTest(endpoint=rule.endpoint, method=method):
                if method in {"POST", "PUT", "PATCH", "DELETE"}:
                    # CSRF is intentionally checked before authentication so
                    # unauthenticated state-changing probes reveal nothing.
                    self.assertEqual(403, response.status_code)
                elif self.route_path(rule).startswith("/api/"):
                    self.assertEqual(401, response.status_code)
                else:
                    self.assertEqual(302, response.status_code)

    def test_security_headers_are_present(self):
        response = self.client.get("/login")
        self.assertEqual("DENY", response.headers["X-Frame-Options"])
        self.assertEqual("nosniff", response.headers["X-Content-Type-Options"])
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        self.assertEqual("same-origin", response.headers["Referrer-Policy"])

    def test_untrusted_forwarded_proto_does_not_mark_request_secure(self):
        response = self.client.get("/login", headers={"X-Forwarded-Proto": "https"})
        self.assertNotIn("Strict-Transport-Security", response.headers)

    def test_cookie_secure_flag_is_not_racy_across_requests(self):
        """Regression: Flask's default session interface decides the Secure
        flag purely from the shared app.config["SESSION_COOKIE_SECURE"]
        value. Deciding that value by assigning it in before_request (the
        old approach) is a data race under Waitress's multiple worker
        threads -- a plain-HTTP request in one thread and an HTTPS request in
        another can interleave their assignment/read of that single
        app-wide flag, so either request's cookie can end up with the
        other's Secure flag. The fix reads request.is_secure directly in a
        custom session interface instead, which is race-free because
        `request` is a context-local proxy resolved per request thread."""
        with self.app.test_request_context("/", base_url="http://localhost"):
            self.app.config["SESSION_COOKIE_SECURE"] = True  # stale value from a concurrent HTTPS request
            self.assertFalse(self.app.session_interface.get_cookie_secure(self.app))

    def test_account_change_invalidates_active_session(self):
        auth.create_user(self.root, "alice", "long-enough-password", "editor")
        user = auth.find_user(self.root, "alice")
        with self.client.session_transaction() as session:
            session["user"] = "alice"
            session["role"] = "editor"
            session["account_version"] = user["session_version"]
        auth.set_user_role(self.root, "alice", "viewer")
        response = self.client.get("/api/accounts")
        self.assertEqual(401, response.status_code)
        self.assertIn("Session expired", response.get_json()["error"])

    def test_every_mutating_route_rejects_missing_and_invalid_csrf(self):
        for rule in self.app.url_map.iter_rules():
            for method in sorted(rule.methods & {"POST", "PUT", "PATCH", "DELETE"}):
                path = self.route_path(rule)
                for headers in ({}, {"X-CSRF-Token": "wrong-token"}):
                    self.login_session("admin")
                    response = self.client.open(path, method=method, headers=headers)
                    with self.subTest(endpoint=rule.endpoint, method=method, headers=headers):
                        self.assertEqual(403, response.status_code)
                        self.assertEqual(
                            "Invalid or missing CSRF token", response.get_json()["error"],
                        )

    def test_viewer_cannot_reach_any_editor_or_admin_route(self):
        protected = {
            "api_edit_call": ("POST", "/api/calls/1/edit"),
            "api_transcript_history": ("GET", "/api/calls/1/transcript-history"),
            "preferences_page": ("GET", "/preferences"),
            "api_sdrtrunk_aliases_preview": ("GET", "/api/sdrtrunk-aliases/preview"),
            "api_save_preferences": ("POST", "/api/preferences"),
            "api_accounts_list": ("GET", "/api/accounts"),
            "api_accounts_create": ("POST", "/api/accounts"),
            "api_accounts_delete": ("DELETE", "/api/accounts/someone"),
            "api_accounts_approve": ("POST", "/api/accounts/someone/approve"),
            "api_accounts_set_personnel_access": ("POST", "/api/accounts/someone/personnel-access"),
            "api_accounts_set_role": ("POST", "/api/accounts/someone/role"),
            "sessions_page": ("GET", "/sessions"),
            "api_sessions_set_root": ("POST", "/api/sessions/root"),
            "api_sessions_create": ("POST", "/api/sessions"),
            "api_sessions_activate": ("POST", "/api/sessions/example/activate"),
            "api_personnel_add": ("POST", "/api/personnel"),
            "api_personnel_remove": ("DELETE", "/api/personnel/example"),
            "api_radios_add": ("POST", "/api/radios"),
            "api_radios_set_team_number": ("POST", "/api/radios/1/team-number"),
            "api_radios_remove": ("DELETE", "/api/radios/1"),
            "api_autostart_status": ("GET", "/api/autostart/status"),
            "api_autostart": ("POST", "/api/autostart"),
            "api_browse": ("GET", "/api/browse"),
            "api_scan_start": ("POST", "/api/scan"),
            "api_scan_status": ("GET", "/api/scan/status"),
            "api_scan_cancel": ("POST", "/api/scan/cancel"),
            "api_download_model_start": ("POST", "/api/download-model"),
            "api_download_model_status": ("GET", "/api/download-model/status"),
            "api_restart_live": ("POST", "/api/restart-live"),
            "api_stop_live": ("POST", "/api/stop-live"),
            "api_clear_history": ("POST", "/api/clear-history"),
            "api_shutdown": ("POST", "/api/shutdown"),
            "system_health_page": ("GET", "/system-health"),
            "api_system_health": ("GET", "/api/system-health"),
            "api_audit_events": ("GET", "/api/audit-events"),
            "api_retry_call": ("POST", "/api/calls/1/retry"),
            "api_create_backup": ("POST", "/api/maintenance/backup"),
            "api_run_retention": ("POST", "/api/maintenance/retention"),
            "api_diagnostics": ("POST", "/api/maintenance/diagnostics"),
            "api_notification_test": ("POST", "/api/maintenance/notification-test"),
        }
        self.assertEqual(set(protected), {
            rule.endpoint for rule in self.app.url_map.iter_rules()
            if getattr(self.app.view_functions[rule.endpoint], "__wrapped__", None)
            and rule.endpoint not in {"health_ready", "personnel_page", "api_radios_assign", "api_radios_return", "api_radios_reassign"}
        })
        self.login_session("viewer")
        for endpoint, (method, path) in protected.items():
            response = self.client.open(
                path, method=method, headers={"X-CSRF-Token": "known-token"},
            )
            with self.subTest(endpoint=endpoint):
                self.assertIn(response.status_code, {302, 403})

    def test_personnel_and_radio_edit_have_independent_viewer_gates(self):
        self.login_session("viewer", personnel_access=False)
        self.assertEqual(302, self.client.get("/personnel").status_code)
        self.assertEqual(403, self.client.post(
            "/api/radios/1/assign", headers={"X-CSRF-Token": "known-token"},
        ).status_code)

        self.app.config["RS_CONFIG"]["features"]["viewers_can_edit_radios"] = True
        self.login_session("viewer", personnel_access=True)
        with mock.patch("webapp.personnel.assign_radio", return_value=None):
            response = self.client.post(
                "/api/radios/1/assign", json={"person_id": "1"},
                headers={"X-CSRF-Token": "known-token"},
            )
        self.assertNotEqual(403, response.status_code)

    def test_login_rotates_session_and_logout_removes_access(self):
        with self.client.session_transaction() as session:
            session["csrf_token"] = "pre-login-token"
            session["stale"] = "must disappear"
        with mock.patch("webapp.auth.verify_login", return_value={
            "username": "viewer", "role": "viewer", "can_view_personnel": False,
        }):
            response = self.client.post(
                "/login", data={
                    "username": "viewer", "password": "correct-password",
                    "csrf_token": "pre-login-token",
                },
            )
        self.assertEqual(302, response.status_code)
        with self.client.session_transaction() as session:
            self.assertNotIn("stale", session)
            self.assertEqual("viewer", session["user"])
            session["csrf_token"] = "logout-token"

        self.assertEqual(302, self.client.post(
            "/logout", headers={"X-CSRF-Token": "logout-token"},
        ).status_code)
        self.assertEqual(401, self.client.get("/api/live").status_code)

    def test_live_and_channel_status_routes_expose_queue_states(self):
        conn = logstore.connect(str(self.root / "calls.db"))
        call_id = logstore.insert_pending_call(conn, {
            "ts": "2026-08-26T12:00:00", "epoch": 1.0,
            "call_date": "2026-08-26", "call_time": "12:00:00",
            "system_name": "County", "talkgroup_id": "100",
            "talkgroup_name": "Fire", "radio_id": "7", "audio_file": "call.mp3",
            "channel_id": "fire", "group_id": "dispatch", "priority": "primary",
            "transcription_state": "queued", "queued_at": 1.0,
        })
        logstore.upsert_channel_status(
            conn, "fire", "dispatch", transcription_state="queued", last_call_id=call_id,
        )
        conn.close()
        self.login_session("viewer")

        live = self.client.get("/api/live?since_id=0").get_json()
        self.assertEqual("queued", live["calls"][0]["transcription_state"])
        status = self.client.get("/api/channel-status").get_json()
        self.assertEqual("queued", status["channels"][0]["transcription_state"])
        self.assertEqual(call_id, status["channels"][0]["last_call_id"])

        conn = logstore.connect(str(self.root / "calls.db"))
        for state in ("transcribing", "complete", "failed", "off"):
            conn.execute(
                "UPDATE calls SET transcription_state = ? WHERE id = ?", (state, call_id),
            )
            logstore.upsert_channel_status(
                conn, "fire", "dispatch", transcription_state=state, last_call_id=call_id,
            )
            live = self.client.get("/api/live?since_id=0").get_json()
            status = self.client.get("/api/channel-status").get_json()
            with self.subTest(state=state):
                self.assertEqual(state, live["calls"][0]["transcription_state"])
                self.assertEqual(state, status["channels"][0]["transcription_state"])
        conn.close()

    def test_delete_requires_csrf_token(self):
        self.login_session()
        response = self.client.delete("/api/accounts/nonexistent")
        self.assertEqual(403, response.status_code)
        self.assertEqual("Invalid or missing CSRF token", response.get_json()["error"])

    def test_delete_accepts_valid_csrf_token(self):
        self.login_session()
        response = self.client.delete(
            "/api/accounts/nonexistent", headers={"X-CSRF-Token": "known-token"},
        )
        self.assertEqual(404, response.status_code)

    def test_disabled_audio_cannot_be_fetched_directly(self):
        recordings = self.root / "recordings"
        recordings.mkdir()
        (recordings / "call.mp3").write_bytes(b"audio")
        conn = logstore.connect(str(self.root / "calls.db"))
        call_id = logstore.insert_call(conn, {
            "ts": "2026-08-26T12:00:00", "epoch": 1.0,
            "call_date": "2026-08-26", "call_time": "12:00:00",
            "system_name": "County", "talkgroup_id": "100",
            "talkgroup_name": "Fire", "radio_id": "7",
            "transcript": "test", "audio_file": "call.mp3",
        })
        conn.close()
        self.login_session()
        response = self.client.get(f"/api/audio/{call_id}")
        self.assertEqual(404, response.status_code)
        self.assertEqual("Audio output is disabled.", response.get_json()["error"])

    def test_audio_path_cannot_escape_recordings_directory(self):
        recordings = self.root / "recordings"
        recordings.mkdir()
        outside = self.root / "outside.mp3"
        outside.write_bytes(b"private audio")
        conn = logstore.connect(str(self.root / "calls.db"))
        call_id = logstore.insert_call(conn, {
            "ts": "2026-08-26T12:00:00", "epoch": 1.0,
            "call_date": "2026-08-26", "call_time": "12:00:00",
            "system_name": "County", "talkgroup_id": "100",
            "talkgroup_name": "Fire", "radio_id": "7",
            "transcript": "test", "audio_file": "../outside.mp3",
        })
        conn.close()
        self.app.config["RS_CONFIG"]["features"]["audio_output_enabled"] = True
        self.login_session("viewer")
        response = self.client.get(f"/api/audio/{call_id}")
        self.assertEqual(404, response.status_code)
        self.assertEqual("Audio file not found.", response.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
