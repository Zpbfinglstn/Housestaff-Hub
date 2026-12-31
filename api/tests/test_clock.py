"""The program's local date decides what "today" is, not the server's UTC date.

The clock is frozen at 02:30 UTC on 15 September 2026. In New York it is still
the evening of the 14th, so the shift of the 14th is under way, not past.
"""

import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from config import Settings, settings
from crud import call as crud_call
from crud import fellows as crud_fellows
from helpers import add_presentation
from models import Announcement, Article
from services import clock

ROOT = Path(__file__).resolve().parents[2]
EVENING = datetime(2026, 9, 15, 2, 30, tzinfo=timezone.utc)
LOCAL, UTC = date(2026, 9, 14), date(2026, 9, 15)


@pytest.fixture(params=["America/New_York", "UTC"])
def today(request, monkeypatch):
    """The date each zone has at that moment."""
    monkeypatch.setattr(settings, "TZ", request.param)
    monkeypatch.setattr(clock, "_now", lambda: EVENING)
    return LOCAL if request.param != "UTC" else UTC


@pytest.fixture
def chief(client, db_session):
    crud_call.seed_shift_types(db_session)
    people = {n: str(crud_fellows.create_fellow(db_session, n).id) for n in ("Ada", "Bo")}
    types = {row.key: str(row.id) for row in crud_call.list_shift_types(db_session)}

    def shift(day, name):
        response = client.post("/api/call/shifts", json={
            "date": day.isoformat(), "shift_type_id": types["weeknight"], "fellow_id": people[name]})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    client.shift, client.people = shift, people
    return client


class TestToday:
    def test_follows_the_time_zone(self, today):
        assert clock.today() == today

    def test_daylight_saving_time(self, monkeypatch):
        monkeypatch.setattr(settings, "TZ", "America/New_York")
        for month, expected in ((7, date(2026, 7, 2)), (12, date(2026, 12, 1))):
            # 04:30 UTC is 00:30 in summer and 23:30 the day before in winter.
            now = datetime(2026, month, 2, 4, 30, tzinfo=timezone.utc)
            monkeypatch.setattr(clock, "_now", lambda now=now: now)
            assert clock.today() == expected

    def test_dashboard(self, chief, today):
        chief.shift(LOCAL, "Ada")
        chief.shift(UTC, "Bo")
        body = chief.get("/api/dashboard", params={"fellow_id": chief.people["Ada"]}).json()
        assert body["today"] == today.isoformat()
        assert [s["fellow_name"] for s in body["on_call_today"]] == [
            "Ada" if today == LOCAL else "Bo"]
        assert len(body["fellow_shifts"]) == (1 if today == LOCAL else 0)

    def test_an_announcement_expires_at_local_midnight(self, chief, today, db_session):
        db_session.add(Announcement(title="Until the 14th", body="x", expires_on=LOCAL))
        db_session.commit()
        shown = chief.get("/api/dashboard").json()["announcements"]
        assert len(shown) == (1 if today == LOCAL else 0)

    def test_tonights_shift_can_still_repay_a_debt(self, chief, today):
        covered = chief.shift(date(2026, 9, 10), "Ada")
        debt = chief.post(f"/api/call/shifts/{covered}/cover",
                          json={"coverer_fellow_id": chief.people["Bo"]}).json()["payback"]
        tonight = chief.shift(LOCAL, "Bo")
        url = f"/api/call/paybacks/{debt['id']}"
        offered = [o["shift"]["id"] for o in chief.get(f"{url}/options").json()["options"]]
        applied = chief.post(f"{url}/apply", json={"shift_id": tonight})
        if today == LOCAL:
            assert offered == [tonight] and applied.status_code == 200
        else:
            assert offered == [] and applied.status_code == 422

    def test_calendar_feed_and_journal_club(self, chief, today, anon_client, db_session):
        chief.shift(LOCAL, "Ada")
        db_session.add(Article(title="T", abstract="A", status="in_pool"))
        db_session.commit()
        add_presentation(db_session, "Ada", LOCAL)
        token = chief.post("/api/feed/token").json()["token"]
        in_feed = "20260914" in anon_client.get(f"/api/feed/{token}.ics").text
        upcoming = chief.get("/api/schedule/upcoming").json()["upcoming"]
        assert (in_feed, len(upcoming)) == ((True, 1) if today == LOCAL else (False, 0))


class TestAcademicYear:
    """At 02:30 UTC on July 1 the old year is not over in New York."""

    @pytest.mark.parametrize("zone,start", [("America/New_York", "2025-07-01"),
                                            ("UTC", "2026-07-01")])
    def test_defaults(self, chief, monkeypatch, zone, start):
        monkeypatch.setattr(settings, "TZ", zone)
        monkeypatch.setattr(clock, "_now",
                            lambda: datetime(2026, 7, 1, 2, 30, tzinfo=timezone.utc))
        assert chief.get("/api/call/tally").json()["start"] == start
        assert chief.get("/api/events/presenter-tally").json()["start"] == start
        first = chief.get("/api/call/months").json()["months"][0]
        assert f"{first['year']}-{first['month']:02}-01" == start
        assert chief.get("/api/call/holiday-history").json()["years"][-1] == int(start[:4])


class TestSetting:
    def test_the_browser_is_told(self, client, monkeypatch):
        assert client.get("/api/auth/verify").json()["time_zone"] == "UTC"
        monkeypatch.setattr(settings, "TZ", "America/Chicago")
        assert client.get("/api/auth/verify").json()["time_zone"] == "America/Chicago"

    @pytest.mark.parametrize("value", ["New York", "America/Nowhere", "../../etc/passwd", "/etc/passwd"])
    def test_a_typo_is_refused(self, value):
        with pytest.raises(ValidationError, match="America/New_York"):
            Settings(TZ=value)

    def test_empty_means_utc(self, monkeypatch):
        monkeypatch.setenv("TZ", "")  # what Compose passes for a blank line in .env
        assert Settings().TZ == "UTC"

    def test_change_log_days_are_local_days(self, client, monkeypatch, db_session):
        from models import AuditLog

        db_session.query(AuditLog).delete()
        db_session.add(AuditLog(entity="event", action="create", actor_role="chief",
                                created_at=datetime(2026, 9, 15, 2, 30)))
        db_session.commit()

        def on(day):
            return client.get("/api/audit", params={
                "since": f"{day}T00:00:00", "until": f"{day}T23:59:59.999999"}).json()["total"]

        assert (on(LOCAL), on(UTC)) == (0, 1)
        monkeypatch.setattr(settings, "TZ", "America/New_York")
        assert (on(LOCAL), on(UTC)) == (1, 0)


def test_nothing_reads_the_server_date_directly():
    """``date.today()`` follows the machine; ``new Date()`` the visitor's laptop."""
    for folder, suffix, pattern, allowed in (
            (ROOT / "api", ".py", r"\bdate\.today\(\)|datetime\.now\(\)", set()),
            (ROOT / "frontend" / "src", ".js*", r"new Date\(\)", {"dates.js"})):
        for path in folder.rglob(f"*{suffix}"):
            parts = path.relative_to(folder).parts
            if parts[0] in {"tests", ".venv", "data"} or path.name in allowed:
                continue
            assert not re.search(pattern, path.read_text()), path
