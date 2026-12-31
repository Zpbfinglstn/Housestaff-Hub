"""Regression tests for the 1.0 security review: Demo Mode, uploads, AI Assist."""

import asyncio
import http.client
import io
import re
import socket
import tarfile
import threading
import time
from types import SimpleNamespace

import pytest
import uvicorn

import database
from helpers import CSRF
from main import app
from models import Article, Label
from services import ai_client, ai_config, ai_summaries, demo, storage, upload_limits, uploads
from services.backup import BackupError, restore_backup

DOCUMENT = {**CSRF, "X-Acknowledged": "no-protected-patient-information", "X-File-Name": "a.bin"}


@pytest.fixture(autouse=True)
def _clean(db_session):
    yield
    for demo_id in list(database.demo_engines):
        demo.close(demo_id)
    for path in storage.library_dir().iterdir():
        path.unlink()


# ── Demo Mode behind a reverse proxy ──────────────────
class TestOneConnectionForSeveralPeople:
    """A reverse proxy sends the requests of different people over one connection."""

    @pytest.fixture(params=["auto", "asyncio"])  # auto: uvloop, as in the container
    def port(self, request):
        before = asyncio.get_event_loop_policy()
        asyncio.set_event_loop_policy(None)  # uvicorn sets uvloop's for the whole process
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        running = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=port, log_level="critical", lifespan="off",
            loop=request.param))
        thread = threading.Thread(target=running.run, daemon=True)
        thread.start()
        while not running.started:
            time.sleep(0.01)
        yield port
        running.should_exit = True
        thread.join(10)
        asyncio.set_event_loop_policy(before)

    @staticmethod
    def _cookie(client):
        return f"session={client.cookies['session']}"

    def test_a_large_demo_upload_does_not_lend_its_demo_to_the_next_request(
            self, port, client, fellow_client):
        assert client.post("/api/demo/enter").status_code == 200
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)

        def ask(method, path, cookie, body=None, headers=None):
            connection.request(method, path, body, {"Cookie": cookie, **(headers or {})})
            answer = connection.getresponse()
            return answer.status, answer.read()

        status, body = ask("POST", "/api/documents/files", self._cookie(client),
                           b"\0" * (8 * 1024 * 1024), DOCUMENT)
        assert status == 201, body
        status, body = ask("GET", "/api/fellows", self._cookie(fellow_client))
        assert status == 200, body
        assert b"Faux" not in body

        demo.close(next(iter(database.demo_engines)))
        status, body = ask("GET", "/api/fellows", self._cookie(fellow_client))
        assert status == 200, body
        connection.close()

    def test_nor_does_a_request_that_waited_behind_one_of_the_demo(self, port, client, fellow_client):
        assert client.post("/api/demo/enter").status_code == 200
        with socket.create_connection(("127.0.0.1", port), timeout=30) as connection:
            connection.sendall(b"".join(
                f"GET /api/fellows HTTP/1.1\r\nHost: x\r\nCookie: {self._cookie(who)}\r\n{end}\r\n".encode()
                for who, end in ((client, ""), (fellow_client, "Connection: close\r\n"))))
            answer = b""
            while chunk := connection.recv(65536):
                answer += chunk
        assert re.findall(rb"HTTP/1.1 (\d+)", answer) == [b"200", b"200"]
        assert answer.count(b"Faux") and b"Faux" not in answer.rpartition(b"HTTP/1.1 200")[2]


# ── Several uploads at the same moment ────────────────
def test_two_pdfs_at_once_cannot_both_take_the_last_room(monkeypatch):
    content = b"%PDF-" + b"x" * (700 * 1024)
    limits = upload_limits.Limits(file_mb=1, total_mb=1)
    checked, real = threading.Barrier(2, timeout=1), uploads.iter_capped

    def together(file, most):
        try:  # neither writes before both were let in, or one was refused
            checked.wait()
        except threading.BrokenBarrierError:
            pass
        yield from real(file, most)

    monkeypatch.setattr(uploads, "iter_capped", together)
    results = []

    def send():
        try:
            results.append(uploads.receive_pdf(
                SimpleNamespace(filename="a.pdf", file=io.BytesIO(content)), limits))
        except Exception as error:
            results.append(getattr(error, "status_code", error))

    threads = [threading.Thread(target=send) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert 507 in results, results
    stored = [path.read_bytes() for path in storage.library_dir().iterdir()]
    assert stored == [content]


# ── What a trainee can make the program pay for ───────
def test_trainees_cannot_buy_labels_without_end(client, fellow_client, db_session, monkeypatch):
    asked = []

    def answer(*_args, **_options):
        asked.append(1)
        return ai_client.Answer('["Alpha"]', "m", False)

    config = ai_client.AiConfig(provider="custom", base_url="http://127.0.0.1:9/v1", model="m")
    monkeypatch.setattr(ai_config, "active", lambda db: config)
    monkeypatch.setattr(ai_client, "complete", answer)
    now = [time.monotonic()]
    monkeypatch.setattr("services.throttle.time.monotonic", lambda: now[0])
    article_id = "00000000-0000-4000-8000-000000000000"
    db_session.add_all([Label(name="Alpha"), Article(id=article_id, title="A", abstract="B")])
    db_session.commit()

    def rename(who, title):
        response = who.put(f"/api/articles/{article_id}", json={"title": title})
        assert response.status_code == 200, response.text

    for hour in range(4):
        for number in range(90):  # below the limit for an hour
            now[0] += 1
            rename(fellow_client, f"Title {hour} {number}")
        now[0] += 3600
    assert len(asked) == 200
    rename(client, "By a chief")
    assert len(asked) == 201


# ── A backup somebody prepared ────────────────────────
@pytest.mark.parametrize("name, kind", [
    ("documents/../ai_key.json", tarfile.REGTYPE), ("ai_key.json", tarfile.REGTYPE),
    ("documents/" + "a" * 32 + ".held", tarfile.REGTYPE), ("demo/x/app.db", tarfile.REGTYPE),
    ("documents/" + "a" * 32 + "\n", tarfile.REGTYPE), ("documents", tarfile.SYMTYPE),
    ("documents/" + "a" * 32, tarfile.SYMTYPE), ("documents/" + "a" * 32, tarfile.LNKTYPE),
])
def test_a_hostile_archive_changes_nothing(tmp_path, name, kind):
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as tar:
        member = tarfile.TarInfo(name)
        member.type, member.linkname = kind, "/etc/passwd"
        tar.addfile(member)
    packed.seek(0)
    data = tmp_path / "data"
    data.mkdir()
    (data / "ai_key.json").write_text("kept")
    with pytest.raises(BackupError, match="refusing archive"):
        restore_backup(packed, data)
    assert [path.name for path in tmp_path.rglob("*")] == ["data", "ai_key.json"]
    assert (data / "ai_key.json").read_text() == "kept"


# ── Nothing slow in the app's own process ─────────────
def test_an_answer_of_blank_lines_does_not_stop_the_app():
    started = time.process_time()
    assert ai_summaries._plain_text("a\n  * b" + "\n" * 19_000 + "c").startswith("a\n  - b")
    assert time.process_time() - started < 0.5
