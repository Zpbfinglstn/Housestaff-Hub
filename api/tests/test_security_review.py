"""Regression tests for the independent security review.

Each class is one confirmed finding; docs/SECURITY.md describes the outcome.
"""

import io
import json
import logging
import os
import re
import sqlite3
import tarfile
import threading
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

import pdf_files
import schemas
from helpers import make_pdf, old_hash
from services import access_policy, auth_service, call_logic, log_redaction, pdf_worker, phi_guard
from services.auth_service import LoginRateLimiter, RateLimited
from services.backup import create_backup, restore_backup
from services.throttle import SlidingWindow

MRN = "MRN: 00482913"


# ── A lost backup must not open the running app ───────
class TestBackupHoldsNoKey:
    def _data(self, path: Path, version: int = 3) -> Path:
        (path / "uploads").mkdir(parents=True)
        with closing(sqlite3.connect(path / "app.db")) as db:
            db.execute("create table auth_credentials (role text, token_version integer)")
            db.execute("insert into auth_credentials values ('chief', ?)", (version,))
            db.commit()
        (path / "secret_key").write_text("k" * 48)
        return path

    def test_archive_has_no_signing_key(self, tmp_path):
        with tarfile.open(create_backup(self._data(tmp_path / "data"))) as tar:
            assert tar.getnames() == ["app.db"]

    def test_restore_ends_every_session(self, tmp_path):
        """Also those that a later password change had already ended."""
        archive = create_backup(self._data(tmp_path / "old"))
        target = self._data(tmp_path / "now", version=9)
        restore_backup(archive, target)
        assert not (target / "secret_key").exists()  # a new one is made on start
        with closing(sqlite3.connect(target / "app.db")) as db:
            assert db.execute("select token_version from auth_credentials").fetchone()[0] > 10**9


# ── PHI guard: disguises ──────────────────────────────
@pytest.mark.parametrize("text", [
    "M\u200bRN 00482913", "MRN 0\u200b0\u200b4\u200b8", "M\u00adRN 00482913",
    "\uff2d\uff32\uff2e \uff10\uff10\uff14\uff18", "\u041cRN 00482913", "MRN \u2460\u2461\u2462\u2463",
    "MRN \u0660\u0661\u0662\u0663", "123\u201345\u20136789", "123\u201145\u20116789",
    "MRN is 00482913", "MRN = 00482913", "MRN (00482913)", "M.R.N. 00482913", "MR# 00482913",
    "MRN 00-48-29-13", "smith_MRN_1234567.pdf", "DOB March 4, 1961", "DOB is 3/4/1961",
    "dob_1961-03-04", "Patient number 12345678", "chart no. 12345", "patient name = Smith",
])
def test_disguised_identifiers_are_blocked_everywhere(text):
    assert phi_guard.find_violation(text, phi_guard.IDENTIFIERS)
    assert phi_guard.find_violation(text, phi_guard.STRICT)


@pytest.mark.parametrize("text", [
    "123 45 6789", "born March 4, 1961", "born 4 March 1961", "accession 12345678", "no 12345678",
    "id-12345678", "id_12345678", "(215)555-0134", "215/555-0134", "+12155550134",
    "54yoM with melena", "54 y.o. M with melena", "54 yr old man", "male, 54 years old",
])
def test_disguised_descriptions_are_blocked_in_notes(text):
    assert phi_guard.find_violation(text, phi_guard.STRICT)


@pytest.mark.parametrize("text", [
    "The mRNA-1273 vaccine", "mRNA 1273", "MRN of the brachial plexus at 3 T",
    "We reviewed medical records. 1204 patients were included", "medical records 2015-2020",
    "Patient no. 3 withdrew", "The date of birth may be missing", "date of birth, marital status",
    "Age, date of birth (month and year)", "born 1 January 1980 or later", "Tel. +81-138-43-2000",
    "A 54-year-old woman", "patients 65 years old and older",
])
def test_published_text_is_not_blocked(text):
    phi_guard.check_text(text, phi_guard.IDENTIFIERS)


@pytest.mark.parametrize("text", [
    "IRB number 12345678", "protocol no. 1234567", "Room 204, 12:30", "2026-2027 call schedule",
    "Clinic 1/2/2027 - 1/9/2027", "Zed\u00fc \u00c5kesson", "Fellows' caf\u00e9 \u2013 floor 3", "weekend_call",
    "10.1053/j.gastro.2024.01.015", "Male/female ratio by year",
])
def test_ordinary_notes_are_not_blocked(text):
    phi_guard.check_text(text, phi_guard.STRICT)


@pytest.mark.parametrize("unit", [
    " ", "pt ", "pt" + " " * 50, "no 1234567 ", "mrn ", "mrn-", "1 ", "1-", "54 ", "bed ", "room 1",
    "patient no ", "(215) ", "born ", "medical records ", "number number ", "1234567", "irb 1234567 ",
    "\u200b", "\n", "m r n ", "a", "dob mar ",
])
def test_the_rules_stay_fast_on_hostile_text(unit):
    """An 88 KB note used to hold the whole app for 17 seconds."""
    text = ("pt" + unit * phi_guard.MAX_TEXT)[:phi_guard.MAX_TEXT]
    started = time.process_time()
    phi_guard.find_violation(text, phi_guard.STRICT)
    assert time.process_time() - started < 1


# ── PHI guard: every way in ───────────────────────────
# Fields that take text but cannot store it: secrets, and references that must
# match an existing row (or a fixed list) to be accepted at all.
_LOOKUPS = {
    "password", "current_password", "new_password", "chief_password", "fellow_password",
    "time_zone",  # must name a real time zone
    "code",  # a one-time code; only its hash is looked up
    "shift_type_id", "fellow_id", "shift_id",
    "to_fellow_id", "coverer_fellow_id", "presenter_fellow_id", "article_id", "shift_type_key", "label_ids",
    "fellow_ids", "task_ids", "value", "series_id", "article_ids", "eligible_group_ids",
}


def _request_fields():
    for name, model in vars(schemas).items():
        if isinstance(model, type) and issubclass(model, BaseModel) and name.endswith("Request"):
            for field in model.model_fields:
                yield pytest.param(model, field, id=f"{name}.{field}")


@pytest.mark.parametrize("model,field", _request_fields())
def test_every_request_field_refuses_an_identifier(model, field):
    """A new field without a guard fails here until it is guarded or explained."""
    accepted = []
    for value in (MRN, [MRN], [{"title": MRN}]):
        try:
            model.__pydantic_validator__.validate_assignment(model.model_construct(), field, value)
        except ValidationError:
            continue
        accepted.append(value)
    assert not accepted or field in _LOOKUPS


def test_the_field_check_covers_the_api():
    assert len(list(_request_fields())) > 70


class TestUnguardedFields:
    @pytest.mark.parametrize("path,body", [
        ("/api/labels", {"name": "x", "color": MRN}),
        ("/api/resources", {"title": "x", "url": "https://x.example/?q=MRN:00482913"}),
        ("/api/resources", {"title": "x", "url": "https://x.example/MRN%2000482913"}),
        ("/api/schedule", {"date": "2026-03-04", "fellow_name": "54 yo M John Smith"}),
        ("/api/schedule", {"date": "1961-03-04", "fellow_name": "Ada"}),
        ("/api/fellows", {"name": "x", "training_year": 482913}),
        ("/api/projects", {"title": "x", "target_date": "1961-03-04"}),
    ])
    def test_creating(self, client, path, body):
        response = client.post(path, json=body)
        assert response.status_code == 422
        assert "482913" not in response.text

    @pytest.mark.parametrize("extra", [
        {"doi": "John Smith, liver biopsy"}, {"doi": f"10.1/{MRN}"},
        {"pdf_url": "https://x.example/MRN%2000482913"}, {"status": "John Smith"},
    ])
    def test_articles(self, fellow_client, extra):
        body = {"title": "T", "abstract": "A", **extra}
        assert fellow_client.put("/api/articles/new", json=body).status_code == 422

    def test_a_doi_link_is_stored_as_the_bare_doi(self, client):
        body = {"title": "T", "abstract": "A", "doi": "https://doi.org/10.1053/j.gastro.2024.01.015"}
        article_id = client.put("/api/articles/new", json=body).json()["id"]
        assert client.get(f"/api/articles/{article_id}").json()["doi"] == "10.1053/j.gastro.2024.01.015"

    @pytest.mark.parametrize("name,rows", [
        ("s.csv", "Zed (IBD),MRN/123456"), ("s.csv", "Zed (IBD),DOB/3-4-1961"),
        ("s.csv", "MRN (123456),Clinic"), ("smith_MRN_1234567.csv", "Zed (IBD),Clinic"),
        ("dob_1961-03-04.csv", "Zed (IBD),Clinic"),
    ])
    def test_rotation_upload(self, client, name, rows):
        files = {"file": (name, f",Mon Aug 31\n{rows}\n")}
        assert client.post("/api/rotations/upload", files=files).status_code == 422
        assert client.get("/api/rotations").json() == {"has_schedule": False}


# ── Uploaded PDFs ─────────────────────────────────────
TRIAL = "A trial of early endoscopy in patients with bleeding"


def _pdf(build) -> bytes:
    return pdf_files.pdf(TRIAL, build=build)


class TestPdf:
    def _upload(self, client, content):
        return client.post("/api/articles/upload", files={"file": ("a.pdf", io.BytesIO(content))})

    @pytest.mark.parametrize("content", [
        pdf_files.pdf(TRIAL, *["More results"] * 10, MRN),
        _pdf(pdf_files.add_scan),
        _pdf(lambda doc: pdf_files.add_comment(doc, MRN)),
        _pdf(lambda doc: pdf_files.add_field(doc, "MRN", "00482913")),
        _pdf(lambda doc: pdf_files.add_field(doc, "MRN", "00482913", shown=False)),
        _pdf(lambda doc: doc.add_metadata({"/Subject": MRN})),
        _pdf(lambda doc: pdf_files.set_xmp(doc, MRN)),
        (pdf_files.FILES / "aes256_opens_without_password.pdf").read_bytes(),  # MRN in its XMP
        _pdf(lambda doc: doc.add_outline_item(title=MRN, page_number=0)),
        _pdf(lambda doc: doc.add_attachment(filename="list.csv", data=MRN.encode())),
        _pdf(lambda doc: doc.add_attachment(filename="Web.joboptions", data=MRN.encode())),
        _pdf(pdf_files.add_file_comment),
    ], ids=["page-12", "scan", "comment", "field", "field-not-shown", "properties", "xmp", "xmp-encrypted",
            "bookmark", "attachment", "print-settings", "attached-to-a-page"])
    def test_patient_information_is_found_anywhere(self, client, content):
        uploads = Path(access_policy.settings.UPLOAD_DIR)
        before = set(uploads.iterdir())
        response = self._upload(client, content)
        assert response.status_code == 422
        assert "00482913" not in response.text
        assert set(uploads.iterdir()) == before

    @pytest.mark.parametrize("content", [
        pdf_files.pdf(TRIAL, "", build=lambda doc: pdf_files.add_picture(doc, (100, 100, 250, 250), page=1)),
        # What Acrobat Distiller leaves in the articles of some publishers.
        _pdf(lambda doc: doc.add_attachment(filename="Web.joboptions", data=b"<< /AutoRotatePages /None >>")),
    ], ids=["figure-without-text", "print-settings"])
    def test_harmless_extras_are_fine(self, client, content):
        assert self._upload(client, content).status_code == 200

    def test_a_password_is_named_as_the_reason(self, client):
        for content in (pdf_files.pdf(MRN, password="x"), (pdf_files.FILES / "aes256_locked.pdf").read_bytes()):
            response = self._upload(client, content)
            assert response.status_code == 422 and "Password-protected" in response.text

    def test_a_file_that_needs_too_much_is_dropped(self, client, monkeypatch):
        """The reader is stopped by its limits; the app itself never opens the file."""
        monkeypatch.setattr(pdf_worker, "_WALL_SECONDS", 0.01)
        uploads = Path(access_policy.settings.UPLOAD_DIR)
        before = set(uploads.iterdir())
        assert self._upload(client, make_pdf()).status_code == 400
        assert set(uploads.iterdir()) == before

    def test_the_reader_gets_no_secrets(self, monkeypatch, tmp_path):
        seen = {}

        def run(command, **options):
            seen.update(options)
            raise pdf_worker.subprocess.TimeoutExpired(command, 1)

        monkeypatch.setattr(pdf_worker.subprocess, "run", run)
        with pytest.raises(pdf_worker.PdfUnreadable):
            pdf_worker.inspect_pdf(tmp_path / "x.pdf")
        assert set(seen["env"]) == {"PYTHONDONTWRITEBYTECODE"}


# ── Storage ───────────────────────────────────────────
class TestStorage:
    def _upload(self, client):
        files = {"file": ("a.pdf", io.BytesIO(make_pdf()))}
        return client.post("/api/articles/upload", files=files)

    def _age(self, url):
        path = Path(access_policy.settings.UPLOAD_DIR) / url.rsplit("/", 1)[1]
        os.utime(path, (time.time() - 90_000,) * 2)
        return path

    def test_abandoned_uploads_disappear_after_a_day(self, client):
        abandoned = self._age(self._upload(client).json()["pdf_url"])
        fresh = self._upload(client).json()["pdf_url"]
        assert not abandoned.exists()
        assert client.get(fresh).status_code == 200

    def test_a_fellow_cannot_use_the_cleanup_to_destroy_a_pdf(self, client, fellow_client):
        url = self._upload(client).json()["pdf_url"]
        body = {"title": "T", "abstract": "A", "pdf_url": url}
        article_id = client.put("/api/articles/new", json=body).json()["id"]
        path = self._age(url)
        assert fellow_client.put(f"/api/articles/{article_id}", json={"pdf_url": None}).status_code == 200
        assert self._upload(fellow_client).status_code == 200
        assert path.exists()  # unlinked, but still named in the change log

    def test_total_size_is_capped(self, client, monkeypatch):
        monkeypatch.setattr(access_policy.settings, "MAX_STORAGE_MB", 0)
        assert self._upload(client).status_code == 507

    def test_a_nearly_full_disk_stops_fellows_but_not_the_chief(self, client, fellow_client, monkeypatch):
        monkeypatch.setattr(access_policy.settings, "MIN_FREE_DISK_MB", 10**9)
        assert fellow_client.post("/api/projects", json={"title": "x"}).status_code == 507
        assert fellow_client.get("/api/projects").status_code == 200
        assert client.post("/api/projects", json={"title": "x"}).status_code == 201
        assert self._upload(client).status_code == 507


# ── Size and rate limits ──────────────────────────────
class TestLimits:
    def test_json_bodies_are_small(self, client):
        assert client.post("/api/projects", json={"title": "x" * 2_000_000}).status_code == 413

    def test_text_length(self, client):
        ok = {"title": "x", "description": "y" * phi_guard.MAX_TEXT}
        assert client.post("/api/projects", json=ok).status_code == 201
        assert client.post("/api/projects", json={**ok, "description": "y" * 20_001}).status_code == 422
        assert client.post("/api/projects", json={"title": "x" * 301}).status_code == 422
        article = {"title": "x", "abstract": "y" * (phi_guard.MAX_TEXT + 1)}
        assert client.put("/api/articles/new", json=article).status_code == 422

    def test_fellow_writes_are_throttled(self, client, fellow_client, monkeypatch):
        monkeypatch.setattr(access_policy, "fellow_writes", SlidingWindow(limit=2, window=60))
        codes = [fellow_client.post("/api/projects", json={"title": "x"}).status_code for _ in range(3)]
        assert codes == [201, 201, 429]
        assert fellow_client.get("/api/projects").status_code == 200
        assert client.post("/api/projects", json={"title": "x"}).status_code == 201

    def test_the_window_forgets_addresses(self, monkeypatch):
        monkeypatch.setattr(SlidingWindow, "MAX_CLIENTS", 100)
        window = SlidingWindow(limit=1, window=0.01)
        for number in range(500):
            window.allow(str(number))
        assert len(window._hits) <= 100

    def test_autofill_refuses_an_enormous_request(self):
        from datetime import date

        types = [{"key": str(n), "weight": 1.0, "days": "any"} for n in range(12)]
        with pytest.raises(ValueError, match="at a time"):
            call_logic.compute_autofill(
                date(2026, 7, 1), date(2027, 6, 30), types, ["a"], [], [], set(), {})


# ── Sign-in ───────────────────────────────────────────
class TestLockout:
    def _flood(self, limiter):
        for number in range(100):
            limiter.reserve(f"203.0.113.{number}")

    def test_a_flood_does_not_lock_out_an_address_that_signed_in_before(self):
        limiter = LoginRateLimiter()
        limiter.release(limiter.reserve("198.51.100.1"))
        self._flood(limiter)
        with pytest.raises(RateLimited):
            limiter.reserve("198.51.100.2")
        for _ in range(limiter.CLIENT_LIMIT):
            limiter.reserve("198.51.100.1")
        with pytest.raises(RateLimited):  # its own limit still applies
            limiter.reserve("198.51.100.1")

    def test_known_addresses_share_a_cap_too(self):
        limiter = LoginRateLimiter()
        for number in range(11):
            limiter.release(limiter.reserve(f"198.51.100.{number}"))
        for number in range(10):
            for _ in range(10):
                limiter.reserve(f"198.51.100.{number}")
        with pytest.raises(RateLimited):
            limiter.reserve("198.51.100.10")

    def test_hashing_memory_is_bounded(self, monkeypatch):
        running, most, guard = 0, 0, threading.Lock()

        def slow(*args):
            nonlocal running, most
            with guard:
                running += 1
                most = max(most, running)
            time.sleep(0.02)
            with guard:
                running -= 1

        # New hashes, checks, and checks of old hashes all wait in the same line.
        monkeypatch.setattr(auth_service, "HASHER", SimpleNamespace(hash=slow, verify=slow))
        monkeypatch.setattr(auth_service.hashlib, "scrypt", lambda *_, **__: slow() or b"x" * 32)
        old = old_hash("x")
        work = [(auth_service.hash_password, ("x",)), (auth_service.verify_password, ("x", "$argon2id$")),
                (auth_service.verify_password, ("x", old))]
        threads = [threading.Thread(target=job, args=args) for job, args in work * 4]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert most == 2  # 64 MB each


# ── Logs ──────────────────────────────────────────────
class TestLogs:
    @pytest.mark.parametrize("line,kept", [
        ("/api/search?q=John%20Smith", "/api/search?[redacted]"),
        ("/api/feed/tok-en_1.ics", "/api/feed/[redacted].ics"),
        ("/api/feed/tok-en_1", "/api/feed/[redacted]"),
        ("/api/feed/tok-en_1.icsx", "/api/feed/[redacted]"),
        ("/api/feed/tok/en.ics?x=1", "/api/feed/[redacted].ics?[redacted]"),
        ("/api/feed/status", "/api/feed/status"),
        ("/api/fellows", "/api/fellows"),
    ])
    def test_access_log(self, line, kept):
        assert log_redaction.redact(line) == kept

    def test_a_crash_does_not_log_the_feed_token(self, anon_client, monkeypatch, caplog):
        from services import feed

        def crash(*args):
            raise RuntimeError("boom")

        monkeypatch.setattr(feed, "token_matches", crash)
        with caplog.at_level(logging.ERROR):
            assert anon_client.get("/api/feed/very-secret-token.ics").status_code == 500
        assert "boom" in caplog.text
        assert "very-secret-token" not in caplog.text


# ── Services the app calls ────────────────────────────
class TestOutgoing:
    @pytest.fixture
    def crossref(self, monkeypatch):
        """A local stand-in for Crossref; records the paths it was asked for."""
        import http.server

        from services.crossref import CrossrefService

        class Handler(http.server.BaseHTTPRequestHandler):
            paths, status, body, location = [], 200, b"{}", None

            def do_GET(self):
                Handler.paths.append(self.path)
                self.send_response(Handler.status)
                if Handler.location:
                    self.send_header("Location", Handler.location)
                self.end_headers()
                try:
                    self.wfile.write(Handler.body)
                except ConnectionError:
                    pass

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        monkeypatch.setattr(CrossrefService, "_base_url", f"{base}/works")
        Handler.base = base
        yield Handler
        server.shutdown()
        server.server_close()

    def test_a_doi_stays_one_path_segment(self, crossref):
        from services.crossref import CrossrefService

        crossref.body = json.dumps({"message": {"title": ["T"]}}).encode()
        assert CrossrefService().resolve_doi("10.1/../../members?x=1#y")["title"] == "T"
        assert crossref.paths == ["/works/10.1%2F..%2F..%2Fmembers%3Fx%3D1%23y"]

    def test_redirects_are_not_followed(self, crossref):
        from services.crossref import CrossrefService

        crossref.status, crossref.location = 302, f"{crossref.base}/internal"
        assert CrossrefService().resolve_doi("10.1/x") is None
        assert len(crossref.paths) == 1

    def test_an_endless_answer_is_cut_off(self, crossref, monkeypatch, caplog):
        from services.crossref import CrossrefService

        monkeypatch.setattr(CrossrefService, "_max_bytes", 1000)
        crossref.body = json.dumps({"message": {"title": ["T" * 5000]}}).encode()
        assert CrossrefService().resolve_doi("10.1/typed-by-user") is None
        assert "typed-by-user" not in caplog.text

    def test_a_slow_ai_provider_does_not_make_others_wait(self, monkeypatch):
        from services.ai_client import AiConfig
        from services.auto_labeler import AutoLabeler

        monkeypatch.setattr(AutoLabeler, "_ask_provider", lambda *args: pytest.fail("waited"))
        labeler = AutoLabeler(AiConfig("openrouter", "https://ai.example/v1", "some-model"))
        with AutoLabeler._busy:
            assert labeler.label_article("Cirrhosis", "", ["Hepatology"]) == ["Hepatology"]


# ── Bad input is refused, not a crash ─────────────────
class TestNoCrash:
    @pytest.mark.parametrize("path", [
        f"/api/articles?offset={10**30}", f"/api/audit?offset={10**30}",
        "/api/dashboard?today=9999-12-31",
    ])
    def test_reads(self, client, path):
        assert client.get(path).status_code == 422

    def test_pool_both(self, client):
        for title, pool in (("a", {"is_recommended": True}), ("b", {"is_required": True}), ("c", {})):
            client.put("/api/articles/new", json={"title": title, "abstract": "x", **pool})
        found = client.get("/api/articles", params={"pool": "both"}).json()["articles"]
        assert {row["title"] for row in found} == {"a", "b"}

    def test_projects(self, client):
        fellow = client.post("/api/fellows", json={"name": "Ada"}).json()["id"]
        made = client.post("/api/projects", json={"title": "x", "fellow_ids": [fellow, fellow]})
        assert made.status_code == 201 and len(made.json()["contributors"]) == 1
        assert client.put(f"/api/projects/{made.json()['id']}", json={"title": None}).status_code == 409

    @pytest.mark.parametrize("path", ["/api/call/import", "/api/rotations/upload"])
    def test_csv_with_an_enormous_cell(self, client, path):
        text = "date,shift_type,fellow\n2026-01-01," + "a" * 200_000 + ",x\n"
        assert client.post(path, files={"file": ("a.csv", text)}).status_code in (400, 422)

    def test_unstorable_characters(self, client):
        assert client.get("/api/articles/%ED%A0%80").status_code == 404
        response = client.post("/api/time-off", content=b'{"fellow_id":"\\ud800","start_date":'
                               b'"2026-01-01","end_date":"2026-01-01"}',
                               headers={"Content-Type": "application/json"})
        assert response.status_code == 422


def test_a_deleted_project_can_be_rebuilt_from_the_log(client, fellow_client):
    """Fellows may delete projects, so the log keeps the tasks and people too."""
    fellow = client.post("/api/fellows", json={"name": "Ada"}).json()["id"]
    body = {"title": "x", "fellow_ids": [fellow], "tasks": [{"title": "Collect data"}]}
    project = fellow_client.post("/api/projects", json=body).json()["id"]
    assert fellow_client.delete(f"/api/projects/{project}").status_code == 200
    entry = client.get("/api/audit", params={"entity": "project", "action": "delete"}).json()["entries"][0]
    assert entry["before"]["fellow_ids"] == [fellow]
    assert [task["title"] for task in entry["before"]["tasks"]] == ["Collect data"]


def test_export_neutralises_tab_and_return():
    assert call_logic.neutralize_cell("\t=1+1") == "'\t=1+1"
    assert call_logic.neutralize_cell("\r=1+1") == "'\r=1+1"
