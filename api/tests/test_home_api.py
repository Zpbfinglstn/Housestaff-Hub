"""Phase 5b: events, announcements, resources, dashboard and the .ics feed.

Dates follow the real 2026 calendar (2026-09-08 is a Tuesday; the upcoming
weekend is 2026-09-12/13). The dashboard and feed take a fixed ``today``
where the code allows it, so everything here is deterministic.
"""

from datetime import date, datetime, time, timedelta

import pytest

from crud import call as crud_call
from crud import fellows as crud_fellows
from crud import presentations as crud_presentations
from crud import projects as crud_projects
from crud import requests as crud_requests
from crud import rotations as crud_rotations
from models import FeedToken
from services import call_logic, clock, feed as feed_service, ics


@pytest.fixture
def call_db(db_session):
    crud_call.seed_shift_types(db_session)
    return db_session


@pytest.fixture
def people(call_db):
    names = ["Ada", "Bo", "Cy", "Dee"]
    return {name: str(crud_fellows.create_fellow(call_db, name).id) for name in names}


@pytest.fixture
def type_ids(call_db):
    return {row.key: str(row.id) for row in crud_call.list_shift_types(call_db)}


@pytest.fixture(autouse=True)
def _fresh_feed_limiter():
    """The rate limiter is process-wide; never let one test exhaust it."""
    feed_service.feed_limiter.reset()
    yield
    feed_service.feed_limiter.reset()


def _shift(client, people, type_ids, day, key, fellow):
    return client.post(
        "/api/call/shifts",
        json={"date": day.isoformat(), "shift_type_id": type_ids[key],
              "fellow_id": people[fellow]},
    )


def _event(client, day, title, **extra):
    return client.post("/api/events", json={"date": day.isoformat(), "title": title, **extra})


# ── Events ────────────────────────────────────────────
class TestEvents:
    def test_create_list_and_date_filter(self, client, people):
        created = _event(client, date(2026, 9, 1), "Demo Journal Club",
                         start_time="12:00:00", kind="journal_club",
                         presenter_fellow_id=people["Ada"], location="Demo Hall",
                         note="Fictional demo event")
        assert created.status_code == 201, created.text
        row = created.json()["events"][0]
        assert row["title"] == "Demo Journal Club" and row["kind"] == "journal_club"
        assert row["presenter_name"] == "Ada" and row["start_time"] == "12:00:00"
        _event(client, date(2026, 9, 20), "Demo Deadline", kind="deadline")

        everything = client.get("/api/events").json()["events"]
        assert len(everything) == 2
        window = client.get("/api/events",
                            params={"start": "2026-09-10", "end": "2026-09-30"}).json()["events"]
        assert [row["title"] for row in window] == ["Demo Deadline"]
        # Inverted ranges are refused, not silently empty.
        assert client.get("/api/events",
                          params={"start": "2026-09-30", "end": "2026-09-01"}).status_code == 422

    def test_weekly_repeats(self, client):
        created = _event(client, date(2026, 9, 8), "Demo Didactic", repeats=3)
        assert created.status_code == 201
        dates = [row["date"] for row in created.json()["events"]]
        assert dates == ["2026-09-08", "2026-09-15", "2026-09-22"]
        # 52 is the ceiling; 0 and 53 are refused by the schema.
        assert _event(client, date(2026, 9, 8), "Demo Long", repeats=52).status_code == 201
        assert _event(client, date(2026, 9, 8), "Demo Zero", repeats=0).status_code == 422
        assert _event(client, date(2026, 9, 8), "Demo Many", repeats=53).status_code == 422

    def test_update_and_delete(self, client):
        created = _event(client, date(2026, 9, 8), "Demo Meeting", kind="meeting",
                         location="Demo Hall")
        event_id = created.json()["events"][0]["id"]
        updated = client.put(f"/api/events/{event_id}",
                             json={"title": "Demo Meeting II", "location": None})
        assert updated.status_code == 200
        assert updated.json()["title"] == "Demo Meeting II"
        assert updated.json()["location"] is None
        assert client.put("/api/events/nope", json={"title": "X"}).status_code == 404
        assert client.delete(f"/api/events/{event_id}").status_code == 200
        assert client.get("/api/events").json()["events"] == []
        assert client.delete(f"/api/events/{event_id}").status_code == 404

    def test_phi_guard_on_free_text(self, client, people):
        bad = [
            {"title": "Demo call 555-123-4567"},
            {"title": "Demo Talk", "location": "Ward bed 12"},
            {"title": "Demo Talk", "note": "patient MRN 87654321"},
        ]
        for extra in bad:
            body = {"date": "2026-09-08", **extra}
            assert client.post("/api/events", json=body).status_code == 422, extra

    def test_presenter_must_be_active_fellow(self, client, call_db, people):
        attending = crud_fellows.create_fellow(call_db, "Attending Person", role="attending")
        sleeping = crud_fellows.create_fellow(call_db, "Sleeping", active=False)
        assert _event(client, date(2026, 9, 8), "X",
                      presenter_fellow_id=str(attending.id)).status_code == 422
        assert _event(client, date(2026, 9, 8), "X",
                      presenter_fellow_id=str(sleeping.id)).status_code == 422
        assert _event(client, date(2026, 9, 8), "X",
                      presenter_fellow_id="nope").status_code == 404

    def test_presenter_tally_counts_presentations_and_events(self, client, call_db, people):
        crud_presentations.create_presentation(call_db, None, "Ada", "2026-09-10")
        _event(client, date(2026, 9, 15), "Demo Talk",
               presenter_fellow_id=people["Ada"])
        _event(client, date(2026, 10, 1), "Demo Outside",
               presenter_fellow_id=people["Bo"])  # outside the range
        crud_fellows.create_fellow(call_db, "Sleeping", active=False)

        body = client.get("/api/events/presenter-tally",
                          params={"start": "2026-09-01", "end": "2026-09-30"}).json()
        assert (body["start"], body["end"]) == ("2026-09-01", "2026-09-30")
        rows = {row["name"]: row for row in body["fellows"]}
        assert rows["Ada"] == {"fellow_id": people["Ada"], "name": "Ada",
                               "presentations": 1, "events": 1, "total": 2}
        assert rows["Bo"]["total"] == 0
        assert "Sleeping" not in rows  # only active fellows are tallied
        assert client.get("/api/events/presenter-tally",
                          params={"start": "2026-09-30", "end": "2026-09-01"}).status_code == 422

    def test_presenter_tally_default_range_is_academic_year(self, client):
        body = client.get("/api/events/presenter-tally").json()
        expected = call_logic.academic_year(clock.today())
        assert (body["start"], body["end"]) == tuple(day.isoformat() for day in expected)

    def test_fellow_cannot_write_events(self, fellow_client):
        assert fellow_client.post("/api/events",
                                  json={"date": "2026-09-08", "title": "X"}).status_code == 403


# ── Announcements ─────────────────────────────────────
class TestAnnouncements:
    def test_crud_and_pinned_first_order(self, client):
        unpinned = client.post("/api/announcements",
                               json={"title": "Second Notice", "body": "Fictional body."})
        pinned = client.post("/api/announcements",
                             json={"title": "Pinned Notice", "body": "Fictional body.",
                                   "pinned": True})
        assert unpinned.status_code == 201 and pinned.status_code == 201
        titles = [row["title"] for row in client.get("/api/announcements").json()["announcements"]]
        assert titles[0] == "Pinned Notice" and "Second Notice" in titles

        updated = client.put(f"/api/announcements/{pinned.json()['id']}",
                             json={"pinned": False})
        assert updated.status_code == 200 and updated.json()["pinned"] is False
        # Non-nullable fields refuse explicit nulls.
        assert client.put(f"/api/announcements/{pinned.json()['id']}",
                          json={"pinned": None}).status_code == 422
        assert client.delete(f"/api/announcements/{unpinned.json()['id']}").status_code == 200
        assert client.delete("/api/announcements/nope").status_code == 404

    def test_phi_guard(self, client):
        assert client.post("/api/announcements",
                           json={"title": "Notice", "body": "call 555-123-4567"}).status_code == 422
        assert client.post("/api/announcements",
                           json={"title": "Notice 555-123-4567", "body": "Fine."}).status_code == 422

    def test_expires_on_is_inclusive_on_dashboard(self, client, people, type_ids):
        _shift(client, people, type_ids, date(2026, 9, 8), "weeknight", "Ada")
        client.post("/api/announcements", json={
            "title": "Old Notice", "body": "Gone.", "expires_on": "2026-09-07"})
        client.post("/api/announcements", json={
            "title": "Today Notice", "body": "Still up.", "expires_on": "2026-09-08"})
        body = client.get("/api/dashboard", params={"today": "2026-09-08"}).json()
        titles = {row["title"] for row in body["announcements"]}
        assert titles == {"Today Notice"}
        # The management list still shows everything.
        assert len(client.get("/api/announcements").json()["announcements"]) == 2


# ── Resources ─────────────────────────────────────────
class TestResources:
    def test_crud_and_url_validation(self, client):
        created = client.post("/api/resources", json={
            "title": "Demo Guide", "url": "https://example.org/guide",
            "category": "Demo"})
        assert created.status_code == 201, created.text
        resource_id = created.json()["id"]
        for bad_url in ("javascript:alert(1)", "ftp://example.org/x", "not a url"):
            assert client.post("/api/resources", json={
                "title": "X", "url": bad_url}).status_code == 422, bad_url
        assert client.post("/api/resources", json={
            "title": "Guide 555-123-4567", "url": "https://example.org"}).status_code == 422

        updated = client.put(f"/api/resources/{resource_id}", json={"category": None})
        assert updated.status_code == 200 and updated.json()["category"] is None
        assert client.put(f"/api/resources/{resource_id}",
                          json={"url": None}).status_code == 422
        assert client.delete(f"/api/resources/{resource_id}").status_code == 200
        assert client.get("/api/resources").json()["resources"] == []

    def test_fellow_cannot_write_resources(self, fellow_client):
        assert fellow_client.post("/api/resources",
                                  json={"title": "X", "url": "https://example.org"}).status_code == 403


# ── Dashboard ─────────────────────────────────────────
class TestDashboard:
    TODAY = date(2026, 9, 8)  # Tuesday

    def test_full_dashboard(self, client, call_db, people, type_ids):
        today = self.TODAY
        _shift(client, people, type_ids, today, "weeknight", "Ada")
        _shift(client, people, type_ids, date(2026, 9, 12), "weekend_call", "Bo")
        _shift(client, people, type_ids, date(2026, 9, 13), "weekend_rounds", "Cy")
        # Seven future shifts for Ada; the dashboard shows only the next five.
        for offset in (0, 7, 14, 21, 28, 35, 42):
            _shift(client, people, type_ids,
                   date.fromordinal(today.toordinal() + offset), "weeknight", "Ada")

        _event(client, today, "Demo Deadline")  # all-day, today
        _event(client, date(2026, 9, 10), "Demo Journal Club", start_time="12:00:00")
        _event(client, date(2026, 9, 25), "Demo Too Far")  # beyond 14 days
        crud_presentations.create_presentation(call_db, None, "Cy", "2026-09-14")

        crud_rotations.replace_schedule(call_db, {
            "month_label": "September 2026", "start_date": "2026-09-01",
            "end_date": "2026-09-30", "fellows": ["Bo"],
            "entries": [
                {"date": "2026-09-08", "fellow_name": "Bo", "rotation": "Demo Wards",
                 "am": "Demo Clinic AM", "pm": "Demo Procedure PM"},
                {"date": "2026-09-09", "fellow_name": "Cy", "rotation": "Demo Clinic",
                 "am": "Demo Clinic AM", "pm": None},
            ],
        })

        client.post("/api/announcements", json={
            "title": "Old Notice", "body": "Gone.", "expires_on": "2026-09-07"})
        client.post("/api/announcements", json={
            "title": "Pinned Notice", "body": "Up.", "pinned": True})
        client.post("/api/announcements", json={"title": "Plain Notice", "body": "Up."})

        crud_projects.create_project(call_db, title="Soon Project", project_type="qi",
                                     stage="analysis", target_date=date(2026, 10, 1))
        crud_projects.create_project(call_db, title="Far Project", project_type="qi",
                                     stage="analysis", target_date=date(2026, 12, 1))
        crud_projects.create_project(call_db, title="Past Project", project_type="qi",
                                     stage="analysis", target_date=date(2026, 8, 1))

        crud_requests.create_time_off(call_db, fellow_id=people["Dee"],
                                      start_date=date(2026, 9, 20),
                                      end_date=date(2026, 9, 22), kind="vacation")
        swap_shift = crud_call.bulk_create_shifts(
            call_db, [{"date": date(2026, 9, 15), "shift_type_id": type_ids["weeknight"],
                       "fellow_id": people["Bo"]}], source="test")[0]
        crud_requests.create_swap_request(call_db, shift_id=swap_shift.id,
                                          from_fellow_id=people["Bo"],
                                          to_fellow_id=people["Cy"], note="Demo swap")

        body = client.get("/api/dashboard",
                          params={"today": today.isoformat(),
                                  "fellow_id": people["Ada"]}).json()

        assert body["today"] == "2026-09-08"
        assert [row["fellow_name"] for row in body["on_call_today"]] == ["Ada"]
        assert body["on_call_today"][0]["shift_type_name"] == "Weeknight"
        assert body["next_weekend_start"] == "2026-09-12"
        assert {row["fellow_name"] for row in body["next_weekend"]} == {"Bo", "Cy"}

        upcoming = [(row["date"], row["kind"], row["title"], row["start_time"])
                    for row in body["upcoming"]]
        assert ("2026-09-08", "event", "Demo Deadline", None) in upcoming
        assert ("2026-09-10", "event", "Demo Journal Club", "12:00:00") in upcoming
        assert ("2026-09-14", "presentation", "Journal Club", None) in upcoming
        assert all(row[0] <= "2026-09-22" for row in upcoming)  # 14-day window
        # All-day items lead their day.
        day_rows = [row for row in upcoming if row[0] == "2026-09-08"]
        assert day_rows[0][3] is None

        assert [row["date"] for row in body["rotations_today"]] == ["2026-09-08"]
        assert body["rotations_today"][0]["fellow_name"] == "Bo"

        announcement_titles = [row["title"] for row in body["announcements"]]
        assert announcement_titles[0] == "Pinned Notice"
        assert "Old Notice" not in announcement_titles and "Plain Notice" in announcement_titles

        assert [row["title"] for row in body["project_targets"]] == ["Soon Project"]
        assert (body["pending_time_off"], body["pending_swaps"]) == (1, 1)

        fellow_shifts = body["fellow_shifts"]
        assert len(fellow_shifts) == 5
        assert [row["date"] for row in fellow_shifts] == sorted(row["date"] for row in fellow_shifts)
        assert all(row["fellow_name"] == "Ada" for row in fellow_shifts)

    def test_dashboard_without_fellow_has_no_fellow_shifts(self, client, people, type_ids):
        _shift(client, people, type_ids, date(2026, 9, 8), "weeknight", "Ada")
        body = client.get("/api/dashboard", params={"today": "2026-09-08"}).json()
        assert body["fellow_shifts"] == []
        assert len(body["on_call_today"]) == 1

    def test_next_weekend_on_a_sunday_is_the_weekend_already_under_way(
            self, client, people, type_ids):
        # 2026-09-13 is a Sunday; the weekend under way is 09-12/13.
        _shift(client, people, type_ids, date(2026, 9, 12), "weekend_call", "Bo")
        _shift(client, people, type_ids, date(2026, 9, 13), "weekend_rounds", "Cy")
        body = client.get("/api/dashboard", params={"today": "2026-09-13"}).json()
        assert body["next_weekend_start"] == "2026-09-12"
        assert {row["fellow_name"] for row in body["next_weekend"]} == {"Bo", "Cy"}

    def test_project_targets_skip_completed_projects(self, client, call_db):
        crud_projects.create_project(call_db, title="Done Project", project_type="qi",
                                     stage="complete", target_date=date(2026, 9, 20))
        crud_projects.create_project(call_db, title="Open Project", project_type="qi",
                                     stage="analysis", target_date=date(2026, 9, 21))
        body = client.get("/api/dashboard", params={"today": "2026-09-08"}).json()
        assert [row["title"] for row in body["project_targets"]] == ["Open Project"]


# ── ICS builder (unit) ────────────────────────────────
class TestIcsBuilder:
    def test_escape_text(self):
        assert ics.escape_text("a,b;c\\d\ne") == "a\\,b\\;c\\\\d\\ne"

    def test_fold_never_exceeds_75_octets_and_round_trips(self):
        original = "SUMMARY:" + "Long " * 30 + "é" * 40 + " tail"
        folded = ics.fold(original)
        assert all(len(line.encode("utf-8")) <= 75 for line in folded)
        assert ics.unfold("\r\n".join(folded)) == [original]

    def test_build_ics_shape(self):
        text = ics.build_ics([
            {"uid": "call-1@housestaff-hub", "day": date(2026, 9, 8),
             "start_time": None, "summary": "Weeknight — Ada"},
            {"uid": "event-1@housestaff-hub", "day": date(2026, 9, 10),
             "start_time": time(12, 30), "summary": "Demo, Talk", "location": "Demo Hall"},
        ], now=datetime(2026, 9, 1, 0, 0, 0))
        assert "\r\n" in text and text.replace("\r\n", "").count("\n") == 0
        assert text.endswith("\r\n")
        lines = ics.unfold(text)
        assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
        assert "DTSTART;VALUE=DATE:20260908" in lines
        assert "DTSTART:20260910T123000" in lines
        assert "SUMMARY:Demo\\, Talk" in lines
        assert "LOCATION:Demo Hall" in lines
        assert all(len(raw.encode("utf-8")) <= 75 for raw in text.split("\r\n"))


# ── Feed ──────────────────────────────────────────────
class TestFeed:
    def _token(self, client):
        response = client.post("/api/feed/token")
        assert response.status_code == 200, response.text
        return response.json()

    def test_token_lifecycle(self, client, db_session, anon_client, people, type_ids):
        issued = self._token(client)
        token = issued["token"]
        assert len(token) == 43  # 256 bits, url-safe
        assert issued["feed_url"].endswith(f"/api/feed/{token}.ics")

        # Only the SHA-256 is stored, never the plaintext.
        row = db_session.query(FeedToken).first()
        assert row is not None and row.token_hash == feed_service.hash_token(token)
        assert token not in row.token_hash
        # The plaintext never reaches the audit log either.
        audit_text = client.get("/api/audit").text
        assert token not in audit_text

        status = client.get("/api/feed/status").json()
        assert status["exists"] is True and status["created_at"] is not None

        # Public fetch works without a session.
        served = anon_client.get(f"/api/feed/{token}.ics")
        assert served.status_code == 200
        assert served.headers["content-type"].startswith("text/calendar")
        assert anon_client.get("/api/feed/wrongtoken000.ics").status_code == 404

        # Revoking kills the token; regenerating replaces it.
        assert client.delete("/api/feed/token").status_code == 200
        assert client.get("/api/feed/status").json()["exists"] is False
        assert anon_client.get(f"/api/feed/{token}.ics").status_code == 404
        assert client.delete("/api/feed/token").status_code == 404

        second = self._token(client)
        assert second["token"] != token
        assert anon_client.get(f"/api/feed/{token}.ics").status_code == 404
        assert anon_client.get(f"/api/feed/{second['token']}.ics").status_code == 200

    def test_feed_with_no_token_is_404(self, anon_client):
        assert anon_client.get("/api/feed/anything.ics").status_code == 404

    def test_ics_content_rules(self, client, db_session, anon_client, people, type_ids):
        # The feed always starts at the real today, so anchor the data there.
        today = clock.today()
        _shift(client, people, type_ids, today, "weeknight", "Ada")
        _event(client, today + timedelta(days=2),
               "Demo, Talk; Lab \\ Night",
               start_time="12:00:00", location="Demo Hall",
               note="ZZTOPSECRETNOTE must never ship")
        issued = self._token(client)
        token = issued["token"]

        first = anon_client.get(f"/api/feed/{token}.ics").text
        second = anon_client.get(f"/api/feed/{token}.ics").text
        # Stable UIDs across fetches.
        def uids(text):
            return sorted(line for line in ics.unfold(text) if line.startswith("UID:"))
        assert uids(first) == uids(second) and uids(first)
        # Only CRLF line endings, folded at 75 octets.
        assert first.replace("\r\n", "").count("\n") == 0
        assert all(len(raw.encode("utf-8")) <= 75 for raw in first.split("\r\n"))

        lines = ics.unfold(first)
        assert "SUMMARY:Weeknight — Ada" in lines  # shift type name + fellow name
        assert f"DTSTART;VALUE=DATE:{today.strftime('%Y%m%d')}" in lines  # all-day call
        assert "SUMMARY:Demo\\, Talk\\; Lab \\\\ Night" in lines  # RFC 5545 escaping
        assert "LOCATION:Demo Hall" in lines
        assert "ZZTOPSECRETNOTE" not in first  # notes never ship
        assert f"DTSTART:{(today + timedelta(days=2)).strftime('%Y%m%d')}T120000" in lines

    def test_rate_limit(self, client, db_session, anon_client, monkeypatch):
        token = self._token(client)["token"]
        monkeypatch.setattr(feed_service, "feed_limiter",
                            feed_service.FeedRateLimiter(limit=2, window=60.0))
        assert anon_client.get(f"/api/feed/{token}.ics").status_code == 200
        assert anon_client.get(f"/api/feed/{token}.ics").status_code == 200
        blocked = anon_client.get(f"/api/feed/{token}.ics")
        assert blocked.status_code == 429

    def test_constant_time_hash_comparison(self, db_session):
        token = feed_service.new_token()
        feed_service.store_token(db_session, token)
        assert feed_service.token_matches(db_session, token) is True
        assert feed_service.token_matches(db_session, token[:-1] + "x") is False
        assert feed_service.token_matches(db_session, "") is False


# ── Log redaction ─────────────────────────────────────
class TestLogRedaction:
    def test_redact_and_filter(self):
        import logging

        from services import log_redaction

        assert log_redaction.redact(
            "GET /api/feed/abc123XYZ.ics HTTP/1.1") == "GET /api/feed/[redacted].ics HTTP/1.1"
        record = logging.LogRecord(
            "uvicorn.access", 20, __file__, 1,
            '%s - "%s %s HTTP/%s" %s', ("1.2.3.4", "GET", "/api/feed/abc123.ics", "1.1", 200),
            None)
        log_redaction.FeedTokenRedactor().filter(record)
        assert record.args[2] == "/api/feed/[redacted].ics"

    def test_install_is_idempotent(self):
        import logging

        from services import log_redaction

        logger = logging.getLogger("uvicorn.access")

        def redactors():
            return [item for item in logger.filters if isinstance(item, log_redaction.FeedTokenRedactor)]

        # create_app() already installed one at import time; installing again
        # must not stack duplicates.
        assert len(redactors()) == 1
        log_redaction.install()
        log_redaction.install()
        assert len(redactors()) == 1