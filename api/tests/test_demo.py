"""Demo Mode: made-up data for one chief's browser, and the real data out of reach."""

import asyncio
import re
import time
import uuid
from datetime import timedelta
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

import database
from config import settings
from conftest import _make_client
from database import SessionLocal
from helpers import BASE_URL, CHIEF_PASSWORD, CSRF, all_routes, make_pdf
from main import app
from models import Announcement, AppSetting, AuditLog, Fellow
from services import ai_client, auth_service, clock, demo, seed_demo, storage

PLAIN = "switched off in Demo Mode"
UPLOAD = {"X-Acknowledged": "no-protected-patient-information", "X-File-Name": "plan.txt"}


@pytest.fixture(autouse=True)
def _no_demo_left(db_session):
    yield
    for demo_id in list(database.demo_engines):
        demo.close(demo_id)
    for folder in (storage.library_dir(), storage.documents_dir()):
        for path in folder.iterdir():
            path.unlink()


@pytest.fixture
def real(db_session):
    """A program with data of every kind, and what all of its files hold."""
    seed_demo.seed_demo(db_session)
    db_session.query(Fellow).filter_by(name="Avery Faux").update({"name": "Real Person"})
    db_session.commit()
    db_session.close()
    return files()


def files() -> dict[str, bytes]:
    """Every byte of the real data: database, uploads, documents and keys."""
    root = Path(settings.DATA_DIR)
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and storage.demos_dir() not in path.parents}


def enter(client) -> str:
    response = client.post("/api/demo/enter")
    assert response.status_code == 200, response.text
    return jwt.decode(client.cookies["session"], options={"verify_signature": False})["demo"]


def names(client) -> set[str]:
    return {person["name"] for person in client.get("/api/fellows").json()["fellows"]}


def token(**claims) -> str:
    """A session signed with the right key, as only this server can."""
    with SessionLocal() as db:
        real_one = auth_service.issue_token(db, claims.pop("role", "chief"))
    key = auth_service.get_secret_key()
    return jwt.encode({**jwt.decode(real_one, key, algorithms=["HS256"]), **claims}, key, "HS256")


def with_token(value: str) -> TestClient:
    client = TestClient(app, base_url=BASE_URL, headers=CSRF)
    client.cookies.set("session", value, domain="testserver.local")
    return client


# ── Isolation ─────────────────────────────────────────
class TestRealDataIsUntouched:
    def test_by_everyday_work(self, client, real):
        """Writes that succeed, of every kind that stores something."""
        enter(client)
        entered = files()
        assert entered == real  # entering itself writes nothing either
        assert "Real Person" not in names(client)

        def ok(response, status=(200, 201, 202)):
            assert response.status_code in status, response.text
            return response.json()

        person = ok(client.post("/api/fellows", json={"name": "New Demo Person", "role": "fellow"}))
        day = (clock.today() + timedelta(days=70)).isoformat()
        kinds = ok(client.get("/api/call/shift-types"))["shift_types"]
        ok(client.post("/api/call/shifts", json={
            "date": day, "shift_type_id": kinds[0]["id"], "fellow_id": person["id"]}), (201, 422))
        ok(client.post("/api/announcements", json={"title": "Hello", "body": "Demo"}))
        pending = ok(client.get("/api/time-off", params={"status": "pending"}))["time_off"]
        ok(client.post(f"/api/time-off/{pending[0]['id']}/decide", json={"decision": "approved"}))
        for key, value in (("program_name", "Another name"), ("trainee_word", "resident"),
                           ("backup_enabled", False), ("final_training_level", 4),
                           ("trainee_document_uploads", True)):
            ok(client.put(f"/api/settings/{key}", json={"value": value}))
        # The library: a file, an article with it, and both gone again.
        pdf = ok(client.post("/api/articles/upload", files={"file": ("a.pdf", make_pdf())}))
        article = ok(client.put(f"/api/articles/{uuid.uuid4()}", json={
            "title": "Sepsis", "abstract": "Text", "pdf_url": pdf["pdf_url"]}))
        assert client.get(pdf["pdf_url"]).content.startswith(b"%PDF")
        ok(client.delete(f"/api/articles/{article['id']}"))
        # Documents: one that is fine, one on hold that is released, one deleted.
        url = "/api/documents/files"
        ok(client.post(url, content=b"A plan", headers=UPLOAD))
        held = ok(client.post(url, content=b"MRN: 12345678", headers=UPLOAD))["held"]
        ok(client.post(f"{url}/{held['id']}/release"))
        ok(client.delete(f"{url}/{held['id']}"))
        ok(client.post("/api/documents/folders", json={"name": "New", "parent_id": None}))

        assert files() == real
        log = client.get("/api/audit").json()
        assert log["total"] > 50  # the demo has a change log of its own
        assert client.get("/api/auth/verify").json()["program_name"] == "Another name"

    @pytest.mark.parametrize("whose", ["real", "demo"])
    def test_by_any_route(self, client, real, whose):
        """Every write the app has, on ids from the real data and from the demo."""
        demo_id = enter(client)
        with storage.use_demo(demo_id if whose == "demo" else None), SessionLocal() as db:
            ids = {name: db.execute(table.select()).first()[0]
                   for name, table in database.Base.metadata.tables.items()
                   if db.execute(table.select()).first()}
        assert len(ids) >= 25
        tables = {
            "article_id": "articles", "label_id": "labels", "project_id": "projects",
            "task_id": "tasks", "folder_id": "document_folders", "file_id": "document_files",
            "shift_id": "call_shifts", "series_id": "conference_series", "run_id": "autofill_runs",
            "session_id": "conference_sessions", "payback_id": "paybacks", "week_id": "backup_weeks",
            "group_id": "trainee_groups", "fellow_id": "fellows", "resource_id": "resources",
            "announcement_id": "announcements", "preference_id": "call_preferences",
            "shift_type_id": "shift_types", "event_id": "conference_sessions",
            "presentation_id": "conference_sessions"}
        reached, called = set(), 0
        for method, path in all_routes(app):
            if method == "GET" or not path.startswith("/api/"):
                continue
            # These two act on the session; the rest is for people who are signed out.
            if (method, path) in demo.REAL_ROUTES or path in (
                    "/api/auth/login", "/api/auth/logout", "/api/auth/setup",
                    "/api/auth/invite/check", "/api/auth/invite/accept"):
                continue
            concrete = path
            for name in re.findall(r"{(\w+)}", path):
                table = tables.get(name) or (
                    "swap_requests" if "swaps" in path else "time_off" if "time-off" in path else None)
                concrete = concrete.replace(f"{{{name}}}", ids[table] if table else "2027")
            response = client.request(method, concrete, json={})
            called += 1
            assert response.status_code < 500, (method, path, response.text)
            if response.is_success:
                reached.add(path)
            assert files() == real, (method, path)
        assert called >= 90
        if whose == "demo":  # it did change something there
            assert len(reached) >= 15, reached

    def test_files_moved_by_the_environment(self, client, real, tmp_path, monkeypatch):
        """UPLOAD_DIR outside DATA_DIR must not be used by the demo."""
        monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
        enter(client)
        client.post("/api/articles/upload", files={"file": ("a.pdf", make_pdf())})
        assert list(tmp_path.iterdir()) == []

    def test_backups_leave_the_demo_out(self, client, real, tmp_path):
        import tarfile

        from services.backup import create_backup

        enter(client)
        with tarfile.open(create_backup(settings.DATA_DIR, tmp_path)) as archive:
            assert not [name for name in archive.getnames() if "demo" in name]


# ── Who gets in ───────────────────────────────────────
class TestWhoGetsIn:
    def test_not_trainees_and_not_visitors(self, fellow_client, anon_client):
        assert fellow_client.post("/api/demo/enter").status_code == 403
        assert anon_client.post("/api/demo/enter").status_code == 401
        assert not database.demo_engines and not storage.demos_dir().exists() or not list(
            storage.demos_dir().iterdir())
        assert fellow_client.get("/api/auth/verify").json()["demo_available"] is False

    def test_only_this_browser(self, client, fellow_client, real):
        colleague = _make_client("chief")
        enter(client)
        assert "Real Person" not in names(client)
        for other in (colleague, fellow_client):
            assert "Real Person" in names(other)
            assert other.get("/api/auth/verify").json()["demo"] is False

    def test_a_forged_flag_is_ignored(self, client, fellow_client, real):
        demo_id = enter(client)
        # As a cookie, a parameter or a header it opens nothing.
        fellow_client.cookies.set("demo", demo_id, domain="testserver.local")
        assert "Real Person" in {p["name"] for p in fellow_client.get(
            "/api/fellows", params={"demo": demo_id}).json()["fellows"]}
        assert fellow_client.get("/api/fellows", headers={demo.HEADER: "on"}).status_code == 409
        # Even a correctly signed trainee session cannot be in a demo.
        assert "Real Person" in names(with_token(token(role="fellow", demo=demo_id)))
        # Changed without the key it is no session at all.
        forged = jwt.encode({**jwt.decode(client.cookies["session"], options={
            "verify_signature": False}), "demo": demo_id}, "x" * 48, "HS256")
        assert with_token(forged).get("/api/fellows").status_code == 401

    @pytest.mark.parametrize("name", [uuid.uuid4().hex, "..", "../..", "", 7, ["x"], {"a": 1}])
    def test_a_demo_that_does_not_exist_opens_nothing(self, real, name):
        client = with_token(token(demo=name))
        response = client.post("/api/announcements", json={"title": "Lost", "body": "Lost"})
        if name == "":
            return  # the same as none
        assert response.status_code == 409 and response.headers[demo.HEADER] == "ended"
        assert client.post("/api/demo/exit").status_code == 200
        assert files() == real
        assert "Real Person" in names(client)

    def test_with_an_own_login(self, client, real, db_session):
        """The person is not part of the sample data, and is back afterwards."""
        person = db_session.query(Fellow).filter_by(name="Real Person").one()
        code = client.post("/api/accounts", json={
            "fellow_ids": [person.id], "role": "chief"}).json()["invites"][0]["code"]
        own = TestClient(app, base_url=BASE_URL, headers=CSRF)
        assert own.post("/api/auth/invite/accept", json={
            "code": code, "password": "lantern-otter-granite-9"}).status_code == 200
        demo_id = enter(own)
        assert own.get("/api/auth/verify").json()["person_name"] is None
        own.post("/api/announcements", json={"title": "Hello", "body": "Demo"})
        with storage.use_demo(demo_id), SessionLocal() as db:
            assert not db.query(AuditLog).filter(AuditLog.actor_name.is_not(None)).count()
        own.post("/api/demo/exit")
        assert own.get("/api/auth/verify").json()["person_name"] == "Real Person"

    def test_the_session_is_checked_against_the_real_data(self, client, real):
        enter(client)
        with SessionLocal() as db:
            auth_service.end_shared_sessions(db, "chief")
            db.commit()
        assert client.get("/api/fellows").status_code == 401

    def test_signing_in_is_always_real(self, client, real):
        enter(client)
        answer = client.post("/api/auth/login", json={"password": CHIEF_PASSWORD}).json()
        assert answer["demo"] is False and "Real Person" in names(client)

    def test_the_session_does_not_live_longer(self, client):
        def ends():
            return jwt.decode(client.cookies["session"], options={"verify_signature": False})["exp"]

        soon = int(time.time()) + 600
        client.cookies.clear()
        client.cookies.set("session", token(exp=soon), domain="testserver.local")
        enter(client)
        assert ends() == soon
        client.post("/api/demo/exit")
        assert ends() == soon


# ── Entering and leaving ──────────────────────────────
class TestEnterAndLeave:
    def test_there_and_back(self, client, real):
        assert client.get("/api/auth/verify").json()["demo_available"] is True
        demo_id = enter(client)
        inside = client.get("/api/auth/verify").json()
        assert inside["demo"] is True and inside["demo_available"] is False
        assert inside["program_name"] == "Demo Program"
        assert client.post("/api/demo/exit").status_code == 200
        assert not (storage.demos_dir() / demo_id).exists() and demo_id not in database.demo_engines
        assert client.get("/api/auth/verify").json()["demo"] is False
        assert "Real Person" in names(client) and files() == real

    def test_every_entry_starts_afresh(self, client):
        first = enter(client)
        client.post("/api/fellows", json={"name": "New Demo Person", "role": "fellow"})
        assert "New Demo Person" in names(client)
        second = enter(client)
        assert first != second and "New Demo Person" not in names(client)
        assert [path.name for path in storage.demos_dir().iterdir()] == [second]

    def test_it_speaks_the_words_of_the_program(self, client, db_session):
        client.put("/api/settings/trainee_word", json={"value": "resident"})
        enter(client)
        assert client.get("/api/auth/verify").json()["trainee_word"] == "resident"

    def test_another_tab(self, client, real):
        """A page never writes to the data it is not showing."""
        body = {"title": "Lost", "body": "Lost"}
        on, off = {demo.HEADER: "on"}, {demo.HEADER: "off"}
        assert client.post("/api/announcements", json=body, headers=on).status_code == 409
        assert files() == real
        demo_id = enter(client)
        response = client.post("/api/announcements", json=body, headers=off)
        assert response.status_code == 409 and response.headers[demo.HEADER] == "changed"
        with storage.use_demo(demo_id), SessionLocal() as db:
            assert not db.query(Announcement).filter_by(title="Lost").count()
        assert client.post("/api/announcements", json=body, headers=on).status_code == 201
        assert client.get("/api/auth/verify", headers=off).status_code == 200

    def test_few_at_once_and_none_for_ever(self, client, monkeypatch):
        chiefs = [_make_client("chief") for _ in range(demo.MOST_AT_ONCE + 1)]
        ids = [enter(chief) for chief in chiefs]
        assert set(database.demo_engines) == set(ids[1:])
        assert {path.name for path in storage.demos_dir().iterdir()} == set(ids[1:])
        assert chiefs[0].get("/api/fellows").headers[demo.HEADER] == "ended"
        (storage.demos_dir() / "left-by-a-crash").mkdir()
        monkeypatch.setattr(demo, "LONGEST", -1)
        demo.remove_old()
        assert not database.demo_engines and not list(storage.demos_dir().iterdir())

    def test_a_failure_leaves_nothing_behind(self, client, real, monkeypatch):
        monkeypatch.setattr(seed_demo, "_seed_projects", lambda *_: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            demo.create("fellow")
        assert not database.demo_engines and not list(storage.demos_dir().iterdir())
        assert files() == real and storage.demo_id() is None

    def test_the_daily_work_is_for_the_real_data(self, client, db_session):
        """It starts outside any request, also while somebody is in a demo."""
        from services import conference_upkeep

        demo_id = enter(client)
        held = client.post("/api/documents/files", content=b"MRN: 12345678", headers=UPLOAD).json()
        seen = []

        async def one_day():
            seen.append(storage.demo_id())
            conference_upkeep.purge_documents()

        asyncio.run(one_day())
        assert seen == [None]
        assert (storage.demos_dir() / demo_id / "documents").is_dir()
        assert [row["id"] for row in client.get("/api/documents").json()["held"]] == [
            held["held"]["id"]]


# ── What is refused inside ────────────────────────────
class TestRefused:
    @pytest.mark.parametrize("method, path", [
        ("POST", "/api/accounts"), ("PUT", "/api/accounts/x"), ("DELETE", "/api/accounts/x"),
        ("POST", "/api/accounts/x/reset"),
        ("POST", "/api/auth/password"), ("POST", "/api/settings/password"),
        ("POST", "/api/feed/token"), ("DELETE", "/api/feed/token"),
        ("PUT", "/api/settings/ai"), ("DELETE", "/api/settings/ai"),
        ("POST", "/api/settings/ai/test"), ("POST", "/api/settings/ai/models"),
        ("PUT", "/api/settings/ai_labeling_enabled"), ("PUT", "/api/settings/ai_trainee_summaries"),
        ("PUT", "/api/settings/storage"), ("PUT", "/api/settings/demo_mode_button"),
        ("POST", "/api/settings/backup"), ("GET", "/api/settings/backup/x"),
        ("PUT", "/api/settings/shared_fellow_login"), ("PUT", "/api/settings/time_zone"),
        ("PUT", "/api/settings/academic_year_start_month"),
        ("PUT", "/api/settings/something_new")])
    def test_with_a_plain_message(self, client, method, path):
        enter(client)
        zone = settings.TZ
        response = client.request(method, path, json={"value": "false"})
        assert response.status_code == 403 and PLAIN in response.json()["detail"]
        assert settings.TZ == zone

    def test_reading_them_is_fine(self, client):
        enter(client)
        for path in ("/api/settings", "/api/settings/ai", "/api/settings/storage", "/api/accounts",
                     "/api/feed/status"):
            assert client.get(path).status_code == 200

    def test_no_text_goes_to_an_ai_provider(self, client, db_session, monkeypatch):
        """Also when AI Assist is on, from the environment or from Settings."""
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-real")
        monkeypatch.setattr(ai_client, "_request", lambda *_, **__: pytest.fail("asked a provider"))
        assert ai_client.outbound_allowed()
        enter(client)
        article = client.get("/api/articles").json()["articles"][-1]
        overview = client.get(f"/api/articles/{article['id']}/summaries").json()
        assert overview["on"] is False
        assert client.post(f"/api/articles/{article['id']}/summaries",
                           json={"kind": "abstract"}).status_code == 409
        assert client.put(f"/api/articles/{uuid.uuid4()}", json={
            "title": "Sepsis", "abstract": "Antibiotics"}).status_code in (200, 201)

    def test_the_real_calendar_feed_goes_on(self, client, real):
        address = client.post("/api/feed/token").json()["feed_url"]
        enter(client)
        assert client.get("/api/feed/status").json()["exists"] is False
        assert "Real Person" in client.get(address).text


# ── The button ────────────────────────────────────────
class TestTheButton:
    def test_the_setting_hides_and_refuses(self, client):
        url = "/api/settings/demo_mode_button"
        assert client.get(url).json()["value"] == "true"
        client.put(url, json={"value": False})
        assert client.get("/api/auth/verify").json()["demo_available"] is False
        response = client.post("/api/demo/enter")
        assert response.status_code == 403 and "Settings" in response.json()["detail"]
        assert not database.demo_engines
        client.put(url, json={"value": True})
        enter(client)

    def test_an_older_install_has_it_on(self, client, db_session):
        assert not db_session.query(AppSetting).filter_by(key="demo_mode_button").count()
        assert client.get("/api/auth/verify").json()["demo_available"] is True

    def test_not_with_a_full_disk(self, client, monkeypatch):
        monkeypatch.setattr(settings, "MIN_FREE_DISK_MB", 10**9)
        assert client.post("/api/demo/enter").status_code == 507
