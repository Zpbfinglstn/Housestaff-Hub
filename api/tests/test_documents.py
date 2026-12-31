"""The Documents page: folders, uploads, files on hold, and who may see what."""

import os
import re
import tarfile
import threading
import time
from datetime import datetime, timedelta
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

import office_files as office
from crud import documents as crud
from database import SessionLocal
from helpers import BASE_URL, CSRF, all_routes, concrete_path, make_pdf
from main import app
from models import AuditLog, DocumentFile, DocumentFolder
from routers import documents as documents_router
from services import access_policy, document_check, storage, upload_limits
from services.backup import create_backup, restore_backup
from services.conference_upkeep import purge_documents
from services.document_check import Check

ACK = {"X-Acknowledged": documents_router.ACKNOWLEDGED}
MRN = "MRN: 00482913"
SECRET = "00482913"


@pytest.fixture(autouse=True)
def _empty_drive():
    for path in storage.documents_dir().iterdir():
        path.unlink()


@pytest.fixture
def quick(monkeypatch):
    """Skips the real reader where it is not the point; test_document_check.py has it."""
    monkeypatch.setattr(document_check, "check_file", lambda path, extension: Check("clear"))


def send(client, content=b"Policy", name="policy.txt", folder=None, headers=None):
    return client.post(
        "/api/documents/files", params={"folder_id": folder} if folder else None, content=content,
        headers={"X-File-Name": quote(name), **ACK, **(headers or {})})


def upload(client, *args, **kwargs) -> dict:
    response = send(client, *args, **kwargs)
    assert response.status_code == 201, response.text
    return response.json()["file"] or response.json()["held"]


def folder(client, name, parent=None) -> str:
    response = client.post("/api/documents/folders", json={"name": name, "parent_id": parent})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def listing(client) -> dict:
    return client.get("/api/documents").json()


def names(client) -> list[str]:
    return [file["name"] for file in listing(client)["files"]]


def log(client, entity="document") -> list[dict]:
    return client.get("/api/audit", params={"entity": entity}).json()["entries"]


def stored() -> list[str]:
    return sorted(path.name for path in storage.documents_dir().iterdir())


# ── Upload ────────────────────────────────────────────
class TestUpload:
    def test_a_clean_file_for_everybody(self, client, fellow_client):
        content = office.docx("Rounds start at 7")
        file = upload(client, content, "Rounds 2026.docx")
        assert file["check"] == {"status": "clear", "found": [], "notes": []}
        shown = listing(fellow_client)["files"][0]
        assert (shown["name"], shown["size_bytes"]) == ("Rounds 2026.docx", len(content))
        assert re.fullmatch("[0-9a-f]{32}", stored()[0])
        assert storage.documents_dir().stat().st_mode & 0o077 == 0

        got = fellow_client.get(f"/api/documents/files/{file['id']}/download")
        assert got.content == content
        assert got.headers["content-type"] == "application/octet-stream"
        assert got.headers["content-disposition"].startswith("attachment; ")
        assert got.headers["x-content-type-options"] == "nosniff"

    @pytest.mark.parametrize("value", [None, "", "true", "yes"])
    def test_the_box_must_be_ticked(self, client, value):
        headers = {"X-Acknowledged": value} if value is not None else {}
        response = client.post("/api/documents/files", content=b"x",
                               headers={"X-File-Name": "a.txt", **headers})
        assert response.status_code == 422
        assert "protected patient information" in response.json()["detail"]
        assert stored() == [] and log(client) == []

    def test_who_confirmed_which_file_is_recorded(self, client, quick):
        upload(client, name="policy.txt", folder=folder(client, "Policies"))
        entry = log(client)[0]
        assert (entry["action"], entry["actor_role"]) == ("create", "chief")
        assert entry["after"] | {"id": "", "size_bytes": 0} == {
            "id": "", "size_bytes": 0, "name": "policy.txt", "folder": "Documents / Policies",
            "status": "ready", "check": "clear", "found": [], "acknowledged": True}

    @pytest.mark.parametrize("name", ["a.exe", "a.html", "a.svg", "noextension", "a.b.c", ".profile", "Plan – Zürich.odt"])
    def test_any_type(self, client, quick, name):
        assert upload(client, name=name)["name"] == name.lstrip(".")

    @pytest.mark.parametrize("sent,kept", [
        ("../../app.db", "app.db"), ("C:\\Users\\x\\plan.pdf", "plan.pdf"), ("/etc/passwd", "passwd"),
        ("a\r\nSet-Cookie: x=1.txt", "aSet-Cookie: x=1.txt"), ("plan\u202efdp.exe", "planfdp.exe"),
        ("..", "Untitled"), ("  a   b .txt", "a b .txt"), ("x" * 400 + ".pdf", "x" * 196 + ".pdf"),
        ('q"uote.txt', 'q"uote.txt'),
    ])
    def test_names_are_tamed(self, client, quick, sent, kept):
        file = upload(client, name=sent)
        assert file["name"] == kept
        got = client.get(f"/api/documents/files/{file['id']}/download")
        assert got.status_code == 200 and "set-cookie" not in got.headers
        assert all(re.fullmatch("[0-9a-f]{32}", name) for name in stored())

    def test_a_name_is_needed(self, client):
        for headers in ({}, {"X-File-Name": ""}, {"X-File-Name": "%ff%fe"}):
            assert client.post("/api/documents/files", content=b"x", headers={**ACK, **headers}).status_code == 422

    def test_empty_and_lost_folders(self, client, quick):
        assert send(client, b"").status_code == 400
        assert send(client, folder="00000000-0000-0000-0000-000000000000").status_code == 404
        assert send(client, folder="x").status_code == 422
        assert stored() == []

    def test_the_same_name_twice(self, client, quick):
        where = folder(client, "A")
        assert [upload(client, name="Plan.pdf", folder=where)["name"] for _ in range(3)] == [
            "Plan.pdf", "Plan (2).pdf", "Plan (3).pdf"]
        assert upload(client, name="plan.PDF", folder=where)["name"] == "plan (4).PDF"
        assert upload(client, name="Plan.pdf")["name"] == "Plan.pdf"  # another folder

    def test_unreadable_is_not_called_clean(self, client, fellow_client):
        file = upload(client, b"\xff\xd8\xff" + bytes(100), "whiteboard.jpg")
        assert file["check"] == {"status": "unchecked", "found": [], "notes": ["pictures cannot be read"]}
        assert listing(fellow_client)["files"][0]["check"] is None  # for the chief

    def test_the_server_is_busy(self, client, monkeypatch):
        def busy(path, extension):
            raise document_check.CheckerBusy

        monkeypatch.setattr(document_check, "check_file", busy)
        assert send(client).status_code == 503
        assert stored() == [] and names(client) == []

    def test_a_full_disk_leaves_nothing(self, client, quick, monkeypatch):
        def full(*args, **kwargs):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(documents_router.crud, "add_file", full)
        assert send(client).status_code == 507
        assert stored() == []


class TestStreaming:
    """Against a real server: the test client hands over the body in one piece."""

    @pytest.fixture
    def server(self, client, quick):
        import socket

        import uvicorn

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="critical", lifespan="off")
        running = uvicorn.Server(config)
        thread = threading.Thread(target=running.run, daemon=True)
        thread.start()
        while not running.started:
            time.sleep(0.01)
        yield port, f"session={client.cookies['session']}"
        running.should_exit = True
        thread.join(10)

    def _head(self, cookie, length):
        return (f"POST /api/documents/files HTTP/1.1\r\nHost: x\r\nCookie: {cookie}\r\n"
                f"X-Requested-With: {CSRF['X-Requested-With']}\r\nX-File-Name: big.bin\r\n"
                f"X-Acknowledged: {ACK['X-Acknowledged']}\r\nContent-Length: {length}\r\n\r\n").encode()

    def test_the_file_grows_on_the_disk_and_an_interrupted_one_disappears(self, server):
        import socket

        port, cookie = server
        with socket.create_connection(("127.0.0.1", port)) as connection:
            connection.sendall(self._head(cookie, 20 * 1024 * 1024) + b"x" * (8 * 1024 * 1024))
            for _ in range(200):
                sizes = [path.stat().st_size for path in storage.documents_dir().glob("*.part")]
                if sizes and sizes[0] >= 6 * 1024 * 1024:
                    break
                time.sleep(0.02)
            assert sizes and sizes[0] >= 6 * 1024 * 1024
        for _ in range(200):
            if not stored():
                break
            time.sleep(0.02)
        assert stored() == []

    def test_a_large_file_does_not_fill_the_memory(self, server, client):
        import http.client
        import resource

        port, cookie = server
        client.put("/api/settings/storage", json={"max_file_mb": 200, "max_total_mb": 5000})
        before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        connection = http.client.HTTPConnection("127.0.0.1", port)
        size, piece = 150, b"x" * 1024 * 1024
        connection.request(
            "POST", "/api/documents/files", body=(piece for _ in range(size)), headers={
                "Cookie": cookie, **CSRF, **ACK, "X-File-Name": "big.bin",
                "Content-Length": str(size * len(piece))})
        assert connection.getresponse().status == 201
        grown = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before
        assert grown < 80 * 1024, f"{grown} KB"
        assert listing(client)["files"][0]["size_bytes"] == size * len(piece)


# ── Files on hold ─────────────────────────────────────
class TestHeld:
    def _held(self, client, name="list.csv", content=b"Name,MRN\nAda,00482913\n", **kwargs):
        response = send(client, content, name, **kwargs)
        assert response.status_code == 201 and response.json()["file"] is None
        assert SECRET not in response.text
        return response.json()["held"]

    def test_only_the_chief_learns_about_it(self, client, fellow_client):
        held = self._held(client)
        assert held["name"] == "list.csv"
        assert held["check"]["found"] == ["medical record number (MRN)"]
        assert listing(client)["held"] == [held] and names(client) == []
        assert listing(fellow_client) | {"max_file_mb": 0, "max_depth": 0} == {
            "folders": [], "files": [], "held": [], "max_file_mb": 0, "max_depth": 0,
            "can_upload": False, "trainees_can_upload": False}
        for who in (client, fellow_client):
            for action in ("download", "preview"):
                assert who.get(f"/api/documents/files/{held['id']}/{action}").status_code == 404
        assert client.put(f"/api/documents/files/{held['id']}", json={"name": "x"}).status_code == 404
        assert stored()[0].endswith(".held")

    def test_cancel_deletes_it(self, client):
        held = self._held(client)
        assert client.delete(f"/api/documents/files/{held['id']}").status_code == 200
        assert stored() == [] and listing(client)["held"] == []
        assert [entry["action"] for entry in log(client)] == ["delete", "create"]
        assert client.post(f"/api/documents/files/{held['id']}/release").status_code == 404

    def test_upload_anyway(self, client, fellow_client):
        held = self._held(client)
        url = f"/api/documents/files/{held['id']}"
        assert fellow_client.post(f"{url}/release").status_code == 403
        assert client.post(f"{url}/release").json()["check"]["status"] == "flagged"
        assert client.post(f"{url}/release").status_code == 200  # a double click
        assert fellow_client.get(f"{url}/download").content == b"Name,MRN\nAda,00482913\n"
        entry = log(client)[0]
        assert (entry["action"], entry["actor_role"]) == ("override", "chief")
        assert entry["after"]["found"] == ["medical record number (MRN)"]
        assert [entry["action"] for entry in log(client)] == ["override", "create"]
        assert SECRET not in client.get("/api/audit").text

    @pytest.mark.parametrize("name", ["smith_MRN_00482913.jpg", "MRN 00482913", "dob 00482913.00482913"])
    def test_a_name_with_an_identifier_is_never_repeated(self, client, name):
        held = self._held(client, name, b"\xff\xd8\xff" + bytes(100))
        assert held["name"] is None and held["extension"] in ("jpg", "")
        assert held["check"]["notes"] == ["pictures cannot be read"]
        client.post(f"/api/documents/files/{held['id']}/release")
        client.put(f"/api/documents/files/{held['id']}", json={"name": "list"})
        assert names(client) == ["list.jpg" if held["extension"] else "list"]
        assert SECRET not in client.get("/api/audit").text

    def test_phone_numbers_in_a_name_are_fine(self, client, quick):
        assert upload(client, name="Pager list 215-555-0134.txt")["check"]["status"] == "clear"

    def test_nobody_decided(self, client, db_session):
        old, fresh = self._held(client, "old.csv"), self._held(client, "fresh.csv")
        db_session.get(DocumentFile, old["id"]).created_at = datetime.utcnow() - timedelta(hours=25)
        db_session.commit()
        half, new_half = (storage.documents_dir() / f"{digit * 32}.part" for digit in "ab")
        for path in (half, new_half):
            path.write_bytes(b"x")
        os.utime(half, (time.time() - 90_000,) * 2)
        purge_documents()
        assert [row["id"] for row in listing(client)["held"]] == [fresh["id"]]
        assert len(stored()) == 2 and new_half.exists() and not half.exists()
        assert (log(client)[0]["action"], log(client)[0]["actor_role"]) == ("delete", "system")
        assert log(client)[0]["before"]["status"] == "held"

    def test_after_a_restart_in_the_middle_of_a_release(self, client):
        held = self._held(client)
        path = storage.documents_dir() / stored()[0]
        path.rename(path.with_suffix(""))
        assert client.post(f"/api/documents/files/{held['id']}/release").status_code == 200
        path.with_suffix("").unlink()
        assert client.get(f"/api/documents/files/{held['id']}/download").status_code == 404

    def test_a_held_file_without_content_cannot_be_released(self, client):
        held = self._held(client)
        (storage.documents_dir() / stored()[0]).unlink()
        assert client.post(f"/api/documents/files/{held['id']}/release").status_code == 404
        assert client.delete(f"/api/documents/files/{held['id']}").status_code == 200


# ── Showing and downloading ───────────────────────────
class TestServing:
    def test_a_pdf_can_be_shown(self, client, fellow_client):
        data = make_pdf()
        file = upload(client, data, "Plan ü.pdf")
        got = fellow_client.get(f"/api/documents/files/{file['id']}/preview")
        assert got.content == data and got.headers["content-type"] == "application/pdf"
        assert got.headers["content-disposition"] == "inline; filename*=utf-8''Plan%20%C3%BC.pdf"

    @pytest.mark.parametrize("name", ["page.html", "drawing.svg", "fake.pdf", "script.js"])
    def test_nothing_active_is_ever_shown(self, client, quick, name):
        file = upload(client, b"<svg onload=alert(1)>", name)
        assert file["is_pdf"] is False
        assert client.get(f"/api/documents/files/{file['id']}/preview").status_code == 415
        got = client.get(f"/api/documents/files/{file['id']}/download")
        assert got.headers["content-type"] == "application/octet-stream"
        assert got.headers["content-disposition"].startswith("attachment")

    def test_the_database_cannot_point_outside(self, client, quick, db_session, tmp_path):
        file = upload(client)
        row = db_session.get(DocumentFile, file["id"])
        for name in ("../app.db", "../secret_key", "x" * 32):
            row.stored_name = name
            db_session.commit()
            assert client.get(f"/api/documents/files/{file['id']}/download").status_code == 404
            assert client.delete(f"/api/documents/files/{file['id']}").status_code == 404
        link = storage.documents_dir() / ("c" * 32)
        (tmp_path / "outside").write_text("outside")
        link.symlink_to(tmp_path / "outside")
        row.stored_name = link.name
        db_session.commit()
        assert client.get(f"/api/documents/files/{file['id']}/download").status_code == 404


# ── Folders ───────────────────────────────────────────
class TestFolders:
    def test_nested_with_a_limit(self, client):
        parent = None
        for level in range(crud.MAX_DEPTH):
            parent = folder(client, f"Level {level + 1}", parent)
        response = client.post("/api/documents/folders", json={"name": "Deeper", "parent_id": parent})
        assert response.status_code == 409 and "8 levels" in response.json()["detail"]
        assert len(listing(client)["folders"]) == crud.MAX_DEPTH

    def test_names(self, client):
        a = folder(client, "  Rotation   schedules ")
        assert listing(client)["folders"][0]["name"] == "Rotation schedules"
        folder(client, "Rotation schedules", a)  # another place
        for name, status in (("rotation SCHEDULES", 409), ("", 422), ("   ", 422), ("x" * 101, 422),
                             (MRN, 422), ("pt Smith", 422), (None, 422)):
            assert client.post("/api/documents/folders", json={"name": name}).status_code == status, name

    def test_rename_and_move(self, client):
        a, b = folder(client, "A"), folder(client, "B")
        inner = folder(client, "Inner", a)
        url = f"/api/documents/folders/{inner}"
        assert client.put(url, json={"parent_id": b, "name": "Moved"}).json()["parent_id"] == b
        assert client.put(url, json={"parent_id": None}).json() | {"created_at": ""} == {
            "id": inner, "name": "Moved", "parent_id": None, "created_at": ""}
        assert client.put(url, json={"name": None}).status_code == 422
        assert client.put(url, json={"name": "a"}).status_code == 409
        changes = [entry["after"]["folder"] for entry in log(client, "document_folder") if entry["action"] == "update"]
        assert changes == ["Documents", "Documents / B"]

    def test_no_loops_and_no_way_around_the_depth(self, client):
        ids = [None]
        for level in range(4):
            ids.append(folder(client, f"L{level}", ids[-1]))
        top = f"/api/documents/folders/{ids[1]}"
        for target in ids[1:]:
            assert client.put(top, json={"parent_id": target}).status_code == 409
        other = None
        for level in range(5):
            other = folder(client, f"M{level}", other)
        assert client.put(top, json={"parent_id": other}).status_code == 409  # 5 + 4 levels
        assert client.put(top, json={"parent_id": "x"}).status_code == 422

    def test_delete_takes_everything_with_it(self, client, db_session, quick, monkeypatch):
        a = folder(client, "A")
        inner = folder(client, "Inner", a)
        keep = upload(client, name="keep.txt")
        upload(client, name="1.txt", folder=a)
        upload(client, name="2.txt", folder=inner)
        monkeypatch.setattr(document_check, "check_file", lambda *args: Check("flagged", ("mrn",)))
        upload(client, name="3.txt", folder=inner)
        assert client.delete(f"/api/documents/folders/{a}").json() == {"folders": 1, "files": 3}
        assert names(client) == ["keep.txt"] and listing(client)["held"] == []
        assert len(stored()) == 1 and db_session.query(DocumentFolder).count() == 0
        assert client.get(f"/api/documents/files/{keep['id']}/download").status_code == 200
        entry = log(client, "document_folder")[0]
        assert (entry["before"]["folder_count"], entry["before"]["file_count"]) == (1, 3)
        assert {row["before"]["name"] for row in log(client) if row["action"] == "delete"} == {
            "1.txt", "2.txt", "3.txt"}

    def test_a_folder_deleted_during_the_upload(self, client, monkeypatch):
        where = folder(client, "A")

        def check(path, extension):
            assert client.delete(f"/api/documents/folders/{where}").status_code == 200
            return Check("clear")

        monkeypatch.setattr(document_check, "check_file", check)
        assert send(client, folder=where).status_code == 404
        assert stored() == [] and names(client) == []

    def test_files_move_and_get_new_names(self, client, quick):
        where = folder(client, "A")
        file = upload(client, name="Plan.txt")
        upload(client, name="Plan.txt", folder=where)
        url = f"/api/documents/files/{file['id']}"
        assert client.put(url, json={"folder_id": where}).status_code == 409
        assert client.put(url, json={"folder_id": where, "name": "New plan"}).json()["name"] == "New plan.txt"
        assert client.put(url, json={"name": MRN}).status_code == 422
        assert client.put(url, json={"name": None}).status_code == 422
        assert client.put(url, json={"folder_id": None}).json()["folder_id"] is None
        assert client.delete(url).status_code == 200
        assert client.delete(url).status_code == 404

    def test_a_limit_on_the_number(self, client, quick, monkeypatch):
        folder(client, "A")
        upload(client)
        monkeypatch.setattr(crud, "MAX_FOLDERS", 1)
        monkeypatch.setattr(crud, "MAX_FILES", 1)
        assert client.post("/api/documents/folders", json={"name": "B"}).status_code == 409
        assert send(client).status_code == 409


def test_trainees_only_read(client, fellow_client, anon_client, quick):
    file = upload(client)
    routes = [route for route in all_routes(app) if route[1].startswith("/api/documents")]
    assert len(routes) == 10
    for method, path in routes:
        url = concrete_path(path)
        assert anon_client.request(method, url).status_code == 401
        if method != "GET":
            assert fellow_client.request(method, url).status_code == 403
    assert send(fellow_client).status_code == 403
    assert fellow_client.get(f"/api/documents/files/{file['id']}/download").status_code == 200
    assert anon_client.get(f"/api/documents/files/{file['id']}/download").status_code == 401


# ── Limits ────────────────────────────────────────────
class TestLimits:
    def _set(self, client, file_mb, total_mb=5000):
        response = client.put("/api/settings/storage", json={"max_file_mb": file_mb, "max_total_mb": total_mb})
        assert response.status_code == 200, response.text
        return response.json()

    def test_the_environment_is_only_the_first_value(self, client, monkeypatch):
        monkeypatch.setattr(access_policy.settings, "MAX_UPLOAD_MB", 60)
        monkeypatch.setattr(access_policy.settings, "MAX_STORAGE_MB", 700)
        before = client.get("/api/settings/storage").json()
        assert (before["max_file_mb"], before["max_total_mb"]) == (60, 700)
        self._set(client, 30, 900)
        monkeypatch.setattr(access_policy.settings, "MAX_UPLOAD_MB", 99)
        after = client.get("/api/settings/storage").json()
        assert (after["max_file_mb"], after["max_total_mb"]) == (30, 900)
        assert listing(client)["max_file_mb"] == 30
        assert [(entry["entity_id"], entry["before"]["value"], entry["after"]["value"])
                for entry in log(client, "setting")] in (
            [("max_storage_mb", "700", "900"), ("max_upload_mb", "60", "30")],
            [("max_upload_mb", "60", "30"), ("max_storage_mb", "700", "900")])

    @pytest.mark.parametrize("body", [
        {"max_file_mb": 0, "max_total_mb": 10}, {"max_file_mb": 2001, "max_total_mb": 5000},
        {"max_file_mb": 10, "max_total_mb": 1_000_001}, {"max_file_mb": 20, "max_total_mb": 10},
        {"max_file_mb": 20}, {"max_file_mb": "x", "max_total_mb": 10}, {"max_file_mb": None, "max_total_mb": 10},
    ])
    def test_a_sane_range(self, client, body):
        assert client.put("/api/settings/storage", json=body).status_code == 422
        assert client.get("/api/settings/storage").json()["max_file_mb"] == 25

    def test_an_environment_above_the_ceiling(self, client, monkeypatch):
        monkeypatch.setattr(access_policy.settings, "MAX_UPLOAD_MB", 10**9)
        assert client.get("/api/settings/storage").json()["max_file_mb"] == upload_limits.FILE_CEILING_MB

    def test_for_the_chief_only(self, fellow_client):
        assert fellow_client.get("/api/settings/storage").status_code == 403
        assert fellow_client.put("/api/settings/storage", json={}).status_code == 403

    def test_a_new_limit_counts_at_once_for_both(self, client, quick):
        """Also for the cap on the request, which comes before the route."""
        big = make_pdf() + b"0" * (3 * 1024 * 1024)

        def codes():
            return (send(client, big, "a.pdf").status_code,
                    client.post("/api/articles/upload", files={"file": ("a.pdf", big)}).status_code)

        self._set(client, 1)
        assert codes() == (413, 413)
        self._set(client, 30)
        assert codes() == (201, 200)
        larger = str(40 * 1024 * 1024)
        assert send(client, b"", headers={"Content-Length": larger}).status_code == 413
        self._set(client, 50)
        assert send(client, b"", headers={"Content-Length": larger}).status_code != 413
        # CSV uploads did not grow with it.
        assert client.post("/api/rotations/upload", content=b"",
                           headers={"Content-Length": larger}).status_code == 413

    def test_an_undeclared_length_is_counted(self, client, quick):
        self._set(client, 1)
        response = send(client, (b"0" * 65536 for _ in range(17)))
        assert response.status_code == 413 and "larger than 1 MB" in response.json()["detail"]
        assert stored() == []

    def test_library_and_documents_share_the_total(self, client, quick):
        for path in storage.library_dir().iterdir():
            path.unlink()
        self._set(client, 2, 3)
        assert client.post("/api/articles/upload", files={
            "file": ("a.pdf", make_pdf() + b"0" * 1024 * 1024)}).status_code == 200
        upload(client, b"0" * 1024 * 1024)
        assert send(client, b"0" * 1024 * 1024).status_code == 507
        used = client.get("/api/settings/storage").json()
        assert used["documents_bytes"] == 1024 * 1024 < used["library_bytes"] < 1100 * 1024
        client.delete(f"/api/documents/files/{listing(client)['files'][0]['id']}")
        upload(client, b"0" * 1024 * 1024)

    def test_a_disk_that_is_nearly_full(self, client, monkeypatch):
        monkeypatch.setattr(upload_limits, "disk_free", lambda: 500)
        assert send(client, b"0" * 501).status_code == 507
        assert client.post("/api/articles/upload", files={"file": ("a.pdf", make_pdf())}).status_code == 507
        assert client.get("/api/settings/storage").json()["disk_free_bytes"] == 500
        monkeypatch.setattr(upload_limits, "disk_free", lambda: -5)
        assert client.get("/api/settings/storage").json()["disk_free_bytes"] == 0

    @pytest.mark.parametrize("where", ["documents/files", "articles/upload"])
    def test_a_disk_that_fills_up_during_the_upload(self, client, monkeypatch, where):
        """Also for a form, which the framework stores before the route runs."""
        monkeypatch.setattr(access_policy, "disk_is_low", lambda: True)
        head = (b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
                if where.startswith("articles") else b"")

        def body():
            yield head
            for _ in range(20):
                yield b"0" * 1024 * 1024

        response = client.post(f"/api/{where}", content=body(), headers={
            "Content-Type": "multipart/form-data; boundary=b", "X-File-Name": "a.txt", **ACK})
        assert response.status_code == 507
        assert stored() == []


# ── One place for all files; backups ──────────────────
class TestStorage:
    def test_every_file_follows_one_function(self, client, quick, tmp_path, monkeypatch):
        """What a second set of data (a demo) needs."""
        monkeypatch.setattr(storage, "data_dir", lambda: tmp_path)
        storage.make_dirs()
        upload(client)
        assert client.post("/api/articles/upload", files={"file": ("a.pdf", make_pdf())}).status_code == 200
        assert len(list((tmp_path / "documents").iterdir())) == 1
        assert len(list((tmp_path / "uploads").iterdir())) == 1
        used = client.get("/api/settings/storage").json()
        assert used["documents_bytes"] == 6

    def test_a_folder_moved_by_the_environment(self, monkeypatch):
        monkeypatch.setattr(access_policy.settings, "UPLOAD_DIR", "/elsewhere")
        assert str(storage.library_dir()) == "/elsewhere"

    def test_backup_and_restore(self, client, tmp_path):
        ready = upload(client, office.docx("Policy"), "policy.docx", folder=folder(client, "A"))
        upload(client, f"{MRN}".encode(), "list.txt")
        (storage.documents_dir() / f"{'d' * 32}.part").write_bytes(b"half")
        archive = create_backup(storage.data_dir(), tmp_path)
        kept = [name for name in stored() if re.fullmatch("[0-9a-f]{32}", name)]
        with tarfile.open(archive) as tar:
            members = [name for name in tar.getnames() if name.startswith("documents/")]
        assert members == [f"documents/{kept[0]}"]  # neither the held nor the half one

        target = tmp_path / "restored"
        (target / "documents").mkdir(parents=True)
        (target / "documents" / ("e" * 32)).write_bytes(b"newer")
        replaced = restore_backup(archive, target)
        assert [path.name for path in (target / "documents").iterdir()] == kept
        assert (replaced / "documents" / ("e" * 32)).exists()
        assert (target / "documents" / kept[0]).stat().st_size == ready["size_bytes"]

    def test_a_backup_from_before_there_were_documents(self, tmp_path):
        import sqlite3

        old = tmp_path / "old"
        (old / "uploads").mkdir(parents=True)
        with sqlite3.connect(old / "app.db") as db:
            db.execute("create table auth_credentials (role text, token_version integer)")
        target = tmp_path / "now"
        (target / "documents").mkdir(parents=True)
        replaced = restore_backup(create_backup(old), target)
        assert not (target / "documents").exists()  # made again at the next start
        assert (replaced / "documents").is_dir()


def test_the_log_survives_an_unknown_person(client, quick):
    """Entries of an own login carry its name; see test_accounts.py for the rest."""
    upload(client)
    with SessionLocal() as db:
        assert db.query(AuditLog).filter(AuditLog.entity == "document").one().actor_name is None


def test_a_session_is_needed_before_anything_is_read():
    sent = []

    def body():
        for number in range(64):
            sent.append(number)
            yield b"0" * 1024

    nobody = TestClient(app, base_url=BASE_URL, headers={**CSRF, **ACK, "X-File-Name": "a.txt"})
    assert nobody.post("/api/documents/files", content=body()).status_code == 401
