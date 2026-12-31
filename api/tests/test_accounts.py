"""Own logins: codes, sessions, and what a trainee can do to other people's things."""

import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient

from crud import accounts as crud_accounts
from crud import call as crud_call
from crud import fellows as crud_fellows
from database import SessionLocal
from helpers import (
    BASE_URL,
    CHIEF_PASSWORD,
    CSRF,
    FELLOW_PASSWORD,
    all_routes,
    concrete_path,
    old_hash,
)
from main import app
from models import Account, Article, AuditLog
from services import access_policy, auth_service
from services.backup import create_backup, restore_backup

PASSWORD = "maple-kettle-orbit-73"
OTHER_PASSWORD = "copper-meadow-signal-88"
NAMES = ("Ada", "Bo", "Cy", "Franklin Example")


def visitor():
    return TestClient(app, base_url=BASE_URL, headers=CSRF)


@pytest.fixture
def people(db_session):
    crud_call.seed_shift_types(db_session)
    return {name: crud_fellows.create_fellow(db_session, name).id for name in NAMES}


@pytest.fixture
def invite(client, people):
    """A code for somebody, made by the chief."""
    def make(name, role="fellow"):
        response = client.post("/api/accounts", json={"fellow_ids": [people[name]], "role": role})
        assert response.status_code == 201, response.text
        return response.json()["invites"][0]

    return make


def accept(code, password=PASSWORD, who=None):
    return (who or visitor()).post("/api/auth/invite/accept", json={"code": code, "password": password})


@pytest.fixture
def join(invite):
    """Somebody signed in with their own login. ``.account`` is its id."""
    def make(name, role="fellow", password=PASSWORD):
        made, who = invite(name, role), visitor()
        response = accept(made["code"], password, who)
        assert response.status_code == 200, response.text
        who.account = made["account"]["id"]
        return who

    return make


def login(name, password=PASSWORD, who=None):
    return (who or visitor()).post("/api/auth/login", json={"name": name, "password": password})


def signed_in(who):
    return who.get("/api/auth/verify").status_code == 200


# ── Codes ─────────────────────────────────────────────
class TestInvites:
    def test_from_code_to_login(self, client, people, invite):
        assert visitor().get("/api/auth/methods").json() == {
            "own_logins": False, "shared_fellow_login": True, "trainee_word": "fellow"}
        made = invite("Ada")
        assert re.fullmatch(r"([0-9A-HJKMNP-TV-Z]{4}-){3}[0-9A-HJKMNP-TV-Z]{4}", made["code"])
        assert made["account"]["status"] == "invited"
        assert login("Ada").status_code == 401  # nothing to sign in with yet

        ada = visitor()
        shown = ada.post("/api/auth/invite/check", json={"code": made["code"]})
        assert shown.json()["name"] == "Ada"
        assert not signed_in(ada)  # looking uses nothing up
        session = accept(made["code"], who=ada).json()
        assert (session["role"], session["person_id"], session["person_name"]) == (
            "fellow", people["Ada"], "Ada")
        assert ada.get("/api/auth/verify").json() == session
        assert login("Ada").json() == session
        assert visitor().get("/api/auth/methods").json()["own_logins"] is True
        row = client.get("/api/accounts").json()["accounts"][0]
        assert (row["name"], row["status"], row["code_expires_at"]) == ("Ada", "ready", None)

    def test_a_code_works_once(self, invite):
        code = invite("Ada")["code"]
        assert accept(code).status_code == 200
        for path, body in (("check", {}), ("accept", {"password": OTHER_PASSWORD})):
            again = visitor().post(f"/api/auth/invite/{path}", json={"code": code, **body})
            assert again.status_code == 404 and "Ask your chief" in again.json()["detail"]
        assert login("Ada", OTHER_PASSWORD).status_code == 401
        assert login("Ada").status_code == 200

    def test_two_people_with_one_code_at_once(self, invite):
        code = invite("Ada")["code"]
        with ThreadPoolExecutor(6) as pool:
            codes = list(pool.map(
                lambda n: accept(code, f"{PASSWORD}-{n}").status_code, range(6)))
        assert sorted(codes) == [200] + [404] * 5
        assert login("Ada", f"{PASSWORD}-{codes.index(200)}").status_code == 200

    def test_a_code_expires(self, client, invite, db_session):
        made = invite("Ada")
        row = db_session.get(Account, made["account"]["id"])
        week = row.invite_expires_at - datetime.utcnow()
        assert timedelta(days=6, hours=23) < week <= timedelta(days=7)
        row.invite_expires_at = datetime.utcnow() - timedelta(seconds=1)
        db_session.commit()
        assert accept(made["code"]).status_code == 404
        assert client.get("/api/accounts").json()["accounts"][0]["status"] == "needs_code"

    def test_a_new_code_replaces_the_old_one(self, client, invite):
        made = invite("Ada")
        fresh = client.post(f"/api/accounts/{made['account']['id']}/reset").json()["code"]
        assert accept(made["code"]).status_code == 404
        assert accept(fresh).status_code == 200

    @pytest.mark.parametrize("change", [
        lambda c, a, p: c.put(f"/api/accounts/{a}", json={"active": False}),
        lambda c, a, p: c.delete(f"/api/accounts/{a}"),
        lambda c, a, p: c.put(f"/api/fellows/{p}", json={"active": False}),
        lambda c, a, p: c.delete(f"/api/fellows/{p}"),
    ], ids=["off", "removed", "inactive", "person deleted"])
    def test_no_code_outlives_the_access(self, client, people, invite, change):
        made = invite("Ada")
        assert change(client, made["account"]["id"], people["Ada"]).status_code == 200
        assert accept(made["code"]).status_code == 404

    def test_typed_by_hand(self, invite, monkeypatch):
        monkeypatch.setattr(crud_accounts, "_new_code", lambda: "10AB-CDEF-GH01-2345")
        invite("Ada")
        assert accept(" lOab cdef-ghoi 2345").status_code == 200

    def test_a_refused_password_leaves_the_code(self, invite):
        code = invite("Franklin Example", "chief")["code"]
        for bad in ("short", "a-password-with-length", " " * 20, "franklin   EXAMPLE 1", "Q" * 300,
                    CHIEF_PASSWORD, FELLOW_PASSWORD):
            response = accept(code, bad)
            assert response.status_code == 422, bad
            assert bad not in response.text
        assert accept(code).status_code == 200

    def test_a_trainee_is_not_told_the_chief_password(self, invite):
        """A refusal would confirm a guess."""
        assert accept(invite("Ada")["code"], CHIEF_PASSWORD).status_code == 200

    def test_guessing_is_throttled_like_sign_in(self, invite):
        code = invite("Ada")["code"]
        for number in range(5):
            assert accept(f"AAAA-AAAA-AAAA-000{number}").status_code == 404
            assert visitor().post("/api/auth/invite/check", json={"code": "x"}).status_code == 404
        assert accept(code).status_code == 429
        assert visitor().post("/api/auth/invite/check", json={"code": code}).status_code == 429
        assert login("Ada").status_code == 429

    def test_right_codes_use_up_no_attempts(self, invite):
        code = invite("Ada")["code"]
        for _ in range(12):
            assert accept(code, "short").status_code == 422
        assert accept(code).status_code == 200

    def test_what_is_stored_and_logged(self, client, invite, db_session, caplog):
        made = invite("Ada")
        accept(made["code"], "short")
        assert accept(made["code"]).status_code == 200
        login("Ada", "typed-something-wrong")
        plain = made["code"].replace("-", "")
        row = db_session.get(Account, made["account"]["id"])
        everything = " ".join([
            client.get("/api/audit?limit=1000").text, client.get("/api/accounts").text, caplog.text,
            *(f"{e.before} {e.after}" for e in db_session.query(AuditLog)),
            *(str(getattr(row, c.name)) for c in Account.__table__.columns)])
        for secret in (made["code"], plain, PASSWORD, "typed-something-wrong"):
            assert secret not in everything
        for path in ("/api/audit?limit=1000", "/api/accounts", "/api/settings", "/api/auth/verify"):
            assert "$argon2" not in client.get(path).text, path
        assert "$argon2" not in caplog.text and row.password_hash.startswith("$argon2id$")


class TestCreating:
    def test_a_class_at_once(self, client, people):
        ids = [people[name] for name in ("Bo", "Ada", "Bo")]
        made = client.post("/api/accounts", json={"fellow_ids": ids}).json()["invites"]
        assert [m["account"]["name"] for m in made] == ["Bo", "Ada"]
        assert made[0]["code"] != made[1]["code"]
        assert [a["name"] for a in client.get("/api/accounts").json()["accounts"]] == ["Ada", "Bo"]

    def test_all_or_none(self, client, people, invite, db_session):
        gone = crud_fellows.create_fellow(db_session, "Gone", active=False).id
        invite("Ada")
        for other, status in (("nope", 404), (gone, 422), (people["Ada"], 409)):
            body = {"fellow_ids": [people["Bo"], other]}
            assert client.post("/api/accounts", json=body).status_code == status
        assert client.post("/api/accounts", json={"fellow_ids": []}).status_code == 422
        assert client.post("/api/accounts", json={
            "fellow_ids": [people["Bo"]], "role": "admin"}).status_code == 422
        assert len(client.get("/api/accounts").json()["accounts"]) == 1

    def test_two_logins_never_share_a_name(self, client, invite, db_session, people):
        """Names differ in the list, but not in the way people type them."""
        invite("Ada")
        twin = crud_fellows.create_fellow(db_session, "ÁDA").id
        assert client.post("/api/accounts", json={"fellow_ids": [twin]}).status_code == 409
        invite("Bo")
        assert client.put(f"/api/fellows/{people['Bo']}", json={"name": "ada"}).status_code == 409
        assert client.put(f"/api/fellows/{people['Bo']}", json={"name": "Bo Lee"}).status_code == 200


# ── Sign-in and sessions ──────────────────────────────
class TestSignIn:
    @pytest.mark.parametrize("typed", ["José Núñez", "jose nunez", " JOSE   NUNEZ "])
    def test_names_are_easy_to_type(self, client, db_session, typed):
        person = crud_fellows.create_fellow(db_session, "José Núñez").id
        made = client.post("/api/accounts", json={"fellow_ids": [person]}).json()["invites"][0]
        accept(made["code"])
        assert login(typed).status_code == 200

    def test_the_two_kinds_do_not_mix(self, join):
        join("Ada")
        for name, password in (("Ada", FELLOW_PASSWORD), ("Ada", CHIEF_PASSWORD), ("Bo", PASSWORD),
                               ("chief", CHIEF_PASSWORD), ("Nobody", PASSWORD)):
            refused = login(name, password)
            assert refused.status_code == 401 and refused.json() == {"detail": "Invalid credentials"}
        assert visitor().post("/api/auth/login", json={"password": PASSWORD}).status_code == 401
        for blank in (None, "", "  "):  # the shared login, as before
            assert login(blank, FELLOW_PASSWORD).json()["person_id"] is None

    @pytest.mark.parametrize("old", [False, True])
    def test_unknown_names_take_as_long_as_known_ones(self, join, monkeypatch, db_session, old):
        """Also while some logins still have a hash from before Argon2id."""
        join("Ada")
        bo = join("Bo").account
        if old:
            db_session.get(Account, bo).password_hash = old_hash(PASSWORD)
            db_session.commit()
        calls, scrypt, hasher = [], auth_service._scrypt, auth_service.HASHER
        monkeypatch.setattr(auth_service, "_scrypt", lambda *a: calls.append("scrypt") or scrypt(*a))
        monkeypatch.setattr(auth_service, "HASHER", SimpleNamespace(
            hash=lambda *a: calls.append("argon2") or hasher.hash(*a),
            verify=lambda *a: calls.append("argon2") or hasher.verify(*a)))
        for name in ("Ada", "Bo", "Cy", "Nobody"):
            calls.clear()
            assert auth_service.authenticate_person(db_session, name, "wrong-wrong-wrong") is None
            assert sorted(calls) == ["argon2", "scrypt"][:1 + old], name

    def test_own_password_guessing_is_throttled(self, join):
        ada = join("Ada")
        for _ in range(10):
            assert login("Ada", "not-the-right-one").status_code == 401
        assert login("Ada").status_code == 429
        assert ada.get("/api/articles").status_code == 200  # open sessions go on

    def test_a_forged_token_opens_nothing(self, join, people, db_session):
        ada, bo = join("Ada"), join("Bo")
        now = int(time.time())
        version = db_session.get(Account, ada.account).token_version
        good = {"role": "fellow", "ver": version, "iat": now, "exp": now + 600, "acc": ada.account}

        def status(key=None, **claims):
            who = visitor()
            who.cookies.set("session", jwt.encode(
                {**good, **claims}, key or auth_service.get_secret_key(), algorithm="HS256"))
            return who.get("/api/auth/verify").status_code

        assert status() == 200
        for claims in ({"role": "chief"}, {"ver": version - 1}, {"acc": "nope"}, {"acc": None},
                       {"acc": people["Ada"]}, {"key": "k" * 48}, {"exp": 1}):
            assert status(**claims) == 401, claims
        assert signed_in(bo)

    def test_shared_sessions_look_as_before(self, client, fellow_client):
        """Cookies handed out before the upgrade have no ``acc`` and stay valid."""
        for who, role in ((client, "chief"), (fellow_client, "fellow")):
            session = who.get("/api/auth/verify").json()
            assert (session["role"], session["person_id"], session["person_name"]) == (role, None, None)


class TestRevoking:
    @pytest.mark.parametrize("change", [
        lambda c, a, p: c.post(f"/api/accounts/{a}/reset"),
        lambda c, a, p: c.put(f"/api/accounts/{a}", json={"active": False}),
        lambda c, a, p: c.put(f"/api/accounts/{a}", json={"role": "chief"}),
        lambda c, a, p: c.delete(f"/api/accounts/{a}"),
        lambda c, a, p: c.put(f"/api/fellows/{p}", json={"active": False}),
        lambda c, a, p: c.delete(f"/api/fellows/{p}"),
    ], ids=["reset", "off", "other role", "removed", "inactive", "person deleted"])
    def test_sessions_end_at_once(self, client, people, join, change):
        ada, bo = join("Ada"), join("Bo")
        cookie = ada.cookies["session"]
        assert change(client, ada.account, people["Ada"]).status_code == 200
        assert ada.get("/api/articles").status_code == 401
        body = {"fellow_id": people["Ada"], "start_date": "2027-01-04", "end_date": "2027-01-05"}
        assert ada.post("/api/time-off", json=body).status_code == 401
        assert signed_in(bo) and signed_in(client)
        # The cookie stays dead whatever the chief does next.
        client.put(f"/api/fellows/{people['Ada']}", json={"active": True})
        client.put(f"/api/accounts/{ada.account}", json={"active": True, "role": "fellow"})
        late = visitor()
        late.cookies.set("session", cookie)
        assert not signed_in(late)

    def test_off_and_on_again(self, client, join):
        ada = join("Ada")
        client.put(f"/api/accounts/{ada.account}", json={"active": False})
        assert login("Ada").status_code == 401
        assert client.post(f"/api/accounts/{ada.account}/reset").status_code == 409
        client.put(f"/api/accounts/{ada.account}", json={"active": True})
        assert login("Ada").status_code == 200

    def test_an_inactive_person_comes_back_without_access(self, client, people, join):
        ada = join("Ada")
        client.put(f"/api/fellows/{people['Ada']}", json={"active": False})
        url = f"/api/accounts/{ada.account}"
        assert client.put(url, json={"active": True}).status_code == 409
        client.put(f"/api/fellows/{people['Ada']}", json={"active": True})
        assert login("Ada").status_code == 401
        assert client.put(url, json={"active": True}).json()["status"] == "ready"
        assert login("Ada").status_code == 200

    def test_reset_kills_the_old_password(self, client, join):
        ada = join("Ada")
        code = client.post(f"/api/accounts/{ada.account}/reset").json()["code"]
        assert login("Ada").status_code == 401
        assert accept(code, OTHER_PASSWORD).status_code == 200
        assert login("Ada", OTHER_PASSWORD).status_code == 200

    def test_restoring_a_backup_ends_sessions_and_codes(self, tmp_path):
        data = tmp_path / "data"
        data.mkdir()
        with closing(sqlite3.connect(data / "app.db")) as db:
            db.execute("create table auth_credentials (role text, token_version integer)")
            db.execute("create table accounts (id text, token_version integer, password_hash text, "
                       "invite_hash text, invite_expires_at text)")
            db.execute("insert into accounts values ('a', 3, 'kept', 'code', '2099-01-01')")
            db.commit()
        restore_backup(create_backup(data), data)
        with closing(sqlite3.connect(data / "app.db")) as db:
            version, *rest = db.execute("select token_version, password_hash, invite_hash, "
                                        "invite_expires_at from accounts").fetchone()
        assert version > 10**9 and rest == ["kept", None, None]


class TestOwnPassword:
    def change(self, who, new=OTHER_PASSWORD, current=PASSWORD):
        return who.post("/api/auth/password", json={"current_password": current, "new_password": new})

    def test_only_this_session_goes_on(self, join):
        ada, phone = join("Ada"), visitor()
        assert login("Ada", who=phone).status_code == 200
        assert self.change(ada).status_code == 200
        assert signed_in(ada) and not signed_in(phone)
        assert login("Ada").status_code == 401 and login("Ada", OTHER_PASSWORD).status_code == 200

    def test_refused(self, join, client, fellow_client):
        ada = join("Ada")
        assert self.change(ada, current="wrong-wrong-wrong").status_code == 403
        for bad in ("short", FELLOW_PASSWORD):
            refused = self.change(ada, bad)
            assert refused.status_code == 422 and bad not in refused.text
        for shared, password in ((client, CHIEF_PASSWORD), (fellow_client, FELLOW_PASSWORD)):
            assert self.change(shared, current=password).status_code == 403
        assert signed_in(ada)

    def test_guessing_is_throttled(self, join):
        ada = join("Ada")
        for _ in range(10):
            assert self.change(ada, current="wrong-wrong-wrong").status_code == 403
        assert self.change(ada).status_code == 429

    def test_a_reset_in_the_meantime_wins(self, join, client, monkeypatch):
        """A stolen session must not set a password over the chief's reset."""
        ada = join("Ada")
        real = auth_service.hash_password

        def slow(password):
            with SessionLocal() as db:
                crud_accounts.reset(db, db.get(Account, ada.account))
            return real(password)

        monkeypatch.setattr(auth_service, "hash_password", slow)
        assert self.change(ada).status_code == 409
        monkeypatch.undo()
        assert login("Ada", OTHER_PASSWORD).status_code == 401
        assert client.get("/api/accounts").json()["accounts"][0]["status"] == "invited"


# ── Chiefs, and never locking everybody out ───────────
class TestChiefs:
    def test_several_with_the_same_rights(self, join, people):
        ada, bo = join("Ada", "chief"), join("Bo", "chief")
        for who in (ada, bo):
            assert who.get("/api/settings").status_code == 200
            assert who.get("/api/auth/verify").json()["role"] == "chief"
        body = {"fellow_id": people["Cy"], "start_date": "2027-01-04", "end_date": "2027-01-05"}
        assert ada.post("/api/time-off", json=body).status_code == 201  # for anybody
        assert ada.delete(f"/api/accounts/{bo.account}").status_code == 200
        assert not signed_in(bo)

    def test_without_any_own_login_left_the_shared_one_opens(self, client, join):
        ada = join("Ada", "chief")
        assert client.put("/api/settings/shared_fellow_login", json={"value": False}).status_code == 200
        assert ada.delete(f"/api/accounts/{ada.account}").status_code == 200  # even oneself
        assert visitor().post("/api/auth/login", json={"password": CHIEF_PASSWORD}).status_code == 200
        assert client.put("/api/settings/shared_chief_login", json={"value": False}).status_code == 404

    def test_the_server_command_recovers(self, join, db_session, capsys, monkeypatch):
        """Everything lost: the shared password forgotten, the only chief gone."""
        import argparse
        import manage

        join("Ada", "chief").put("/api/settings/shared_fellow_login", json={"value": False})
        db_session.query(Account).delete()
        db_session.commit()
        monkeypatch.setattr(manage, "_read_password", lambda: OTHER_PASSWORD)
        manage.set_password(argparse.Namespace(role="chief"))
        assert OTHER_PASSWORD not in capsys.readouterr().out
        chief = visitor()
        assert chief.post("/api/auth/login", json={"password": OTHER_PASSWORD}).json()["role"] == "chief"
        assert chief.put("/api/settings/shared_fellow_login", json={"value": True}).status_code == 200

    def test_changing_a_shared_password_with_an_own_login(self, client, join):
        ada = join("Ada", "chief")

        def change(current):
            return ada.post("/api/settings/password", json={
                "role": "chief", "current_password": current, "new_password": OTHER_PASSWORD})

        assert change(CHIEF_PASSWORD).status_code == 403  # their own password is asked for
        assert change(PASSWORD).status_code == 200
        assert not signed_in(client)
        # Still Ada, not silently the shared chief.
        assert ada.get("/api/auth/verify").json()["person_name"] == "Ada"

    def test_trainees_cannot_touch_logins(self, join, fellow_client, people):
        ada = join("Ada")
        for who in (ada, fellow_client):
            assert who.get("/api/accounts").status_code == 403
            assert who.post("/api/accounts", json={
                "fellow_ids": [people["Bo"]], "role": "chief"}).status_code == 403
            assert who.put(f"/api/accounts/{ada.account}", json={"role": "chief"}).status_code == 403
            assert who.post(f"/api/accounts/{ada.account}/reset").status_code == 403
            assert who.delete(f"/api/accounts/{ada.account}").status_code == 403
            assert who.put("/api/settings/shared_fellow_login", json={"value": True}).status_code == 403


class TestSharedLoginOff:
    def test_off_ends_sessions_and_on_does_not_bring_them_back(self, client, fellow_client, join):
        ada = join("Ada")
        url = "/api/settings/shared_fellow_login"
        assert client.put(url, json={"value": False}).status_code == 200
        assert not signed_in(fellow_client) and signed_in(ada) and signed_in(client)
        assert visitor().post("/api/auth/login", json={"password": FELLOW_PASSWORD}).status_code == 401
        assert visitor().get("/api/auth/methods").json() == {
            "own_logins": True, "shared_fellow_login": False, "trainee_word": "fellow"}
        client.put(url, json={"value": True})
        assert not signed_in(fellow_client)
        assert visitor().post("/api/auth/login", json={"password": FELLOW_PASSWORD}).status_code == 200

    def test_a_token_made_while_it_is_off_opens_nothing(self, client, db_session):
        client.put("/api/settings/shared_fellow_login", json={"value": False})
        late = visitor()
        late.cookies.set("session", auth_service.issue_token(db_session, "fellow"))
        assert not signed_in(late)


# ── The change log ────────────────────────────────────
class TestChangeLog:
    def test_names_the_person_when_known(self, client, fellow_client, join, people):
        ada = join("Ada")
        for who in (ada, fellow_client, client):
            who.post("/api/projects", json={"title": "x"})
        login("Ada")
        login("Ada", "not-the-right-one")
        login("Nobody", "not-the-right-one")
        entries = client.get("/api/audit").json()["entries"]
        assert [(e["actor_role"], e["actor_name"]) for e in entries if e["entity"] == "project"] == [
            ("chief", None), ("fellow", None), ("fellow", "Ada")]
        sign_ins = [e for e in entries if e["entity"] == "auth"]
        assert [(e["action"], e["actor_name"], e["after"].get("fellow_id")) for e in sign_ins] == [
            ("login_failed", None, None), ("login_failed", None, people["Ada"]), ("login", "Ada", None)]
        assert sign_ins[2]["actor_id"] == people["Ada"]

    def test_the_life_of_a_login(self, client, join, people):
        ada = join("Ada")
        TestOwnPassword().change(ada)
        client.post(f"/api/accounts/{ada.account}/reset")
        client.put(f"/api/fellows/{people['Ada']}", json={"active": False})
        client.delete(f"/api/accounts/{ada.account}")
        entries = client.get("/api/audit?entity=account").json()["entries"]
        assert [(e["action"], e["actor_role"], e["actor_name"]) for e in reversed(entries)] == [
            ("create", "chief", None), ("accept", "fellow", "Ada"), ("password_change", "fellow", "Ada"),
            ("reset", "chief", None), ("update", "chief", None), ("delete", "chief", None)]
        assert set(entries[1]["after"]) == {"id", "fellow_id", "name", "role", "status"}

    def test_the_name_stays_after_the_person_is_gone(self, client, join, people):
        join("Ada").post("/api/projects", json={"title": "x"})
        assert client.delete(f"/api/fellows/{people['Ada']}").status_code == 200
        entry = client.get("/api/audit?entity=project").json()["entries"][0]
        assert (entry["actor_id"], entry["actor_name"]) == (people["Ada"], "Ada")


# ── Acting for somebody else ──────────────────────────
@pytest.fixture
def things(client, people, db_session):
    """One of everything that belongs to Bo, and an open conference."""
    types = {row.key: row.id for row in crud_call.list_shift_types(db_session)}
    db_session.add(Article(id="art", title="A trial", abstract="x", status="in_pool"))
    db_session.commit()

    def made(path, **body):
        response = client.post(path, json=body)
        assert response.status_code == 201, response.text
        return response.json()

    def shift(day, name):
        return made("/api/call/shifts", date=day, shift_type_id=types["weeknight"],
                    fellow_id=people[name])["id"]

    club = made("/api/conferences/series", template="journal_club", trainees_can_schedule=True,
                start_date="2027-01-07", interval_weeks=1)["series"]
    rows = client.get("/api/conferences/sessions", params={"series_id": club["id"]}).json()["sessions"]
    for row, name in zip(rows, ("Ada", "Bo")):
        client.put(f"/api/conferences/sessions/{row['id']}",
                   json={"presenters": [{"fellow_id": people[name]}]})
    span = {"start_date": "2027-02-01", "end_date": "2027-02-02"}
    offered = shift("2027-01-12", "Bo")
    return {
        "club": club["id"], "ada_session": rows[0]["id"], "bo_session": rows[1]["id"],
        "open_session": rows[2]["id"], "open_date": rows[2]["date"],
        "ada_shift": shift("2027-01-11", "Ada"), "bo_shift": shift("2027-01-13", "Bo"),
        "time_off": made("/api/time-off", fellow_id=people["Bo"], **span)["id"],
        "preference": made("/api/call/preferences", fellow_id=people["Bo"], **span)["id"],
        # Offered to Ada: still Bo's request.
        "swap": made("/api/swaps", shift_id=offered, to_fellow_id=people["Ada"])["id"],
    }


SPAN = {"start_date": "2027-03-01", "end_date": "2027-03-02"}
SESSION = "/api/conferences/sessions/{session_id}"
# Every trainee write that belongs to one person: (route, path values, body), as
# Ada would send it to act for Bo. ``bo`` and the names in ``things`` are filled in.
FOR_SOMEBODY_ELSE = [
    (("POST", "/api/time-off"), {}, {"fellow_id": "bo", **SPAN}),
    (("POST", "/api/time-off/{request_id}/cancel"), {"request_id": "time_off"}, {}),
    (("POST", "/api/swaps"), {}, {"shift_id": "bo_shift"}),
    (("POST", "/api/swaps"), {}, {"shift_id": "bo_shift", "to_fellow_id": "ada"}),
    (("POST", "/api/swaps/{request_id}/cancel"), {"request_id": "swap"}, {}),
    (("POST", "/api/call/preferences"), {}, {"fellow_id": "bo", **SPAN}),
    (("DELETE", "/api/call/preferences/{preference_id}"), {"preference_id": "preference"}, {}),
    (("PUT", SESSION), {"session_id": "bo_session"}, {"title": "Mine now"}),
    (("PUT", SESSION), {"session_id": "bo_session"}, {"date": "2027-01-15"}),
    (("PUT", SESSION), {"session_id": "bo_session"}, {"presenters": [{"fellow_id": "ada"}]}),
    (("PUT", SESSION), {"session_id": "bo_session"}, {"presenters": [{"name": "Ada"}]}),
    (("PUT", SESSION), {"session_id": "open_session"}, {"presenters": [{"fellow_id": "bo"}]}),
    (("PUT", SESSION), {"session_id": "open_session"}, {"presenters": [{"fellow_id": "ada"}]}),
    (("POST", "/api/conferences/sessions"), {},
     {"series_id": "club", "dates": ["2027-01-20"], "presenters": [{"fellow_id": "bo"}]}),
    (("POST", "/api/conferences/sessions"), {},
     {"series_id": "club", "dates": ["2027-01-20"], "presenters": [{"name": "bo"}]}),
    (("POST", "/api/conferences/sessions"), {},
     {"series_id": "club", "dates": ["2027-01-20"], "presenters": [{"name": "A guest"}]}),
    (("POST", "/api/conferences/sessions"), {}, {"series_id": "club", "dates": ["2027-01-20"]}),
    (("POST", "/api/schedule"), {}, {"fellow_name": "Bo", "date": "2027-01-20"}),
    (("POST", "/api/schedule"), {}, {"fellow_name": "Ada", "date": "open_date"}),
    (("PUT", "/api/schedule/{presentation_id}"), {"presentation_id": "bo_session"},
     {"fellow_name": "Ada"}),
    (("PUT", "/api/schedule/{presentation_id}"), {"presentation_id": "bo_session"},
     {"article_id": "art"}),
]
# Open to every trainee: the library and the project board belong to the program.
NOBODYS = {
    ("PUT", "/api/articles/{article_id}"), ("POST", "/api/articles/upload"),
    ("POST", "/api/articles/{article_id}/labels"),
    ("DELETE", "/api/articles/{article_id}/labels/{label_id}"),
    ("POST", "/api/articles/{article_id}/summaries"),
    ("POST", "/api/projects"), ("PUT", "/api/projects/{project_id}"),
    ("DELETE", "/api/projects/{project_id}"), ("PUT", "/api/projects/{project_id}/contributors"),
    ("POST", "/api/projects/{project_id}/move"), ("POST", "/api/projects/{project_id}/tasks"),
    ("PUT", "/api/projects/{project_id}/tasks/order"),
    ("PUT", "/api/projects/{project_id}/tasks/{task_id}"),
    ("DELETE", "/api/projects/{project_id}/tasks/{task_id}"),
    ("POST", "/api/documents/files"),
}
# Takes nobody's id: it is always the caller's own.
ALWAYS_OWN = {("POST", "/api/auth/password")}


def test_every_trainee_write_is_attacked_below():
    assert {route for route, _, _ in FOR_SOMEBODY_ELSE} | NOBODYS | ALWAYS_OWN == (
        access_policy.FELLOW_WRITE_ROUTES)


def state(client):
    """Everything a trainee's writes could change, as the chief sees it."""
    return {path: client.get(path).json() for path in (
        "/api/time-off", "/api/swaps", "/api/call/preferences", "/api/call/shifts",
        "/api/conferences/series", "/api/conferences/sessions")}


class TestActingForOthers:
    def send(self, who, route, values, body, things, people):
        names = {**things, "ada": people["Ada"], "bo": people["Bo"]}

        def fill(value):
            if isinstance(value, dict):
                return {key: item if key == "name" else fill(item) for key, item in value.items()}
            if isinstance(value, list):
                return [fill(item) for item in value]
            return names.get(value, value)

        method, path = route
        for key, value in values.items():
            path = path.replace("{%s}" % key, names[value])
        return who.request(method, path, json=fill(body))

    @pytest.mark.parametrize("route,values,body", FOR_SOMEBODY_ELSE)
    def test_refused_with_an_own_login(self, client, join, people, things, route, values, body):
        ada, before = join("Ada"), state(client)
        response = self.send(ada, route, values, body, things, people)
        assert response.status_code == 403, response.text
        assert state(client) == before

    @pytest.mark.parametrize("route,values,body", FOR_SOMEBODY_ELSE)
    def test_the_same_is_fine_for_the_shared_login_and_chiefs(
            self, client, fellow_client, join, people, things, route, values, body):
        """As before, and proof that nothing else refuses the requests above."""
        for who in (fellow_client, join("Ada", "chief")):
            response = self.send(who, route, values, body, things, people)
            # The second one finds some of it done already.
            assert response.status_code in ((200, 201) if who is fellow_client else (200, 201, 404, 409))

    def test_their_own_things(self, client, join, people, things):
        ada, me = join("Ada"), people["Ada"]

        def ok(method, path, status=200, **body):
            response = ada.request(method, path, json=body)
            assert response.status_code == status, response.text
            return response.json()

        off = ok("POST", "/api/time-off", 201, fellow_id=me, **SPAN)["id"]
        ok("POST", f"/api/time-off/{off}/cancel")
        wish = ok("POST", "/api/call/preferences", 201, fellow_id=me, **SPAN)["id"]
        ok("DELETE", f"/api/call/preferences/{wish}")
        swap = ok("POST", "/api/swaps", 201, shift_id=things["ada_shift"], to_fellow_id=people["Bo"])["id"]
        ok("POST", f"/api/swaps/{swap}/cancel")
        mine = f"/api/conferences/sessions/{things['ada_session']}"
        ok("PUT", mine, title="Topic", links=[{"title": "S", "url": "https://x.example"}])
        ok("PUT", mine, title=None, date="2027-01-08",
           presenters=[{"fellow_id": me}, {"name": "Dr. Guest"}])
        added = ok("POST", "/api/conferences/sessions", 201, series_id=things["club"],
                   dates=["2027-01-20"], presenters=[{"name": " ada "}])["sessions"][0]
        assert added["presenters"][0]["fellow_id"] == me
        ok("POST", "/api/schedule", 201, fellow_name="Ada", date="2027-01-22")
        ok("PUT", f"/api/schedule/{things['ada_session']}", article_id="art")
        approved = ok("POST", "/api/time-off", 201, fellow_id=me, **SPAN)["id"]
        client.post(f"/api/time-off/{approved}/decide", json={"decision": "approved"})
        assert ada.post(f"/api/time-off/{approved}/cancel").status_code == 403

    def test_the_switches_still_apply(self, client, join, things):
        ada = join("Ada")
        url = f"/api/conferences/sessions/{things['ada_session']}"
        series = f"/api/conferences/series/{things['club']}"
        fields = {"title": "Topic"}, {"date": "2027-01-08"}, {"presenters": [{"name": "Guest"}]}
        client.put(series, json={"trainees_can_schedule": False})
        assert [ada.put(url, json=body).status_code for body in fields] == [200, 403, 403]
        client.put(series, json={"trainees_can_edit": False})
        assert [ada.put(url, json=body).status_code for body in fields] == [403, 403, 403]
        assert ada.put(url, json={"note": "x"}).status_code == 403

    def test_can_edit_tells_the_screen_the_truth(self, client, fellow_client, join, things):
        ada = join("Ada")

        def fields(who, name):
            return who.get(f"/api/conferences/sessions/{things[name]}").json()["can_edit"]

        everything = ["article_ids", "date", "links", "presenters", "title"]
        assert fields(ada, "ada_session") == everything
        assert fields(ada, "bo_session") == fields(ada, "open_session") == []
        assert fields(fellow_client, "bo_session") == everything
        client.put(f"/api/conferences/series/{things['club']}", json={"trainees_can_schedule": False})
        assert fields(ada, "ada_session") == ["article_ids", "links", "title"]

    def test_a_chiefs_route_stays_a_chiefs_route(self, join):
        """The own login of a trainee opens exactly what the shared one does."""
        ada = join("Ada")
        for method, path in all_routes(app):
            if (method != "GET" and (method, path) not in access_policy.FELLOW_WRITE_ROUTES
                    and (method, path) not in access_policy.PUBLIC_ROUTES):
                assert ada.request(method, concrete_path(path)).status_code == 403, (method, path)

    def test_draft_months_stay_hidden(self, client, join, things):
        ada, boss = join("Ada"), join("Bo", "chief")
        client.put("/api/call/months/2027/1", json={"status": "draft"})
        assert ada.get("/api/call/shifts").json()["shifts"] == []
        assert ada.post("/api/swaps", json={"shift_id": things["ada_shift"]}).status_code == 404
        assert len(boss.get("/api/call/shifts").json()["shifts"]) == 3
