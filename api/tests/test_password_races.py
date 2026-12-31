"""Many password checks at once, and a password that changes during a sign-in."""

import asyncio
import json
import threading
from types import SimpleNamespace

import httpx
import pytest

from crud import accounts as crud_accounts
from database import SessionLocal
from helpers import BASE_URL, CHIEF_PASSWORD, CSRF, old_hash
from main import app
from models import Account, AuthCredential
from routers import auth, backup_download, settings
from services import auth_service
from test_accounts import PASSWORD, invite, join, login, people  # noqa: F401 - fixtures

NEW_PASSWORD = "copper-meadow-signal-88"
WRONG = {"password": "wrong-wrong-wrong"}


# ── The old password opens no session once it was changed ─
class TestChangedDuringSignIn:
    @staticmethod
    def _during(monkeypatch, moment: str, change) -> list:
        """Run ``change`` once, while the hash is renewed or just before the session."""
        done = []

        def once():
            if not done:
                done.append(True)
                with SessionLocal() as db:
                    change(db)

        where, name = {"renewal": (auth_service, "_renew_hash"),
                       "log": (auth, "record_change")}[moment]
        real = getattr(where, name)
        monkeypatch.setattr(where, name, lambda *args, **kw: (once(), real(*args, **kw))[1])
        return done

    @pytest.mark.parametrize("moment", ["renewal", "log"])
    def test_a_shared_password(self, anon_client, db_session, monkeypatch, moment):
        db_session.query(AuthCredential).filter_by(role="chief").one().password_hash = old_hash(CHIEF_PASSWORD)
        db_session.commit()
        done = self._during(monkeypatch, moment, lambda db: auth_service.set_password(
            db, "chief", NEW_PASSWORD))
        anon_client.post("/api/auth/login", json={"password": CHIEF_PASSWORD})
        assert done and anon_client.get("/api/settings").status_code == 401
        monkeypatch.undo()
        assert anon_client.post("/api/auth/login", json={"password": CHIEF_PASSWORD}).status_code == 401
        assert anon_client.post("/api/auth/login", json={"password": NEW_PASSWORD}).status_code == 200
        assert anon_client.get("/api/settings").status_code == 200

    @pytest.mark.parametrize("moment", ["renewal", "log"])
    def test_an_own_password(self, join, db_session, monkeypatch, moment):  # noqa: F811
        ada = join("Ada")
        db_session.get(Account, ada.account).password_hash = old_hash(PASSWORD)
        db_session.commit()
        done = self._during(monkeypatch, moment, lambda db: crud_accounts.change_password(
            db, db.get(Account, ada.account), NEW_PASSWORD))
        token = login("Ada").cookies.get(auth_service.SESSION_COOKIE)
        assert done and token
        with SessionLocal() as db:
            assert auth_service.session_caller(db, token) is None
        monkeypatch.undo()
        assert login("Ada").status_code == 401
        assert login("Ada", NEW_PASSWORD).status_code == 200


# ── A flood of sign-ins ───────────────────────────────
def _visitor(address: str, **options) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(address, 1)),
                             base_url=BASE_URL, headers=CSRF, **options)


class TestFlood:
    def test_the_rest_of_the_app_goes_on(self, db_session, monkeypatch):
        """Waiting password checks must not use up the threads and connections."""
        token = auth_service.issue_token(db_session, "chief")
        db_session.close()
        go_on, busy = threading.Event(), threading.Semaphore(0)

        def stuck(*_):
            busy.release()
            go_on.wait(30)
            return False

        monkeypatch.setattr(auth_service, "HASHER", SimpleNamespace(hash=stuck, verify=stuck))

        async def scene():
            strangers = [_visitor(f"203.0.113.{number}") for number in range(6)]
            flood = [asyncio.create_task(stranger.post("/api/auth/login", json=WRONG))
                     for stranger in strangers for _ in range(10)]
            try:
                async with asyncio.timeout(10):
                    while not busy.acquire(blocking=False):
                        await asyncio.sleep(0.01)
                await asyncio.sleep(0.3)  # let all of them get as far as they can
                async with _visitor("198.51.100.1", cookies={"session": token}) as chief:
                    page = await asyncio.wait_for(chief.get("/api/settings"), 10)
            finally:
                go_on.set()
                answers = await asyncio.gather(*flood, return_exceptions=True)
                for stranger in strangers:
                    await stranger.aclose()
            assert page.status_code == 200
            assert [answer.status_code for answer in answers] == [401] * 60

        asyncio.run(scene())

    def test_who_signed_in_before_does_not_queue_behind_strangers(self, db_session, monkeypatch):
        known = "198.51.100.1"
        auth_service.login_limiter.release(auth_service.login_limiter.reserve(known))
        go_on = threading.Event()
        real = auth_service.authenticate

        def stuck(db, password):
            if password == WRONG["password"]:
                go_on.wait(30)
            return real(db, password)

        monkeypatch.setattr(auth_service, "authenticate", stuck)

        async def scene():
            async with _visitor("203.0.113.1") as stranger, _visitor(known) as chief:
                flood = [asyncio.create_task(stranger.post("/api/auth/login", json=WRONG))
                         for _ in range(10)]
                try:
                    await asyncio.sleep(0.2)
                    answer = await asyncio.wait_for(
                        chief.post("/api/auth/login", json={"password": CHIEF_PASSWORD}), 10)
                finally:
                    go_on.set()
                    await asyncio.gather(*flood, return_exceptions=True)
                assert answer.status_code == 200

        asyncio.run(scene())

    def test_a_slow_sender_holds_no_turn(self, db_session):
        async def scene():
            never = asyncio.Event()

            async def dripping():
                yield b'{"password": '
                await never.wait()

            async with _visitor("203.0.113.1") as slow, _visitor("203.0.113.2") as other:
                held = [asyncio.create_task(slow.post(
                    "/api/auth/login", content=dripping(), headers={"Content-Type": "application/json"}))
                    for _ in range(5)]
                try:
                    await asyncio.sleep(0.2)
                    answer = await asyncio.wait_for(other.post(
                        "/api/auth/login", content=json.dumps({"password": CHIEF_PASSWORD}),
                        headers={"Content-Type": "application/json"}), 10)
                finally:
                    for task in held:
                        task.cancel()
                    await asyncio.gather(*held, return_exceptions=True)
                assert answer.status_code == 200

        asyncio.run(scene())

    def test_every_route_with_a_password_waits_in_line(self):
        waiting = {route.path for module in (auth, settings, backup_download)
                   for route in module.router.routes if auth.password_turn in route.dependencies}
        assert waiting == {"/login", "/invite/accept", "/password", "/setup", "/backup"}
        for module in (auth, settings):  # both have a "/password"
            assert any(route.path == "/password" and auth.password_turn in route.dependencies
                       for route in module.router.routes)
