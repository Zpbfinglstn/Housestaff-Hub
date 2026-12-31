"""Documents uploaded by trainees: the switch, files on hold, who it was, and limits."""

import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from crud import documents as crud
from helpers import migrate
from models import DocumentFile
from routers import documents as documents_router
from services import access_policy, demo, document_check, storage
from services.conference_upkeep import purge_documents
from services.document_check import Check
from test_accounts import invite, join, people  # noqa: F401 - fixtures
from test_documents import (  # noqa: F401 - the fixtures run by themselves
    ACK,
    MRN,
    SECRET,
    _empty_drive,
    folder,
    listing,
    log,
    names,
    quick,
    send,
    stored,
    upload,
)

SWITCH = "/api/settings/trainee_document_uploads"
MB = 1024 * 1024


def switch(client, on=True):
    assert client.put(SWITCH, json={"value": on}).status_code == 200


@pytest.fixture
def allowed(client):
    switch(client)


@pytest.fixture
def flagged(monkeypatch):
    monkeypatch.setattr(document_check, "check_file", lambda *_: Check("flagged", ("mrn",)))


def limits(client, file_mb, total_mb):
    body = {"max_file_mb": file_mb, "max_total_mb": total_mb}
    assert client.put("/api/settings/storage", json=body).status_code == 200


# ── The switch ────────────────────────────────────────
class TestSwitch:
    def test_off_at_first_and_off_again(self, client, fellow_client, quick):
        assert client.get(SWITCH).json()["value"] == "false"
        assert send(fellow_client).status_code == 403
        assert listing(fellow_client)["can_upload"] is False
        switch(client)
        assert listing(fellow_client)["can_upload"] is True
        upload(fellow_client)
        switch(client, False)
        assert send(fellow_client).status_code == 403
        assert names(fellow_client) == ["policy.txt"]  # what is there stays
        assert listing(client)["can_upload"] is True
        entry = log(client, "setting")[0]
        assert (entry["entity_id"], entry["before"]["value"], entry["after"]["value"]) == (
            "trainee_document_uploads", "true", "false")

    def test_off_while_nothing_was_read(self, client, fellow_client):
        """Refused by the access policy, so nothing touches the disk."""
        sent = []

        def body():
            for number in range(64):
                sent.append(number)
                yield b"0" * 1024

        assert send(fellow_client, body()).status_code == 403
        assert stored() == []

    def test_off_during_the_upload(self, client, fellow_client, allowed, monkeypatch):
        def check(path, extension):
            switch(client, False)
            return Check("clear")

        monkeypatch.setattr(document_check, "check_file", check)
        assert send(fellow_client).status_code == 403
        assert stored() == [] and names(client) == [] and not crud._arriving

    def test_nothing_but_uploading(self, client, fellow_client, allowed, quick):
        where = folder(client, "A")
        file = upload(fellow_client, folder=where)
        url = f"/api/documents/files/{file['id']}"
        for method, path, body in (
                ("PUT", url, {"name": "x"}), ("PUT", url, {"folder_id": None}), ("DELETE", url, None),
                ("POST", f"{url}/release", None),
                ("POST", "/api/documents/folders", {"name": "B"}),
                ("PUT", f"/api/documents/folders/{where}", {"name": "B"}),
                ("DELETE", f"/api/documents/folders/{where}", None)):
            assert fellow_client.request(method, path, json=body).status_code == 403, (method, path)
        assert [row["name"] for row in listing(client)["folders"]] == ["A"]
        assert names(client) == ["policy.txt"]
        lost = "00000000-0000-0000-0000-000000000000"
        assert send(fellow_client, folder=lost).status_code == 404

    @pytest.mark.parametrize("value", [None, "", "true"])
    def test_the_same_box_must_be_ticked(self, fellow_client, allowed, value):
        headers = {"X-Acknowledged": value} if value is not None else {}
        response = fellow_client.post("/api/documents/files", content=b"x",
                                      headers={"X-File-Name": "a.txt", **headers})
        assert response.status_code == 422 and stored() == []

    def test_the_demo_has_its_own(self, client, fellow_client):
        assert client.post("/api/demo/enter").status_code == 200
        assert client.get(SWITCH).json()["value"] == "false"
        switch(client)
        assert listing(client)["trainees_can_upload"] is True
        assert send(fellow_client).status_code == 403  # the real one is still off
        client.post("/api/demo/exit")
        assert client.get(SWITCH).json()["value"] == "false"
        assert not demo._started


# ── A file with a warning ─────────────────────────────
class TestHeld:
    def test_only_the_chief_sees_and_decides(self, client, fellow_client, allowed):
        before = listing(fellow_client)
        response = send(fellow_client, MRN.encode(), "list.txt")
        assert response.status_code == 201 and SECRET not in response.text
        held = response.json()["held"]
        assert held["check"]["found"] == ["medical record number (MRN)"]
        assert listing(fellow_client) == before
        url = f"/api/documents/files/{held['id']}"
        assert fellow_client.post(f"{url}/release").status_code == 403
        assert fellow_client.delete(url).status_code == 403
        assert fellow_client.get(f"{url}/download").status_code == 404

        assert listing(client)["held"] == [held]
        assert held["uploader"] == {"role": "fellow", "name": None}
        assert client.post(f"{url}/release").status_code == 200
        assert names(fellow_client) == ["list.txt"]
        released, created = log(client)
        assert (created["actor_role"], created["after"]["acknowledged"]) == ("fellow", True)
        assert (released["action"], released["actor_role"]) == ("override", "chief")
        assert released["after"]["uploaded_by"] == "fellow"

    def test_the_chief_cancels(self, client, fellow_client, allowed, flagged):
        held = upload(fellow_client)
        assert client.delete(f"/api/documents/files/{held['id']}").status_code == 200
        assert stored() == [] and names(client) == []
        assert log(client)[0]["before"]["uploaded_by"] == "fellow"

    def test_counted_for_the_chief_only(self, client, fellow_client, allowed, flagged):
        upload(fellow_client)
        upload(client)
        assert client.get("/api/dashboard").json()["pending_documents"] == 2
        assert fellow_client.get("/api/dashboard").json()["pending_documents"] == 0

    def test_a_name_does_not_give_it_away(self, client, fellow_client, allowed, monkeypatch):
        """No "plan (2).txt" beside a file that nobody can see."""
        answers = iter([Check("flagged", ("mrn",)), Check("clear")])
        monkeypatch.setattr(document_check, "check_file", lambda *_: next(answers))
        held = upload(fellow_client, name="plan.txt")
        assert upload(fellow_client, name="plan.txt")["name"] == "plan.txt"
        released = client.post(f"/api/documents/files/{held['id']}/release").json()
        assert released["name"] == "plan (2).txt"
        assert names(fellow_client) == ["plan (2).txt", "plan.txt"]

    def test_it_waits_two_weeks(self, client, fellow_client, allowed, flagged, db_session):
        held = {who: upload(client if who == "chief" else fellow_client)["id"]
                for who in ("chief", "early", "late")}

        def age(who, **ago):
            db_session.get(DocumentFile, held[who]).created_at = datetime.utcnow() - timedelta(**ago)
            db_session.commit()

        age("chief", hours=25)
        age("early", days=13, hours=23)
        age("late", days=14, minutes=1)
        purge_documents()
        rows = listing(client)["held"]
        assert [row["id"] for row in rows] == [held["early"]]
        waits = datetime.fromisoformat(rows[0]["expires_at"]) - datetime.fromisoformat(rows[0]["created_at"])
        assert waits == timedelta(days=14)
        assert len(stored()) == 1
        assert {entry["actor_role"] for entry in log(client) if entry["action"] == "delete"} == {"system"}


# ── Who it was ────────────────────────────────────────
class TestUploader:
    def test_the_person_with_an_own_login(self, client, fellow_client, join, allowed, quick):  # noqa: F811
        ada = join("Ada")
        upload(ada, name="ada.txt")
        upload(fellow_client, name="shared.txt")
        upload(client, name="chief.txt")
        assert [file["uploader"] for file in listing(client)["files"]] == [
            {"role": "fellow", "name": "Ada"}, {"role": "chief", "name": None},
            {"role": "fellow", "name": None}]
        # Nobody else is told, not even who the uploader was.
        assert "Ada" not in fellow_client.get("/api/documents").text
        assert {file["uploader"] for file in listing(ada)["files"]} == {None}
        entry = next(entry for entry in log(client) if entry["after"]["name"] == "ada.txt")
        assert (entry["actor_name"], entry["after"]["uploaded_by"]) == ("Ada", "Ada")

    def test_the_name_stays_when_the_person_is_gone(self, client, join, people, allowed, quick):  # noqa: F811
        upload(join("Ada"))
        assert client.delete(f"/api/fellows/{people['Ada']}").status_code == 200
        assert listing(client)["files"][0]["uploader"]["name"] == "Ada"

    def test_files_from_before_belong_to_the_chief(self, tmp_path):
        path = tmp_path / "old.db"
        migrate(f"sqlite:///{path}", "d6b0f4a8e315")
        with closing(sqlite3.connect(path)) as db:
            db.execute("insert into document_files (id, name, stored_name, size_bytes, is_pdf, status, "
                       "check_status, check_detail, created_at) values "
                       "('a', 'x', 'y', 1, 0, 'ready', 'clear', '{}', '2026-12-31')")
            db.commit()
        migrate(f"sqlite:///{path}", "head")
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("select id, name, size_bytes, uploader_role, uploader_name "
                              "from document_files").fetchall() == [("a", "x", 1, "chief", None)]


# ── Limits ────────────────────────────────────────────
class TestLimits:
    def test_half_of_the_storage(self, client, fellow_client, allowed, quick):
        limits(client, 2, 4)
        for path in storage.library_dir().iterdir():
            path.unlink()
        upload(client, b"0" * MB)  # what a chief uploads does not count
        upload(fellow_client, b"0" * MB)
        assert send(fellow_client, b"0" * (MB + 1)).status_code == 507
        upload(fellow_client, b"0" * MB)
        response = send(fellow_client, b"0")
        assert response.status_code == 507 and "open to you" in response.json()["detail"]
        used = client.get("/api/settings/storage").json()
        assert (used["trainee_bytes"], used["trainee_max_bytes"]) == (2 * MB, 2 * MB)
        upload(client, b"0" * (MB - 1))  # the rest is still the chief's
        client.delete(f"/api/documents/files/{listing(client)['files'][1]['id']}")
        assert not crud._arriving

    def test_files_on_hold_count_too(self, client, fellow_client, allowed, flagged):
        limits(client, 1, 2)
        held = upload(fellow_client, b"0" * MB)
        assert send(fellow_client, b"0").status_code == 507
        client.post(f"/api/documents/files/{held['id']}/release")
        assert send(fellow_client, b"0").status_code == 507

    def test_several_at_once_cannot_take_the_same_room(
            self, client, fellow_client, allowed, monkeypatch):
        limits(client, 1, 2)
        together = threading.Barrier(2, timeout=3)

        def check(path, extension):  # both have arrived before either is counted
            try:
                together.wait()
            except threading.BrokenBarrierError:
                pass
            return Check("clear")

        monkeypatch.setattr(document_check, "check_file", check)
        codes = []
        threads = [threading.Thread(target=lambda: codes.append(
            send(fellow_client, b"0" * (700 * 1024)).status_code)) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(codes) == [201, 507]
        assert not crud._arriving

    def test_the_size_is_announced_and_kept_to(self, client, fellow_client, allowed, quick):
        assert send(fellow_client, (b"0" * 10 for _ in range(3))).status_code == 411
        response = send(fellow_client, (b"0" * 10 for _ in range(3)), headers={"Content-Length": "5"})
        assert response.status_code == 400
        assert stored() == [] and not crud._arriving
        assert send(client, (b"0" * 10 for _ in range(3))).status_code == 201  # as before

    def test_a_number_of_files_on_hold(self, client, fellow_client, allowed, flagged, monkeypatch):
        monkeypatch.setattr(crud, "MAX_TRAINEE_HELD", 2)
        upload(client)  # the chief's own do not count
        first = upload(fellow_client)
        upload(fellow_client)
        response = send(fellow_client)
        assert response.status_code == 409 and "not kept" in response.json()["detail"]
        assert len(stored()) == len(listing(client)["held"]) == 3
        upload(client)
        # Files without a warning are not held up by that.
        monkeypatch.setattr(document_check, "check_file", lambda *_: Check("clear"))
        upload(fellow_client)
        monkeypatch.setattr(document_check, "check_file", lambda *_: Check("flagged", ("mrn",)))
        client.delete(f"/api/documents/files/{first['id']}")
        upload(fellow_client)

    def test_a_number_of_files(self, client, fellow_client, allowed, quick, monkeypatch):
        monkeypatch.setattr(crud, "MAX_TRAINEE_FILES", 1)
        upload(client)
        upload(fellow_client)
        assert send(fellow_client).status_code == 409
        upload(client)
        assert crud.MAX_FILES > 5_000  # room is left for the chief

    def test_a_rate(self, client, fellow_client, allowed, quick):
        assert access_policy.fellow_uploads.limit == 30
        assert {send(fellow_client).status_code for _ in range(30)} == {201}
        assert send(fellow_client).status_code == 429
        upload(client)

    def test_a_failure_gives_the_room_back(self, client, fellow_client, allowed, quick, monkeypatch):
        def full(*args, **kwargs):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(documents_router.crud, "add_file", full)
        assert send(fellow_client).status_code == 507
        assert stored() == [] and not crud._arriving
