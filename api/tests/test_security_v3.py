"""Regression tests for the security review of conference series, own logins and groups.

Each class is one confirmed finding; docs/SECURITY.md describes the outcome.
"""

import re
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import event

import database
from crud import conferences as crud
from crud import fellows as crud_fellows
from helpers import BASE_URL, CSRF, FELLOW_PASSWORD
from main import app
from schemas import HttpsUrlStr
from services import conference_access, phi_guard

PASSWORD = "maple-kettle-orbit-73"
START = date(2027, 1, 4)


def days(count, first=0):
    return [(START + timedelta(days=first + n)).isoformat() for n in range(count)]


@pytest.fixture
def join(client):
    """Somebody signed in with their own login."""
    def make(name, role="fellow"):
        person = client.post("/api/fellows", json={"name": name}).json()["id"]
        made = client.post("/api/accounts", json={"fellow_ids": [person], "role": role})
        who = TestClient(app, base_url=BASE_URL, headers=CSRF)
        joined = who.post("/api/auth/invite/accept", json={
            "code": made.json()["invites"][0]["code"], "password": PASSWORD})
        assert joined.status_code == 200, joined.text
        return who

    return make


@pytest.fixture
def club(client):
    """A journal club that trainees may schedule."""
    made = client.post("/api/conferences/series", json={
        "template": "journal_club", "name": "Club", "recurrence": "none",
        "trainees_can_schedule": True, "dates": days(1)})
    assert made.status_code == 201, made.text
    return made.json()["series"]["id"]


@pytest.fixture
def queries():
    """Every statement sent to the database while the test runs."""
    seen = []

    def note(conn, cursor, statement, *_):
        seen.append(statement)

    event.listen(database.engine, "before_cursor_execute", note)
    yield seen
    event.remove(database.engine, "before_cursor_execute", note)


# ── One small request must not hold up everybody ──────
class TestManySessionsAtOnce:
    NAMES = [{"name": f"Guest {chr(65 + n)}"} for n in range(20)]

    def add(self, who, club, dates, **values):
        return who.post("/api/conferences/sessions", json={
            "series_id": club, "dates": dates, "presenters": self.NAMES, **values})

    def test_the_people_list_is_read_once_not_per_name(self, client, club, queries):
        queries.clear()
        assert self.add(client, club, days(30, 1)).status_code == 201
        reads = [q for q in queries if re.search(r"FROM fellows\s*$", q)]
        assert 1 <= len(reads) <= 2  # who is meant, and setting them

    def test_typed_names_still_find_their_person(self, client, club):
        ada = client.post("/api/fellows", json={"name": "Ada"}).json()["id"]
        made = client.post("/api/conferences/sessions", json={
            "series_id": club, "dates": days(3, 1), "presenters": [{"name": " ada "}, {"name": "Guest"}]})
        for session in made.json()["sessions"]:
            assert [p["fellow_id"] for p in session["presenters"]] == [ada, None]

    def test_a_trainee_adds_a_few_dates_and_the_chief_many(self, client, fellow_client, club):
        most = conference_access.TRAINEE_DATES
        refused = self.add(fellow_client, club, days(most + 1, 1))
        assert refused.status_code == 422 and str(most) in refused.json()["detail"]
        assert self.add(fellow_client, club, days(most, 1)).status_code == 201
        assert self.add(client, club, days(most + 1, 100)).status_code == 201

    def test_a_trainee_cannot_fill_a_conference_without_end(self, client, fellow_client, club,
                                                            monkeypatch):
        monkeypatch.setattr(conference_access, "TRAINEE_SERIES_SESSIONS", 3)
        assert self.add(fellow_client, club, days(2, 1)).status_code == 201
        for refused in (
                self.add(fellow_client, club, days(1, 1), same_day=True),
                fellow_client.post("/api/schedule", json={"fellow_name": "Zed", "date": days(1, 9)[0]})):
            assert refused.status_code == 422 and "too many dates" in refused.json()["detail"]
        # Taking the open date that is there already adds nothing.
        assert fellow_client.post("/api/schedule", json={
            "fellow_name": "Zed", "date": days(1)[0]}).status_code == 201
        assert self.add(client, club, days(1, 9)).status_code == 201

    def test_a_class_takes_over_its_typed_names_in_one_pass(self, client, club, queries):
        made = self.add(client, club, days(20, 1)).json()["sessions"]
        queries.clear()
        added = client.post("/api/fellows/bulk", json={
            "people": [{"name": f"New {chr(65 + n)}"} for n in range(20)] + [{"name": "guest  a"}]})
        assert len(added.json()["created"]) == 21
        assert sum("conference_presenters.fellow_id IS NULL" in q for q in queries) == 1
        person = next(p["id"] for p in added.json()["created"] if p["name"] == "guest a")
        row = client.get(f"/api/conferences/sessions/{made[0]['id']}").json()
        assert row["presenters"][0]["fellow_id"] == person

    def test_logins_for_a_class_are_written_in_two_steps(self, client, db_session, queries):
        """One commit per change log entry kept everybody else waiting for seconds."""
        ids = [crud_fellows.create_fellow(db_session, f"Trainee {chr(65 + n)}").id for n in range(20)]
        queries.clear()
        commits = []

        def note(connection):
            commits.append(connection)

        event.listen(database.engine, "commit", note)
        try:
            made = client.post("/api/accounts", json={"fellow_ids": ids})
        finally:
            event.remove(database.engine, "commit", note)
        assert made.status_code == 201 and len(commits) == 2  # the logins, the change log
        everybody = [q for q in queries if "FROM accounts" in q and "WHERE" not in q]
        assert len(everybody) == 1
        entries = client.get("/api/audit", params={"entity": "account", "limit": 100}).json()["entries"]
        assert {(e["entity_id"], e["after"]["fellow_id"]) for e in entries} == {
            (i["account"]["id"], i["account"]["fellow_id"]) for i in made.json()["invites"]}

    def test_two_people_of_one_request_cannot_share_a_sign_in_name(self, client, db_session):
        ids = [crud_fellows.create_fellow(db_session, name).id for name in ("Zoe", "Zo\u00eb")]
        assert client.post("/api/accounts", json={"fellow_ids": ids}).status_code == 409
        assert client.get("/api/accounts").json()["accounts"] == []


# ── The shared password behind "change my password" ───
class TestGuessingTheSharedPassword:
    def change(self, who, current, new):
        return who.post("/api/auth/password", json={"current_password": current, "new_password": new})

    def test_changing_the_own_password_is_no_way_to_guess(self, join):
        ada, current = join("Ada"), PASSWORD
        for n in range(10):
            assert self.change(ada, current, f"harmless-guess-{n}-abc").status_code == 200
            current = f"harmless-guess-{n}-abc"
        refused = self.change(ada, current, FELLOW_PASSWORD)
        assert refused.status_code == 429 and "shared" not in refused.text
        assert ada.get("/api/auth/verify").status_code == 200  # not signed out by it
        assert self.change(join("Bo"), PASSWORD, "another-harmless-one").status_code == 200

    def test_a_password_that_is_too_short_does_not_count(self, join):
        ada = join("Ada")
        for _ in range(12):
            assert self.change(ada, PASSWORD, "short").status_code == 422
        assert self.change(ada, PASSWORD, "another-harmless-one").status_code == 200


# ── One person must not use up everybody's changes ────
def test_own_logins_have_their_own_allowance(join, fellow_client):
    """The test client is one address, as a hospital is."""
    ada, bo = join("Ada"), join("Bo")

    def attempt(who):
        return who.post("/api/time-off/x/cancel").status_code

    assert {attempt(ada) for _ in range(300)} == {404}
    assert attempt(ada) == 429
    assert attempt(bo) == attempt(fellow_client) == 404


# ── Patient information in links and topics ───────────
class TestLinks:
    check = staticmethod(TypeAdapter(HttpsUrlStr).validate_python)

    @pytest.mark.parametrize("tail", [
        "?q=" + quote("MRN 12345678"), "?q=" + quote(quote("MRN 12345678")),
        "?u=" + quote(quote(quote("https://y.example/?mrn=12345678"))),
        "mrn/12345678", "mrn/00/48/29/13", "mrn,12345678", "PatientMRN12345678",
        "?patientMrn=123456", '?q={"mrn":"123456"}', "?q=%7B%22mrn%22%3A%22123456%22%7D",
        "?q=MRN&#58;123456", "#mrn=123456", "?dob=03%252F04%252F1961", "dob/1961/03/04",
        "?s=123%252D45%252D6789", "patient/id/1234567",
    ])
    def test_refused(self, tail):
        with pytest.raises(ValidationError) as error:
            self.check("https://x.example/" + tail)
        assert "patient information" in str(error.value)

    def test_a_link_nobody_can_read_is_refused(self):
        hidden = "MRN 123456"
        for _ in range(9):
            hidden = quote(hidden, safe="")
        with pytest.raises(ValidationError, match="encoded too many times"):
            self.check("https://x.example/?q=" + hidden)

    @pytest.mark.parametrize("url", [
        "https://hospital.sharepoint.example/:p:/r/sites/GI/Shared%20Documents/M%26M%202027-01.pptx?d=w1a2b3c4d5e6f7&csf=1&web=1",
        "https://safelinks.example/?url=https%3A%2F%2Fdrive.example%2Ffile%2Fd%2F1aBcD_23456789%2Fview&data=05%7C02",
        "https://zoom.example/j/98765432101?pwd=QWJj.1", "https://pubmed.example/38412345/",
        "https://doi.org/10.1053/j.gastro.2024.01.015", "https://x.example/mRNA/1273", "https://x.example/100%25",
        "https://x.example/a+b/c%2Bd",
    ])
    def test_ordinary_links_are_fine_and_kept_as_typed(self, url):
        assert self.check(url) == url


@pytest.mark.parametrize("text", [
    "MRN/123456", "MRN, 123456", "MRN; 123456", 'MRN "123456"', "MRN \u201c123456\u201d", "mrn|123456",
    "MRNs 123456",
])
def test_a_label_and_its_number_are_blocked_whatever_is_between(text):
    assert phi_guard.find_violation(text, phi_guard.IDENTIFIERS)


@pytest.mark.parametrize("text", [
    "54M GI bleed", "72F melena", "54 yo GI bleed", "54yo", "54 y/o", "54 y.o. cirrhosis",
    "54-year-old with GI bleed", "Case: 81M", "J. S. 3/4/1961", "1961-03-04", "March 4, 1961", "4 Mar 1961",
])
def test_a_case_announced_by_age_is_blocked_in_topics(client, club, text):
    url = f"/api/conferences/sessions/{client.get('/api/conferences/sessions').json()['sessions'][0]['id']}"
    refused = client.put(url, json={"title": text})
    assert refused.status_code == 422 and "patient information" in refused.text
    assert phi_guard.find_violation(text, phi_guard.IDENTIFIERS) is None  # fine in an abstract


@pytest.mark.parametrize("text", [
    "10F stent", "24F", "32F chest tube", "$60M grant", "Core temp 38 F protocol", "A 10-year-old program",
    "MRN of the brachial plexus", "GEN 4F", "Guidelines from 1998 to 2020", "3/4/2027",
    "10.1016/1995.03.004", "Journal club 2027", "PGY-2, 3 and 4", "yo-yo dieting trial",
])
def test_ordinary_topics_are_not_blocked(text):
    phi_guard.check_text(text, phi_guard.STRICT)


# ── The erase procedure must find and remove everything
class TestErasing:
    """Follows the commands in docs/SECURITY.md."""

    DOCS = Path(__file__).resolve().parents[2] / "docs" / "SECURITY.md"

    def commands(self, word):
        text = self.DOCS.read_text().split("## Erase something completely")[1]
        found = re.findall(r'"((?:SELECT|DELETE) .*?)"\n', text)
        assert len(found) == 8
        return ([q.replace("some words from it", word) for q in found if q.startswith("SELECT")],
                {re.search(r"FROM (\w+)", q)[1]: q for q in found if q.startswith("DELETE")})

    def left(self, db, word):
        """Every table and column that still has the word."""
        tables = [name for (name,) in db.execute("select name from sqlite_master where type = 'table'")]
        return {f"{table}.{column[1]}" for table in tables
                for column in db.execute(f"pragma table_info({table})").fetchall()
                if db.execute(f"select 1 from {table} where cast({column[1]} as text) like ? limit 1",
                              (f"%{word}%",)).fetchone()}

    @pytest.mark.parametrize("word", ["Zebra", "M\u00fcller"])
    def test_nothing_is_left(self, client, club, word):
        first, second = client.post("/api/conferences/sessions", json={
            "series_id": club, "dates": days(2, 1)}).json()["sessions"]
        api = "/api/conferences/sessions"
        client.put(f"{api}/{first['id']}", json={"title": f"{word} talk", "presenters": [{"name": f"{word} Guest"}]})
        client.put(f"{api}/{second['id']}", json={
            "note": f"{word} note", "links": [{"title": word, "url": "https://x.example/a"}]})
        assert client.post(f"{api}/{first['id']}/push-back", json={}).status_code == 200
        client.post(api, json={"series_id": club, "dates": days(2, 30), "title": f"{word} twice"})
        person = client.post("/api/fellows/bulk", json={"people": [{"name": f"{word} Person"}]}).json()
        path = database.engine.url.database
        with closing(sqlite3.connect(path)) as db:
            db.execute("insert into events (id, date, title, kind, created_at) values "
                       "('old', '2026-01-01', ?, 'other', '2026-01-01 00:00:00.000000')", (word,))
            db.commit()

        for row in client.get(api).json()["sessions"]:
            if word in str(row):
                assert client.delete(f"{api}/{row['id']}").status_code == 200
        assert client.delete(f"/api/fellows/{person['created'][0]['id']}").status_code == 200

        searches, deletions = self.commands(word)
        with closing(sqlite3.connect(path)) as db:
            assert self.left(db, word) >= {"audit_log.after", "events.title", "conference_pushes.snapshot_json"}
            for search in searches:
                table = re.search(r"FROM (\w+)", search)[1]
                at = 0 if table == "audit_log" else 1  # the column the text points to
                for row in db.execute(search).fetchall():
                    db.execute(deletions[table].replace("THE-ID", row[at]))
            db.commit()
            assert self.left(db, word) == set()


def test_adopting_names_never_doubles_a_presenter(client, club, db_session):
    """Somebody listed by id and by a typed name on one session."""
    ada = client.post("/api/fellows", json={"name": "Ada"}).json()["id"]
    row = client.post("/api/conferences/sessions", json={
        "series_id": club, "dates": days(1, 5), "presenters": [{"fellow_id": ada}, {"name": "Ada B"}]}
    ).json()["sessions"][0]
    person = db_session.get(crud.Fellow, ada)
    person.name = "Ada B"
    db_session.flush()
    crud.adopt_names(db_session, [person])
    db_session.commit()
    shown = client.get(f"/api/conferences/sessions/{row['id']}").json()["presenters"]
    assert [p["fellow_id"] for p in shown] == [ada, None]
