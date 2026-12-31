"""Credentials, sessions, login throttling and first-start rules."""

import os
import sqlite3
import stat
import subprocess
import sys
import time
import uuid
from contextlib import closing

import jwt
import pytest

from database import SessionLocal
from helpers import CHIEF_PASSWORD, FELLOW_PASSWORD
from models import AuditLog, AuthCredential
from services import auth_service

API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEW_PASSWORD = "copper-meadow-signal-88"
WRONG = "wrong-but-long-enough"


def _login(client, password):
    return client.post("/api/auth/login", json={"password": password})


def _change(client, role, new=NEW_PASSWORD, current=CHIEF_PASSWORD):
    return client.post(
        "/api/settings/password",
        json={"role": role, "current_password": current, "new_password": new},
    )


class TestLogin:
    @pytest.mark.parametrize(
        "password,role,lifetime",
        [(CHIEF_PASSWORD, "chief", 12 * 3600), (FELLOW_PASSWORD, "fellow", 7 * 86400)],
    )
    def test_each_password_opens_its_role(self, anon_client, password, role, lifetime):
        response = _login(anon_client, password)
        assert response.status_code == 200
        assert response.json()["role"] == role

        claims = jwt.decode(
            anon_client.cookies["session"], auth_service.get_secret_key(), algorithms=["HS256"]
        )
        assert set(claims) == {"role", "ver", "iat", "exp"}
        assert claims["role"] == role
        assert claims["exp"] - claims["iat"] == lifetime

        verified = anon_client.get("/api/auth/verify")
        assert verified.status_code == 200
        assert verified.json()["role"] == role

    def test_cookie_attributes(self, anon_client):
        header = _login(anon_client, FELLOW_PASSWORD).headers["set-cookie"].lower()
        assert header.startswith("session=")
        for attribute in ("httponly", "samesite=strict", "path=/", "secure"):
            assert attribute in header

    def test_cookie_secure_can_be_disabled(self, anon_client, monkeypatch):
        monkeypatch.setattr(auth_service.settings, "COOKIE_SECURE", False)
        response = _login(anon_client, FELLOW_PASSWORD)
        assert "secure" not in response.headers["set-cookie"].lower()
        assert "strict-transport-security" not in response.headers

    def test_wrong_password(self, anon_client):
        response = _login(anon_client, WRONG)
        assert response.status_code == 401
        assert response.json() == {"detail": "Invalid credentials"}
        assert "set-cookie" not in response.headers

    def test_old_default_password_is_rejected(self, anon_client):
        assert _login(anon_client, "journalclub").status_code == 401

    def test_validation_error_does_not_echo_input(self, anon_client):
        response = anon_client.post("/api/auth/login", json={"password": {"x": "s3cret-value"}})
        assert response.status_code == 422
        assert "s3cret-value" not in response.text

    def test_logout_clears_cookie(self, anon_client):
        _login(anon_client, FELLOW_PASSWORD)
        assert anon_client.get("/api/auth/verify").status_code == 200
        assert anon_client.post("/api/auth/logout").status_code == 200
        assert "session" not in anon_client.cookies
        assert anon_client.get("/api/auth/verify").status_code == 401


class TestSessionTokens:
    """Forged, stale or malformed cookies never open a session."""

    def _status(self, client, token):
        client.cookies.set("session", token)
        return client.get("/api/articles").status_code

    def _forge(self, key=None, algorithm="HS256", unsigned=False, **overrides):
        now = int(time.time())
        with SessionLocal() as db:
            current = db.get(AuthCredential, "chief").token_version
        if overrides.get("ver") is not None:
            overrides["ver"] += current
        claims = {"role": "chief", "ver": current, "iat": now, "exp": now + 600, **overrides}
        claims = {k: v for k, v in claims.items() if v is not None}
        key = None if unsigned else key or auth_service.get_secret_key()
        return jwt.encode(claims, key, algorithm=algorithm)

    def test_well_formed_control(self, anon_client):
        assert self._status(anon_client, self._forge()) == 200

    @pytest.mark.parametrize(
        "overrides",
        [
            {"key": "k" * 48},
            {"role": "admin"},
            {"role": None},
            {"ver": -1},  # relative to the current version
            {"ver": 1},
            {"ver": None},
            {"iat": None},
            {"exp": None},
            {"exp": 1},
            {"algorithm": "HS512", "key": "k" * 64},
        ],
        ids=lambda o: "-".join(f"{k}={v}" for k, v in o.items())[:24],
    )
    def test_rejected(self, anon_client, overrides):
        assert self._status(anon_client, self._forge(**overrides)) == 401

    def test_unsigned_and_garbage_rejected(self, anon_client):
        unsigned = self._forge(algorithm="none", unsigned=True)
        assert self._status(anon_client, unsigned) == 401
        assert self._status(anon_client, "garbage") == 401


class TestSeeding:
    @pytest.fixture
    def empty(self, db_session):
        db_session.query(AuthCredential).delete()
        db_session.commit()
        return db_session

    @pytest.mark.parametrize(
        "chief,fellow",
        [
            ("", FELLOW_PASSWORD),
            (CHIEF_PASSWORD, ""),
            ("short-pw-11", FELLOW_PASSWORD),
            (CHIEF_PASSWORD, CHIEF_PASSWORD),
            ("My-PassWord-2026-x", FELLOW_PASSWORD),
            (CHIEF_PASSWORD, "please-ChangeMe-now"),
            ("journalclub-chief-1", FELLOW_PASSWORD),
            (" " * 16, FELLOW_PASSWORD),
        ],
    )
    def test_weak_or_missing_is_not_stored_and_does_not_stop_the_start(
            self, empty, caplog, chief, fellow):
        auth_service.seed_credentials(empty, chief, fellow)
        for secret in (chief, fellow):
            if secret.strip():
                assert secret not in caplog.text
        assert "Open the app in a browser" in caplog.text
        assert empty.query(AuthCredential).count() == 0

    def test_a_half_set_up_install_is_not_sent_to_the_browser(self, empty, caplog):
        """The setup page refuses it, so the log must name the way that works."""
        auth_service.set_password(empty, "chief", CHIEF_PASSWORD)
        auth_service.seed_credentials(empty, "", "")
        assert "manage set-password fellow" in caplog.text
        assert "browser" not in caplog.text

    def test_database_wins_after_first_start(self, db_session, anon_client):
        auth_service.seed_credentials(db_session, "another-valid-secret-1", "another-valid-secret-2")
        auth_service.seed_credentials(db_session, "", "")  # env no longer needed
        assert _login(anon_client, CHIEF_PASSWORD).status_code == 200
        assert _login(anon_client, "another-valid-secret-1").status_code == 401


class TestSecretKey:
    def test_generated_once_with_private_mode(self, tmp_path):
        first = auth_service.load_secret_key("", str(tmp_path))
        path = tmp_path / "secret_key"
        assert len(first) >= 32
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert auth_service.load_secret_key("", str(tmp_path)) == first
        assert [p.name for p in tmp_path.iterdir()] == ["secret_key"]

    def test_loose_mode_is_tightened(self, tmp_path):
        path = tmp_path / "secret_key"
        path.write_text("k" * 48)
        path.chmod(0o644)
        assert auth_service.load_secret_key("", str(tmp_path)) == "k" * 48
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_supplied_key_is_used_and_not_written(self, tmp_path):
        assert auth_service.load_secret_key("s" * 32, str(tmp_path)) == "s" * 32
        assert not (tmp_path / "secret_key").exists()

    def test_short_key_refused(self, tmp_path):
        with pytest.raises(auth_service.StartupError):
            auth_service.load_secret_key("s" * 31, str(tmp_path))
        (tmp_path / "secret_key").write_text("truncated")
        with pytest.raises(auth_service.StartupError):
            auth_service.load_secret_key("", str(tmp_path))


class TestProcessStart:
    """The real entry points, in a fresh process and DATA_DIR."""

    START = ("-c", "import main; from services.startup import run_startup; run_startup()")

    def _run(self, data_dir, *args, stdin="", **env):
        base = {k: v for k, v in os.environ.items() if k not in ("CHIEF_PASSWORD", "FELLOW_PASSWORD")}
        return subprocess.run(
            [sys.executable, *args], cwd=API_DIR, input=stdin, text=True, capture_output=True,
            timeout=60, env={**base, "DATA_DIR": str(data_dir), **env},
        )

    def test_starts_with_no_settings_at_all(self, tmp_path):
        result = self._run(tmp_path, *self.START)
        assert result.returncode == 0, result.stderr
        assert "Open the app in a browser" in result.stderr

    def test_starts_with_passwords_then_cli_changes_one(self, tmp_path):
        def versions():
            with closing(sqlite3.connect(tmp_path / "app.db")) as db:
                return dict(db.execute("SELECT role, token_version FROM auth_credentials"))

        started = self._run(
            tmp_path, *self.START, CHIEF_PASSWORD=CHIEF_PASSWORD, FELLOW_PASSWORD=FELLOW_PASSWORD
        )
        assert started.returncode == 0, started.stderr
        before = versions()

        def set_password(value):
            return self._run(tmp_path, "-m", "manage", "set-password", "fellow", stdin=value + "\n")

        for refused in ("short", CHIEF_PASSWORD):
            assert set_password(refused).returncode != 0
        changed = set_password(NEW_PASSWORD)
        assert changed.returncode == 0, changed.stderr
        assert NEW_PASSWORD not in changed.stdout + changed.stderr

        db = sqlite3.connect(tmp_path / "app.db")
        hashes = dict(db.execute("SELECT role, password_hash FROM auth_credentials"))
        db.close()
        assert versions() == {"chief": before["chief"], "fellow": before["fellow"] + 1}
        assert auth_service.verify_password(NEW_PASSWORD, hashes["fellow"])


class TestRateLimit:
    def test_eleventh_failure_from_one_client_is_429(self, anon_client):
        for _ in range(10):
            assert _login(anon_client, WRONG).status_code == 401
        blocked = _login(anon_client, CHIEF_PASSWORD)  # even the right password waits
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) > 0

    def test_forwarded_header_cannot_dodge_the_limit(self, anon_client):
        for i in range(10):
            anon_client.post(
                "/api/auth/login",
                json={"password": WRONG},
                headers={"X-Forwarded-For": f"203.0.113.{i}", "X-Real-IP": f"203.0.113.{i}"},
            )
        assert _login(anon_client, WRONG).status_code == 429

    def test_success_does_not_reset_or_consume(self, anon_client):
        for _ in range(9):
            _login(anon_client, WRONG)
        for _ in range(3):
            assert _login(anon_client, FELLOW_PASSWORD).status_code == 200
        assert _login(anon_client, WRONG).status_code == 401
        assert _login(anon_client, FELLOW_PASSWORD).status_code == 429

    def test_window_and_global_cap(self):
        now = [1000.0]
        limiter = auth_service.LoginRateLimiter(clock=lambda: now[0])
        for _ in range(10):
            limiter.reserve("198.51.100.1")
        with pytest.raises(auth_service.RateLimited):
            limiter.reserve("198.51.100.1")
        limiter.reserve("198.51.100.2")
        now[0] += 301
        limiter.reserve("198.51.100.1")

        limiter.reset()
        for i in range(100):
            limiter.reserve(f"198.51.100.{i}")
        with pytest.raises(auth_service.RateLimited):
            limiter.reserve("203.0.113.9")
        now[0] += 601
        limiter.reserve("203.0.113.9")

    def test_ipv6_clients_are_limited_per_64(self):
        key = auth_service.client_key
        assert key("2001:db8:1:2::1") == key("2001:db8:1:2:ffff::9")
        assert key("2001:db8:1:2::1") != key("2001:db8:1:3::1")
        assert key("::ffff:192.0.2.1") == key("192.0.2.1")
        assert key("testclient") == "testclient"
        assert key(None)


class TestPasswordChange:
    def test_changing_fellow_password_ends_fellow_sessions(self, client, fellow_client, anon_client):
        assert fellow_client.get("/api/articles").status_code == 200
        assert _change(client, "fellow").status_code == 200
        assert fellow_client.get("/api/articles").status_code == 401
        assert client.get("/api/articles").status_code == 200
        assert _login(anon_client, FELLOW_PASSWORD).status_code == 401
        assert _login(anon_client, NEW_PASSWORD).json()["role"] == "fellow"

    def test_changing_chief_password_keeps_only_this_session(self, client, anon_client):
        assert _login(anon_client, CHIEF_PASSWORD).status_code == 200
        assert anon_client.get("/api/settings").status_code == 200
        assert _change(client, "chief").status_code == 200
        assert client.get("/api/settings").status_code == 200
        assert anon_client.get("/api/settings").status_code == 401

    def test_requires_current_chief_password_and_is_throttled(self, client):
        for _ in range(10):
            assert _change(client, "fellow", current="not-the-right-one-1").status_code == 403
        assert _change(client, "fellow").status_code == 429

    @pytest.mark.parametrize("new", ["short", "a-password-with-length", CHIEF_PASSWORD])
    def test_policy_applies(self, client, new):
        response = _change(client, "fellow", new=new)
        assert response.status_code == 422
        assert new not in response.text

    def test_fellow_cannot_change_passwords(self, fellow_client):
        assert _change(fellow_client, "chief", current=FELLOW_PASSWORD).status_code == 403


class TestAuthAudit:
    def test_login_failure_and_change_are_recorded(self, anon_client, client, db_session):
        _login(anon_client, WRONG)
        _login(anon_client, FELLOW_PASSWORD)
        _change(client, "fellow")
        rows = db_session.query(AuditLog).filter(AuditLog.entity == "auth").order_by(AuditLog.created_at)
        assert [(e.action, e.actor_role, e.entity_id) for e in rows] == [
            ("login_failed", "anonymous", None),
            ("login", "fellow", "fellow"),
            ("password_change", "chief", "fellow"),
        ]

    def test_secrets_never_reach_the_audit_log(self, anon_client, client):
        _login(anon_client, WRONG)
        _change(client, "fellow")
        text = client.get("/api/audit").text
        for secret in (WRONG, NEW_PASSWORD, CHIEF_PASSWORD, "$argon2", "scrypt$"):
            assert secret not in text

    def test_changes_carry_the_acting_role(self, client, fellow_client):
        for c in (client, fellow_client):
            target = f"/api/articles/{uuid.uuid4()}"
            assert c.put(target, json={"title": "T", "abstract": "A"}).status_code == 200
        entries = client.get("/api/audit", params={"entity": "article"}).json()["entries"]
        assert {e["actor_role"] for e in entries} == {"chief", "fellow"}
