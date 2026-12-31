""""Download backup" in Settings: who may, what is in it, and that nothing stays behind."""

import http.client
import io
import json
import os
import re
import socket
import tarfile
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

import database
from conftest import _make_client
from helpers import BASE_URL, CHIEF_PASSWORD, FELLOW_PASSWORD, make_pdf
from main import app
from services import auth_service, backup, backup_download, demo, log_redaction, storage, upload_limits
from services.backup import BackupError, create_backup, restore_backup
from test_accounts import PASSWORD, invite, join, people  # noqa: F401 - fixtures
from test_documents import MRN, _empty_drive, upload  # noqa: F401
from version import VERSION

URL = "/api/settings/backup"


@pytest.fixture(autouse=True)
def _clean(db_session):
    def empty_library():  # other test files leave PDFs there
        for path in storage.library_dir().iterdir():
            path.unlink()

    empty_library()
    yield
    backup_download.stop()
    for demo_id in list(database.demo_engines):
        demo.close(demo_id)
    empty_library()
    assert left() == []


def left() -> list[str]:
    """Temporary folders of downloads; no archive may be anywhere either."""
    root = storage.data_dir()
    return [path.name for path in root.glob(".backup-download-*")] + [
        str(path) for path in root.rglob("*.tar.gz")]


def ask(client, password=CHIEF_PASSWORD):
    return client.post(URL, json={"password": password})


def ticket(client, password=CHIEF_PASSWORD) -> str:
    response = ask(client, password)
    assert response.status_code == 201, response.text
    return response.json()["url"]


def last(client):
    return client.get(URL).json()["last_downloaded_at"]


def log(client) -> list[tuple]:
    entries = client.get("/api/audit", params={"entity": "backup"}).json()["entries"]
    return [(entry["action"], entry["actor_role"], entry["actor_name"]) for entry in reversed(entries)]


def eventually(check) -> bool:
    for _ in range(300):
        if check():
            return True
        time.sleep(0.02)
    return False


# ── The file ──────────────────────────────────────────
class TestTheFile:
    def test_everything_and_no_secrets(self, client, tmp_path):
        client.post("/api/fellows", json={"name": "Ada", "role": "fellow"})
        ready = upload(client, b"Rounds start at 7", "rounds.txt")
        upload(client, MRN.encode(), "held.txt")
        client.post("/api/articles/upload", files={"file": ("a.pdf", make_pdf())})
        (storage.data_dir() / "ai_key.json").write_text("sk-secret")
        assert last(client) is None

        response = client.get(ticket(client))
        (storage.data_dir() / "ai_key.json").unlink()
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/gzip"
        assert response.headers["cache-control"] == "no-store"
        assert re.fullmatch(r'attachment; filename="housestaff-hub-backup-\d{8}T\d{6}Z\.tar\.gz"',
                            response.headers["content-disposition"])
        with tarfile.open(fileobj=io.BytesIO(response.content)) as tar:
            names = tar.getnames()
        with tarfile.open(create_backup(storage.data_dir(), tmp_path)) as tar:
            assert tar.getnames() == names  # the same as the command makes
        assert [name.partition("/")[0] for name in names] == ["app.db", "uploads", "documents"]
        assert left() == [] and last(client) is not None

        # Restoring the downloaded file with the function behind the command.
        (tmp_path / "downloaded.tar.gz").write_bytes(response.content)
        target = tmp_path / "restored"
        restore_backup(tmp_path / "downloaded.tar.gz", target)
        document, = (target / "documents").iterdir()
        assert document.stat().st_size == ready["size_bytes"]
        assert sorted(path.name for path in target.iterdir()) == ["app.db", "documents", "uploads"]

    def test_a_file_deleted_during_the_download_is_left_out(self, client):
        file = upload(client, b"x")
        url = ticket(client)
        client.delete(f"/api/documents/files/{file['id']}")
        response = client.get(url)
        with tarfile.open(fileobj=io.BytesIO(response.content)) as tar:
            assert tar.getnames() == ["app.db"]

    def test_a_failure_in_the_middle_is_not_a_whole_file(self, client, tmp_path, monkeypatch):
        def fail(tar, files):
            raise OSError("a disk error")

        monkeypatch.setattr(backup, "add_files", fail)
        download = backup_download.prepare(storage.data_dir(), ("chief", None))
        received = []
        with pytest.raises(BackupError):
            for block in download.blocks():
                received.append(block)
        download.close()
        assert not download.complete
        with pytest.raises(BackupError):
            restore_backup(io.BytesIO(b"".join(received)), tmp_path / "x")

    def test_the_status(self, client):
        status = client.get(URL).json()
        assert status["downloading"] is False and status["unavailable"] is None
        assert status["size_bytes"] >= (storage.data_dir() / "app.db").stat().st_size
        ticket(client)
        assert client.get(URL).json()["downloading"] is True


# ── Who may ───────────────────────────────────────────
class TestAccess:
    def test_chiefs_only(self, client, fellow_client, anon_client):
        url = ticket(client)
        for who, status in ((fellow_client, 403), (anon_client, 401)):
            assert ask(who).status_code == status
            assert who.get(URL).status_code == status
            assert who.get(url).status_code == status
        assert client.get(url).status_code == 200  # they did not use it up

    @pytest.mark.parametrize("password", ["wrong", "", FELLOW_PASSWORD])
    def test_the_password_again(self, client, password):
        assert ask(client, password).status_code == 403
        assert left() == [] and log(client) == [("refused", "chief", None)]
        assert client.post(URL, json={}).status_code == 422

    def test_guessing_is_limited(self, client):
        for _ in range(auth_service.LoginRateLimiter.CLIENT_LIMIT):
            assert ask(client, "wrong").status_code == 403
        assert ask(client).status_code == 429
        assert left() == []

    def test_with_an_own_login_it_is_the_own_password(self, client, join):  # noqa: F811
        ada = join("Ada", "chief")
        assert ask(ada).status_code == 403
        url = ticket(ada, PASSWORD)
        assert client.get(url).status_code == 404  # somebody else's ticket
        assert ada.get(url).status_code == 200
        assert log(client) == [
            ("refused", "chief", "Ada"), ("start", "chief", "Ada"), ("download", "chief", "Ada")]

    def test_a_ticket_works_once(self, client):
        url = ticket(client)
        assert client.get(url).status_code == 200
        assert client.get(url).status_code == 404
        for wrong in ("x", "ü", "%2e%2e"):
            assert client.get(f"{URL}/{wrong}").status_code == 404

    def test_it_is_not_in_the_log(self):
        assert log_redaction.redact(f"GET {URL}/abc-DEF_1 HTTP/1.1") == f"GET {URL}/[redacted] HTTP/1.1"

    def test_not_in_the_demo(self, client):
        prepared = ticket(client)
        assert client.post("/api/demo/enter").status_code == 200
        for response in (ask(client), client.get(prepared), client.get(f"{URL}/x")):
            assert response.status_code == 403 and "Demo Mode" in response.json()["detail"]
        assert client.get(URL).status_code == 200  # the page can be looked at
        client.post("/api/demo/exit")
        backup_download.stop()
        assert log(client) == []


# ── Disk, and one at a time ───────────────────────────
class TestLimits:
    def test_free_disk_first(self, client, monkeypatch):
        size = (storage.data_dir() / "app.db").stat().st_size
        monkeypatch.setattr(upload_limits, "disk_free", lambda: size - 1)
        response = ask(client)
        assert response.status_code == 507 and "disk space" in response.json()["detail"]
        assert left() == []

    def test_a_copy_that_fails_leaves_nothing(self, client, monkeypatch):
        def full(data_dir, target):
            target.write_bytes(b"half")
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(backup, "copy_database", full)
        assert ask(client).status_code == 507
        assert left() == [] and not backup_download.running()

    def test_one_at_a_time(self, client):
        url = ticket(client)
        assert ask(_make_client("chief")).status_code == 409
        assert len(left()) == 1
        assert client.get(url).status_code == 200
        assert ask(client).status_code == 201

    def test_one_that_never_starts(self, client, monkeypatch):
        monkeypatch.setattr(backup_download, "_LOOK_EVERY", 0.02)
        monkeypatch.setattr(backup_download, "START_WITHIN", 0.1)
        url = ticket(client)
        assert eventually(lambda: not left())
        assert client.get(url).status_code == 404
        assert ask(client).status_code == 201

    def test_one_that_stands_still(self, client, monkeypatch):
        monkeypatch.setattr(backup_download, "_LOOK_EVERY", 0.02)
        monkeypatch.setattr(backup_download, "STALLED_AFTER", 0.1)
        url = ticket(client)
        download = backup_download.take(url.rpartition("/")[2], ("chief", None))
        blocks = download.blocks()
        next(blocks)
        assert eventually(lambda: not left())
        with pytest.raises(BackupError):
            list(blocks)

    def test_left_by_a_crash(self, client):
        ticket(client)
        old = storage.data_dir() / ".backup-download-old"
        old.mkdir()
        (old / "app.db").write_bytes(b"x")
        backup_download.stop()
        assert left() == [old.name]
        with TestClient(app, base_url=BASE_URL):  # a start of the app
            assert left() == []


# ── Over a real connection ────────────────────────────
class TestBrokenOff:
    @pytest.fixture
    def port(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        running = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=port, log_level="critical", lifespan="off"))
        thread = threading.Thread(target=running.run, daemon=True)
        thread.start()
        while not running.started:
            time.sleep(0.01)
        yield port
        running.should_exit = True
        thread.join(10)

    def test_a_cancelled_download_leaves_nothing_and_does_not_count(self, client, port):
        upload(client, os.urandom(20 * 1024 * 1024), "big.bin")
        url = ticket(client)
        cookie = {"Cookie": f"session={client.cookies['session']}"}
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        connection.request("GET", url, headers=cookie)
        response = connection.getresponse()
        assert response.status == 200 and len(response.read(100_000)) == 100_000
        assert len(left()) == 1  # the copy of the database, and no archive
        response.close()
        connection.close()
        assert eventually(lambda: not left() and not backup_download.running())
        time.sleep(0.1)
        assert last(client) is None
        assert [action for action, _, _ in log(client)] == ["start"]

        connection.request("GET", ticket(client), headers=cookie)
        body = connection.getresponse().read()
        with tarfile.open(fileobj=io.BytesIO(body)) as tar:
            assert len(tar.getnames()) == 2
        assert eventually(lambda: last(client))
        connection.close()


# ── The version ───────────────────────────────────────
def test_the_version_is_the_same_everywhere(client, anon_client):
    package = Path(__file__).resolve().parents[2] / "frontend" / "package.json"
    assert json.loads(package.read_text())["version"] == VERSION == app.version
    assert client.get("/api/auth/verify").json()["version"] == VERSION
    for path in ("/health", "/api/auth/methods", "/api/auth/setup"):
        assert VERSION not in anon_client.get(path).text
