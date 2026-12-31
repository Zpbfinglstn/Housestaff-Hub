"""How passwords are stored, which are refused, and that they survive moving a server."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from helpers import CHIEF_PASSWORD, FELLOW_PASSWORD, old_hash
from models import Account, AuthCredential
from services import auth_service, password_rules
from services.auth_service import PasswordRejected
from test_accounts import PASSWORD, accept, invite, join, login, people  # noqa: F401 - fixtures

API_DIR = Path(__file__).resolve().parents[1]


def shared(db, role) -> AuthCredential:
    db.expire_all()
    return db.query(AuthCredential).filter_by(role=role).one()


# ── The hash ──────────────────────────────────────────
class TestHash:
    def test_argon2id_with_the_production_cost(self, production_hasher):
        first = auth_service.hash_password(CHIEF_PASSWORD)
        assert first.startswith("$argon2id$v=19$m=65536,t=3,p=1$")
        assert first != auth_service.hash_password(CHIEF_PASSWORD)  # salted
        assert auth_service.verify_password(CHIEF_PASSWORD, first)
        assert not auth_service.verify_password(FELLOW_PASSWORD, first)

    @pytest.mark.parametrize("stored", [
        "", "x", "scrypt$x$y", "scrypt$16$8$1$zz$zz", "$argon2id$", "$argon2id$v=19$m=8,t=1,p=1$x$y"])
    def test_a_damaged_hash_never_matches(self, stored):
        assert not auth_service.verify_password("anything", stored)

    def test_old_hashes_still_work(self):
        assert auth_service.verify_password(PASSWORD, old_hash(PASSWORD))
        assert not auth_service.verify_password("wrong-wrong-wrong", old_hash(PASSWORD))


class TestRenewal:
    """An old hash is replaced when somebody signs in with the right password."""

    def test_a_shared_password(self, client, anon_client, db_session):
        shared(db_session, "chief").password_hash = old_hash(CHIEF_PASSWORD)
        db_session.commit()
        for wrong in ("wrong-wrong-wrong", FELLOW_PASSWORD):
            anon_client.post("/api/auth/login", json={"password": wrong})
        assert shared(db_session, "chief").password_hash == old_hash(CHIEF_PASSWORD)
        for _ in range(2):
            assert anon_client.post(
                "/api/auth/login", json={"password": CHIEF_PASSWORD}).json()["role"] == "chief"
            assert shared(db_session, "chief").password_hash.startswith("$argon2id$")
        assert client.get("/api/settings").status_code == 200  # nobody is signed out

    def test_an_own_password(self, join, db_session):  # noqa: F811
        ada = join("Ada")
        db_session.get(Account, ada.account).password_hash = old_hash(PASSWORD)
        db_session.commit()
        assert login("Ada", "wrong-wrong-wrong").status_code == 401
        db_session.expire_all()
        assert db_session.get(Account, ada.account).password_hash == old_hash(PASSWORD)
        for _ in range(2):
            assert login("Ada").status_code == 200
            db_session.expire_all()
            assert db_session.get(Account, ada.account).password_hash.startswith("$argon2id$")
        assert ada.get("/api/articles").status_code == 200

    def test_a_weaker_cost_too(self, anon_client, db_session, production_hasher):
        before = shared(db_session, "fellow").password_hash
        assert "m=8," in before
        assert anon_client.post(
            "/api/auth/login", json={"password": FELLOW_PASSWORD}).status_code == 200
        assert "m=65536,t=3,p=1" in shared(db_session, "fellow").password_hash

    def test_a_reset_in_the_meantime_wins(self, client, join, db_session, monkeypatch):  # noqa: F811
        ada = join("Ada")
        db_session.get(Account, ada.account).password_hash = old_hash(PASSWORD)
        db_session.commit()
        real = auth_service.verify_password

        def then_reset(password, stored):
            right = real(password, stored)
            if right and stored == old_hash(PASSWORD):
                monkeypatch.setattr(auth_service, "verify_password", real)
                assert client.post(f"/api/accounts/{ada.account}/reset").status_code == 200
            return right

        monkeypatch.setattr(auth_service, "verify_password", then_reset)
        login("Ada")
        db_session.expire_all()
        assert db_session.get(Account, ada.account).password_hash is None
        assert login("Ada").status_code == 401


# ── Which passwords are refused ───────────────────────
class TestRules:
    @pytest.mark.parametrize("password", [
        "123456789012", "098765432109", "111111111111", "abababababab", "abcdefghijkl", "abcd1234efgh",
        "qwertyuiop12", "Qwerty123456!", "1qaz2wsx3edc", "asdfghjkl;123", "!@#$%^&*()_+",
        "ChiefResident2026", "chief-resident-1", "W1nter2026!!", "Summer2026Summer", "Hospital-2026!",
        "Welc0me12345", "iloveyou2026", "letmein123456", "Fellow Fellow 1", "dragonmonkey99",
        "correct horse battery staple", "otter otter otter", "granite1granite1", "(415) 555-0137",
        "12/24/1988 12/24", "Báseball 2026", "Mercy Cardiology 26", "Ámela-Smithson-1",
    ])
    def test_refused(self, password):
        why = password_rules.problem(password, ("Mercy GI Program", "Amela Smithson"))
        assert why and password not in why

    @pytest.mark.parametrize("password", [
        CHIEF_PASSWORD, FELLOW_PASSWORD, PASSWORD, "copper-meadow-signal-88", "x7Kq9mT2vL4w",
        "7$9#2!8@5%3^wq", "summer otter lantern", "winter-piano-cheese-falcon", "ein Apfel am Tag",
        "9f86d081884c7d659a2feaa0", "жёлтый-чемодан-на-крыше", "property liberty overstuffed",
    ])
    def test_accepted(self, password):
        assert password_rules.problem(password, ("Mercy GI Program", "Amela Smithson")) is None

    def test_the_list(self):
        words = password_rules._common_words()
        assert len(words) > 300
        assert [word for word in words if not (word.isalpha() and word.islower() and len(word) > 3)] == []

    def test_a_hostile_text_is_quick(self):
        import time

        start = time.perf_counter()
        for text in ("qwer" * 64, "abcd" * 64, "love" * 64, "1" * 256, "ﷺ" * 256, "aB1!" * 64):
            password_rules.problem(text, ("x" * 80, "love " * 16))
        assert time.perf_counter() - start < 1


EASY = "Winter2026!!"


class TestEveryPlace:
    """Each place that sets a password, with one that is long enough and common."""

    def test_settings(self, client):
        for role in ("chief", "fellow"):
            refused = client.post("/api/settings/password", json={
                "role": role, "current_password": CHIEF_PASSWORD, "new_password": EASY})
            assert refused.status_code == 422
            assert "too easy to guess" in refused.json()["detail"] and EASY not in refused.text

    def test_the_setup_page(self, anon_client, db_session, monkeypatch):
        db_session.query(AuthCredential).delete()
        db_session.commit()
        monkeypatch.setattr(auth_service, "_started_at", auth_service.time.monotonic())
        refused = anon_client.post("/api/auth/setup", json={
            "chief_password": EASY, "fellow_password": FELLOW_PASSWORD, "time_zone": "UTC"})
        assert refused.status_code == 422
        assert refused.json()["detail"].startswith("The chief password is too easy to guess")
        assert db_session.query(AuthCredential).count() == 0

    def test_the_environment(self, db_session, caplog):
        db_session.query(AuthCredential).delete()
        db_session.commit()
        auth_service.seed_credentials(db_session, EASY, FELLOW_PASSWORD)
        assert "too easy to guess" in caplog.text and EASY not in caplog.text
        assert db_session.query(AuthCredential).count() == 0

    def test_a_one_time_code(self, invite):  # noqa: F811
        code = invite("Franklin Example")["code"]
        for easy in (EASY, "franklin-2026"):
            refused = accept(code, easy)
            assert refused.status_code == 422 and "easy to guess" in refused.json()["detail"]
        assert accept(code).status_code == 200  # the code was not used up

    def test_the_own_password(self, join):  # noqa: F811
        refused = join("Ada").post("/api/auth/password", json={
            "current_password": PASSWORD, "new_password": EASY})
        assert refused.status_code == 422 and "easy to guess" in refused.json()["detail"]

    def test_the_command(self, db_session):  # what "manage set-password" calls
        with pytest.raises(PasswordRejected, match="easy to guess"):
            auth_service.set_password(db_session, "chief", EASY)

    def test_the_name_of_the_program(self, client, db_session):
        assert client.put("/api/settings/program_name",
                          json={"value": "Zanzibar Nephrology"}).status_code == 200
        with pytest.raises(PasswordRejected, match="easy to guess"):
            auth_service.set_password(db_session, "fellow", "zanzibar-2026")


# ── Moving to another server ──────────────────────────
SIGN_IN = """
import json, sys
from fastapi.testclient import TestClient
from main import app
with TestClient(app, base_url="https://testserver", headers={"X-Requested-With": "housestaff-hub"}) as web:
    print(json.dumps([web.get("/api/auth/setup").json()["needed"]] + [
        web.post("/api/auth/login", json=body).status_code for body in json.load(sys.stdin)]))
"""


@pytest.mark.parametrize("old", [False, True], ids=["argon2id", "scrypt"])
def test_everybody_signs_in_after_download_and_restore(join, db_session, tmp_path, old):  # noqa: F811
    """Nobody needs a new login or password on the new server."""
    ada, bo = join("Ada"), join("Bo", "chief")
    if old:
        for role, password in (("chief", CHIEF_PASSWORD), ("fellow", FELLOW_PASSWORD)):
            shared(db_session, role).password_hash = old_hash(password)
            db_session.commit()
        for person in (ada, bo):
            db_session.get(Account, person.account).password_hash = old_hash(PASSWORD)
        db_session.commit()
    prepared = bo.post("/api/settings/backup", json={"password": PASSWORD})
    assert prepared.status_code == 201, prepared.text
    archive = bo.get(prepared.json()["url"])
    assert archive.status_code == 200

    server = tmp_path / "new-server"
    server.mkdir()
    env = {name: value for name, value in os.environ.items()
           if name not in ("CHIEF_PASSWORD", "FELLOW_PASSWORD")}

    def run(*args, given):
        done = subprocess.run([sys.executable, *args], cwd=API_DIR, input=given, capture_output=True,
                              env={**env, "DATA_DIR": str(server)}, timeout=120)
        assert done.returncode == 0, done.stderr.decode()
        return done.stdout.decode()

    run("-m", "manage", "restore", "-", given=archive.content)
    assert {text.split("$")[0] for text in hashes(server)} == {"scrypt" if old else ""}
    attempts = [{"password": CHIEF_PASSWORD}, {"password": FELLOW_PASSWORD},
                {"name": "Ada", "password": PASSWORD}, {"name": "Bo", "password": PASSWORD},
                {"name": "Ada", "password": "wrong-wrong-wrong"}]
    answer = run("-c", SIGN_IN, given=json.dumps(attempts).encode()).splitlines()[-1]
    assert json.loads(answer) == [False, 200, 200, 200, 200, 401]
    assert all(text.startswith("$argon2id$") for text in hashes(server))


def hashes(data: Path) -> list[str]:
    with closing(sqlite3.connect(data / "app.db")) as db:
        return [text for (text,) in db.execute(
            "SELECT password_hash FROM auth_credentials UNION ALL SELECT password_hash FROM accounts")]
