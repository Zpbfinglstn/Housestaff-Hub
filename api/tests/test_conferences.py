"""Conference series and sessions, through the API.

The clock stands at Tuesday 1 September 2026; 3 September is a Thursday.
"""

from datetime import date, datetime, timedelta, timezone

import pytest

from crud import conferences as crud
from crud import fellows as crud_fellows
from crud import requests as crud_requests
from models import Article, ConferenceSession, Holiday
from services import clock, people as people_service

TODAY = date(2026, 9, 1)
BASE = "/api/conferences"


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    monkeypatch.setattr(clock, "_now", lambda: datetime(2026, 9, 1, 12, tzinfo=timezone.utc))


@pytest.fixture
def people(db_session):
    return {name: crud_fellows.create_fellow(db_session, name).id for name in ("Ada", "Bo", "Cy", "Dee")}


@pytest.fixture
def chief(client):
    return Caller(client)


@pytest.fixture
def trainee(fellow_client):
    return Caller(fellow_client)


class Caller:
    def __init__(self, client):
        self.client = client

    def __call__(self, method, path, status=200, /, **body):
        response = self.client.request(method, BASE + path, json=body)
        assert response.status_code == status, response.text
        return response.json()

    def get(self, path, status=200, **params):
        response = self.client.get(BASE + path, params=params)
        assert response.status_code == status, response.text
        return response.json()

    def series(self, status=201, /, **body):
        body = {"name": "Case conference", "recurrence": "weekly", "start_date": "2026-09-03",
                "start_time": "12:00", "location": "Room 4", **body}
        found = self("POST", "/series", status, **body)
        return found["series"] if status == 201 else found

    def sessions(self, series, **params):
        return self.get("/sessions", series_id=series["id"], **params)["sessions"]

    def on(self, series, day):
        found = [s for s in self.sessions(series) if s["date"] == day]
        assert len(found) == 1, (day, found)
        return found[0]

    def dates(self, series, **params):
        return [s["date"] for s in self.sessions(series, **params)]

    def assign(self, session, *ids, **fields):
        return self("PUT", f"/sessions/{session['id']}",
                    presenters=[{"fellow_id": i} for i in ids], **fields)


def weeks(first, count, step=1):
    first = date.fromisoformat(first)
    return [(first + timedelta(weeks=n * step)).isoformat() for n in range(count)]


def names(session):
    return [p["name"] for p in session["presenters"]]


# ── Templates and series ──────────────────────────────
class TestSeries:
    def test_every_template_makes_a_series(self, chief):
        templates = chief.get("/templates")["templates"]
        assert [t["key"] for t in templates] == [
            "journal_club", "mm", "didactic", "radiology", "pathology", "grand_rounds",
            "board_review", "research_meeting", "blank"]
        for template in templates:
            made = chief("POST", "/series", 201, template=template["key"])["series"]
            assert made["name"] == template["name"] and made["recurrence"] == "none"
            for field in ("color", "presenters_per_session", "trainees_can_edit",
                          "trainees_can_schedule", "articles_enabled"):
                assert made[field] == template[field], (template["key"], field)

    def test_no_template_lets_trainees_schedule(self, chief):
        """Dave: only the chief moves conferences, unless the chief opens it."""
        assert not [t["key"] for t in chief.get("/templates")["templates"]
                    if t["trainees_can_schedule"]]
        assert [t["key"] for t in chief.get("/templates")["templates"]
                if t["articles_enabled"]] == ["journal_club"]

    def test_a_template_with_a_start_date_brings_its_rhythm(self, chief):
        made = chief("POST", "/series", 201, template="journal_club", start_date="2026-09-03")
        assert made["created"][:3] == weeks("2026-09-03", 3, 2)
        assert made["series"]["weekday"] == 3

    @pytest.mark.parametrize("interval", [1, 3, 4, 7, 12])
    def test_every_n_weeks(self, chief, interval):
        series = chief.series(interval_weeks=interval)
        dates = chief.dates(series)
        assert dates == weeks("2026-09-03", len(dates), interval)
        assert dates[-1] > "2027-06-01"

    def test_monthly_on_the_last_friday(self, chief):
        series = chief.series(recurrence="monthly", weekday=4, month_week=-1, end_date="2026-12-31")
        assert chief.dates(series) == ["2026-09-25", "2026-10-30", "2026-11-27", "2026-12-25"]

    def test_hand_picked_dates_without_any_rule(self, chief):
        days = ["2026-10-07", "2026-09-09", "2026-11-30"]
        series = chief.series(recurrence="none", start_date=None, dates=days)
        assert chief.dates(series) == sorted(days)
        more = chief("POST", "/sessions", 201, series_id=series["id"],
                     dates=["2026-12-01", "2026-10-07", "2026-12-22"])
        assert [s["date"] for s in more["sessions"]] == ["2026-12-01", "2026-12-22"]
        assert more["left_out"] == ["2026-10-07"]
        assert {s["start_time"] for s in more["sessions"]} == {"12:00:00"}
        assert {s["rule_date"] for s in more["sessions"]} == {None}

    @pytest.mark.parametrize("body,status", [
        ({"interval_weeks": 13}, 422), ({"interval_weeks": 0}, 422), ({"weekday": 7}, 422),
        ({"recurrence": "monthly", "month_week": 5}, 422), ({"recurrence": "daily"}, 422),
        ({"start_date": None}, 422), ({"end_date": "2026-08-01"}, 422), ({"color": "red"}, 422),
        ({"start_date": "2001-01-04"}, 422), ({"eligible_levels": [11]}, 422),
        ({"presenters_per_session": -1}, 422), ({"template": "surgery"}, 422), ({"name": "  "}, 422),
    ])
    def test_nonsense_is_refused(self, chief, body, status):
        chief.series(status, **body)
        assert chief.get("/series", include_archived=True)["series"] == []

    def test_names_are_unique(self, chief):
        chief.series()
        chief.series(409, name="case  CONFERENCE")
        other = chief.series(name="Other")
        chief("PUT", f"/series/{other['id']}", 409, name="Case conference")
        assert chief("PUT", f"/series/{other['id']}", name="OTHER")["series"]["name"] == "OTHER"

    def test_holidays_are_flagged_not_skipped(self, chief, db_session):
        db_session.add(Holiday(date=date(2026, 11, 26), name="Thanksgiving Day"))
        db_session.commit()
        made = chief("POST", "/series", 201, name="Rounds", recurrence="weekly", start_date="2026-09-03")
        assert "2026-11-26" in made["created"]
        assert [(h["date"], h["name"]) for h in made["holidays"]] == [("2026-11-26", "Thanksgiving Day")]
        assert chief.on(made["series"], "2026-11-26")["holiday"] == "Thanksgiving Day"

    def test_archiving_hides_it_and_stops_new_dates(self, chief, db_session, client):
        series = chief.series()
        chief("PUT", f"/series/{series['id']}", archived=True)
        assert chief.get("/series")["series"] == []
        assert chief.get("/sessions")["sessions"] == []
        assert len(chief.get("/sessions", include_archived=True)["sessions"]) > 50
        assert client.get("/api/dashboard?today=2026-09-01").json()["upcoming"] == []
        assert crud.top_up(db_session, TODAY + timedelta(days=300)) == 0
        assert len(chief.sessions(series)) > 50  # its own page still works

    def test_only_an_empty_series_can_be_deleted(self, chief, people):
        series = chief.series()
        chief.assign(chief.on(series, "2026-09-10"), people["Ada"])
        chief("DELETE", f"/series/{series['id']}", 409)
        chief.assign(chief.on(series, "2026-09-10"))
        chief("DELETE", f"/series/{series['id']}")
        assert chief.get("/sessions", include_archived=True)["sessions"] == []
        chief("DELETE", f"/series/{series['id']}", 404)

    def test_the_list_says_how_many_and_when_next(self, chief):
        series = chief.series(start_date="2026-08-06", end_date="2026-09-30")
        row = chief.get("/series")["series"][0]
        assert (row["id"], row["session_count"], row["next_date"]) == (series["id"], 8, "2026-09-03")

    def test_null_only_clears_what_can_be_empty(self, chief):
        url = f"/series/{chief.series()['id']}"
        assert chief("PUT", url, location=None)["series"]["location"] is None
        for field in ("name", "color", "recurrence", "archived", "eligible_levels"):
            chief("PUT", url, 422, **{field: None})
        chief("PUT", url, 400)


# ── What people did by hand stays ─────────────────────
class TestRegenerating:
    @pytest.fixture
    def touched(self, chief, people):
        """A weekly Thursday conference on which the chief changed all sorts of things."""
        series = chief.series()
        chief.assign(chief.on(series, "2026-09-10"), people["Ada"], title="Topic A")
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-17')['id']}", date="2026-09-18")
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-24')['id']}", status="cancelled")
        chief("DELETE", f"/sessions/{chief.on(series, '2026-10-01')['id']}")
        chief("POST", "/sessions", 201, series_id=series["id"], dates=["2026-10-05"])
        chief.assign(chief.on(series, "2026-10-08"), people["Bo"])
        return series

    def state(self, chief, series, until="2026-10-31"):
        return {s["date"]: (s["status"], names(s)) for s in chief.sessions(series, end=until)}

    EXPECTED = {
        "2026-09-03": ("scheduled", []), "2026-09-10": ("scheduled", ["Ada"]),
        "2026-09-18": ("scheduled", []), "2026-09-24": ("cancelled", []),
        "2026-10-05": ("scheduled", []), "2026-10-08": ("scheduled", ["Bo"]),
        "2026-10-15": ("scheduled", []), "2026-10-22": ("scheduled", []),
        "2026-10-29": ("scheduled", []),
    }

    def test_the_list_is_what_the_chief_made_of_it(self, chief, touched):
        assert self.state(chief, touched) == self.EXPECTED

    def test_topping_up_undoes_nothing(self, chief, touched, db_session):
        before = chief.dates(touched)
        assert crud.top_up(db_session, TODAY) == 0
        assert crud.top_up(db_session, TODAY + timedelta(days=120)) > 0
        after = chief.dates(touched)
        assert after[:len(before)] == before
        assert after == sorted(after) and len(set(after)) == len(after)

    @pytest.mark.parametrize("change", [
        {"end_date": "2027-03-31"}, {"start_date": "2026-08-20"}, {"start_time": "13:00"},
        {"presenters_per_session": 2}, {"recurrence": "weekly"}, {"apply_from": "2026-09-01", "name": "New"},
    ])
    def test_neither_does_saving_the_series(self, chief, touched, change):
        chief("PUT", f"/series/{touched['id']}", **change)
        assert self.state(chief, touched) == self.EXPECTED

    def test_turning_the_rule_off_and_on_again(self, chief, touched):
        before = self.state(chief, touched)
        off = chief("PUT", f"/series/{touched['id']}", recurrence="none")
        assert (off["created"], off["removed"], off["moved"]) == ([], [], [])
        assert self.state(chief, touched) == before
        chief("PUT", f"/series/{touched['id']}", recurrence="weekly", start_date="2026-09-03")
        assert self.state(chief, touched) == before

    def test_another_weekday_takes_everybody_along(self, chief, touched):
        result = chief("PUT", f"/series/{touched['id']}", weekday=2)
        assert result["kept"] == [] and result["removed"] == []
        moved = {(m["from_date"], m["to_date"]) for m in result["moved"]}
        assert ("2026-10-08", "2026-10-07") in moved
        state = self.state(chief, touched)
        assert state["2026-09-09"] == ("scheduled", ["Ada"])
        assert state["2026-10-07"] == ("scheduled", ["Bo"])
        assert state["2026-09-18"] == ("scheduled", [])  # moved by hand: stays there
        assert state["2026-09-23"] == ("cancelled", [])
        assert "2026-09-30" not in state  # deleted stays deleted
        assert "2026-10-05" in state  # and the extra one stays

    def test_a_slower_rhythm_drops_only_empty_sessions(self, chief, touched):
        result = chief("PUT", f"/series/{touched['id']}", interval_weeks=4)
        state = self.state(chief, touched)
        # 3 September and every fourth week: 1 October was deleted, then 29 October.
        assert set(state) == {"2026-09-03", "2026-09-10", "2026-09-18", "2026-09-24",
                              "2026-10-05", "2026-10-08", "2026-10-29"}
        assert [k["date"] for k in result["kept"]] == [
            "2026-09-10", "2026-09-18", "2026-09-24", "2026-10-08"]
        assert "2026-10-15" in result["removed"]

    def test_the_past_is_left_alone(self, chief, people):
        """Monday of this week is past, so this week keeps its Thursday."""
        series = chief.series(start_date="2026-07-02")
        chief("PUT", f"/series/{series['id']}", weekday=0)
        dates = chief.dates(series, end="2026-09-14")
        assert dates == weeks("2026-07-02", 10) + ["2026-09-07", "2026-09-14"]

    def test_no_second_session_in_the_week_of_the_change(self, chief):
        """Monday took place already; Friday must not come on top of it."""
        series = chief.series(weekday=0, start_date="2026-08-03")
        url = f"/series/{series['id']}"
        chief("PUT", url, weekday=4)
        expected = weeks("2026-08-03", 5) + ["2026-09-11", "2026-09-18"]
        assert chief.dates(series, end="2026-09-18") == expected
        chief("PUT", url, end_date="2027-01-31")
        assert chief.dates(series, end="2026-09-18") == expected

    def test_another_weekday_keeps_the_weeks_of_a_slower_rhythm(self, chief, people):
        series = chief.series(interval_weeks=3)
        chief.assign(chief.on(series, "2026-09-24"), people["Ada"])
        chief("PUT", f"/series/{series['id']}", weekday=1, apply_from="2026-09-07")
        assert chief.dates(series, end="2026-11-01") == ["2026-09-03", "2026-09-22", "2026-10-13"]
        assert names(chief.on(series, "2026-09-22")) == ["Ada"]

    def test_monthly_to_another_week_of_the_month(self, chief, people):
        series = chief.series(recurrence="monthly", month_week=2)
        chief.assign(chief.on(series, "2026-10-08"), people["Ada"])
        chief("PUT", f"/series/{series['id']}", month_week=1, weekday=4)
        assert chief.dates(series, end="2026-11-30") == ["2026-09-04", "2026-10-02", "2026-11-06"]
        assert names(chief.on(series, "2026-10-02")) == ["Ada"]

    def test_from_a_later_date_on(self, chief):
        series = chief.series()
        chief("PUT", f"/series/{series['id']}", weekday=0, apply_from="2026-10-01")
        assert chief.dates(series, end="2026-10-12") == [
            "2026-09-03", "2026-09-10", "2026-09-17", "2026-09-24", "2026-10-01",
            "2026-10-05", "2026-10-12"]

    def test_a_preview_changes_nothing(self, chief, touched, client):
        before, log = chief.sessions(touched), client.get("/api/audit").json()["total"]
        shown = chief("PUT", f"/series/{touched['id']}", weekday=2, preview=True)
        assert shown["preview"] is True and shown["series"]["weekday"] == 2 and shown["moved"]
        assert chief.sessions(touched) == before
        assert client.get("/api/audit").json()["total"] == log
        done = chief("PUT", f"/series/{touched['id']}", weekday=2)
        assert {**done, "preview": True} == shown

    def test_a_new_usual_time_reaches_only_those_that_had_the_old_one(self, chief):
        series = chief.series(start_date="2026-08-06")
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-10')['id']}", start_time="08:00")
        chief("PUT", f"/series/{series['id']}", start_time="13:00")
        times = {s["date"]: s["start_time"] for s in chief.sessions(series, end="2026-09-17")}
        assert times["2026-08-27"] == "12:00:00"
        assert (times["2026-09-03"], times["2026-09-10"]) == ("13:00:00", "08:00:00")

    def test_a_date_added_beyond_the_horizon_is_not_doubled(self, chief, db_session, people):
        series = chief.series()
        far = (date.fromisoformat(chief.dates(series)[-1]) + timedelta(weeks=2)).isoformat()
        chief("POST", "/sessions", 201, series_id=series["id"], dates=[far], title="Early bird")
        crud.top_up(db_session, TODAY + timedelta(days=120))
        assert chief.on(series, far)["title"] == "Early bird"

    def test_a_deleted_rule_date_can_be_added_again(self, chief):
        series = chief.series()
        chief("DELETE", f"/sessions/{chief.on(series, '2026-09-10')['id']}")
        chief("POST", "/sessions", 201, series_id=series["id"], dates=["2026-09-10"])
        assert chief.on(series, "2026-09-10")["rule_date"] == "2026-09-10"


class TestFromHere:
    def test_another_day_from_this_one_on(self, chief, people):
        series = chief.series()
        chief.assign(chief.on(series, "2026-09-24"), people["Ada"])
        here = chief.on(series, "2026-09-17")
        result = chief("POST", f"/sessions/{here['id']}/from-here", date="2026-09-15")
        assert result["series"]["weekday"] == 1 and result["removed"] == []
        assert chief.dates(series, end="2026-09-30") == [
            "2026-09-03", "2026-09-10", "2026-09-15", "2026-09-22", "2026-09-29"]
        assert names(chief.on(series, "2026-09-22")) == ["Ada"]

    def test_every_other_week_starting_a_week_later(self, chief, people):
        series = chief.series(interval_weeks=2)
        chief.assign(chief.on(series, "2026-10-01"), people["Ada"])
        here = chief.on(series, "2026-09-17")
        chief("POST", f"/sessions/{here['id']}/from-here", date="2026-09-24")
        assert chief.dates(series, end="2026-10-31") == [
            "2026-09-03", "2026-09-24", "2026-10-08", "2026-10-22"]
        assert names(chief.on(series, "2026-10-08")) == ["Ada"]

    def test_monthly(self, chief):
        series = chief.series(recurrence="monthly", month_week=2)
        here = chief.on(series, "2026-10-08")
        chief("POST", f"/sessions/{here['id']}/from-here", date="2026-10-20")
        assert chief.dates(series, end="2026-12-31") == [
            "2026-09-10", "2026-10-20", "2026-11-17", "2026-12-15"]

    def test_time_and_place(self, chief):
        series = chief.series()
        here = chief.on(series, "2026-09-17")
        result = chief("POST", f"/sessions/{here['id']}/from-here", start_time="07:00", location=None)
        assert result["updated"] > 40 and result["moved"] == []
        found = {s["date"]: (s["start_time"], s["location"]) for s in chief.sessions(series)}
        assert found["2026-09-10"] == ("12:00:00", "Room 4")
        assert found["2026-09-17"] == found["2026-10-01"] == ("07:00:00", None)

    def test_preview_and_refusals(self, chief):
        series = chief.series()
        here, before = chief.on(series, "2026-09-17"), chief.sessions(series)
        url = f"/sessions/{here['id']}/from-here"
        assert chief("POST", url, date="2026-09-15", preview=True)["moved"]
        assert chief.sessions(series) == before
        chief("POST", url, 422, date="2026-09-10")  # not after the one before
        chief("POST", url, 422, date=None)
        chief("POST", url, 400)
        extra = chief("POST", "/sessions", 201, series_id=series["id"], dates=["2026-09-21"])
        chief("POST", f"/sessions/{extra['sessions'][0]['id']}/from-here", 422, date="2026-09-22")


# ── Sessions ──────────────────────────────────────────
class TestSessions:
    def test_move_cancel_restore_and_delete(self, chief):
        series = chief.series()
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        moved = chief("PUT", url, date="2026-09-11")
        assert (moved["date"], moved["rule_date"]) == ("2026-09-11", "2026-09-10")
        assert chief("PUT", url, status="cancelled")["status"] == "cancelled"
        assert chief("PUT", url, status="scheduled")["status"] == "scheduled"
        chief("DELETE", url)
        chief("DELETE", url, 404)

    def test_contents(self, chief, people, db_session):
        db_session.add(Article(id="art", title="A trial", abstract="x", status="in_pool"))
        db_session.commit()
        attending = crud_fellows.create_fellow(db_session, "Prof", role="attending").id
        series = chief.series(articles_enabled=True)
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        assert chief.get(url)["display_title"] == "Case conference"
        assert chief("PUT", url, article_ids=["art"])["display_title"] == "A trial"
        full = chief("PUT", url, title="  A topic ", note="Bring lunch",
                     presenters=[{"fellow_id": attending}, {"fellow_id": people["Ada"]}],
                     links=[{"title": "Slides", "url": "https://share.example.org/a?b=1"}])
        assert (full["title"], full["display_title"]) == ("A topic", "A topic")
        assert [(p["name"], p["role"]) for p in full["presenters"]] == [
            ("Prof", "attending"), ("Ada", "fellow")]
        assert full["links"] == [{"title": "Slides", "url": "https://share.example.org/a?b=1"}]
        assert [a["id"] for a in full["articles"]] == ["art"]
        # Swapping one presenter keeps the other, in the new order.
        both = [{"fellow_id": people["Ada"]}, {"fellow_id": people["Bo"]}]
        assert names(chief("PUT", url, presenters=both)) == ["Ada", "Bo"]
        assert names(chief("PUT", url, presenters=both[::-1])) == ["Bo", "Ada"]
        empty = chief("PUT", url, title="", links=[], article_ids=[], presenters=[])
        assert (empty["title"], empty["links"], empty["articles"], empty["presenters"]) == (None, [], [], [])

    def test_refusals(self, chief, people, db_session):
        away = crud_fellows.create_fellow(db_session, "Gone", active=False).id
        series = chief.series()
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        ada = {"fellow_id": people["Ada"]}
        for body, status in [
            ({"presenters": [ada, ada]}, 422), ({"presenters": [{"fellow_id": away}]}, 422),
            ({"presenters": [{"fellow_id": "nope"}]}, 404), ({"presenters": [{"name": "  "}]}, 422),
            ({"presenters": [{"name": "x" * 101}]}, 422), ({"presenters": [{}]}, 422),
            ({"presenters": [ada, {"name": "ada"}]}, 422),
            ({"presenters": [{"name": "Dr. Guest"}, {"name": "dr.  guest"}]}, 422),
            ({"presenters": [{"name": "Dr. Guest", **ada}]}, 422), ({"article_ids": ["nope"]}, 422), ({"series_id": "nope"}, 404),
            ({"kind": "deadline"}, 422), ({"status": "gone"}, 422), ({"date": None}, 422),
            ({"date": "1961-03-04"}, 422), ({}, 400),
        ]:
            chief("PUT", url, status, **body)
        chief("PUT", "/sessions/nope", 404, title="x")
        assert chief.get(url)["presenters"] == []

    @pytest.mark.parametrize("url", [
        "http://share.example.org/a", "javascript:alert(1)", "https://me:pw@example.org/a",
        "https://x.example/MRN%2000482913", "ftp://x.example/a"])
    def test_links_are_https_and_clean(self, chief, url):
        series = chief.series()
        target = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        chief("PUT", target, 422, links=[{"title": "Slides", "url": url}])

    @pytest.mark.parametrize("body", [
        {"title": "54 yo M with melena"}, {"note": "call 555-123-4567"}, {"location": "Ward bed 12"},
        {"links": [{"title": "MRN 00482913", "url": "https://x.example"}]},
        {"presenters": [{"name": "54 yo M with melena"}]}, {"presenters": [{"name": "MRN 00482913"}]}])
    def test_no_patient_information(self, chief, body):
        series = chief.series()
        target = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        assert "00482913" not in str(chief("PUT", target, 422, **body))
        chief("POST", "/sessions", 422, dates=["2026-09-10"], **body)
        chief.series(422, name="Rounds", description="patient name: Smith")

    def test_a_calendar_entry_without_a_conference(self, chief):
        made = chief("POST", "/sessions", 201, kind="deadline", dates=["2026-10-01"],
                     title="Abstracts due")["sessions"][0]
        assert (made["series_id"], made["kind"], made["open_places"]) == (None, "deadline", 0)
        url = f"/sessions/{made['id']}"
        assert chief("PUT", url, kind="meeting")["kind"] == "meeting"
        series = chief.series()
        joined = chief("PUT", url, series_id=series["id"])
        assert (joined["series_id"], joined["kind"]) == (series["id"], None)
        assert chief("PUT", url, series_id=None)["kind"] == "other"
        chief("POST", f"{url}/push-back/preview", 422)

    def test_a_session_taken_out_of_a_series_is_not_made_again(self, chief):
        series = chief.series()
        row = chief.on(series, "2026-09-10")
        chief("PUT", f"/sessions/{row['id']}", series_id=None, title="On its own")
        chief("PUT", f"/series/{series['id']}", end_date="2027-01-31")
        assert "2026-09-10" not in chief.dates(series)

    def test_a_second_session_on_one_day_only_on_purpose(self, chief):
        series = chief.series()
        body = {"series_id": series["id"], "dates": ["2026-09-10"]}
        chief("POST", "/sessions", 409, **body)
        chief("POST", "/sessions", 201, same_day=True, **body)
        assert chief.dates(series).count("2026-09-10") == 2

    def test_filters(self, chief, people):
        series = chief.series()
        chief.assign(chief.on(series, "2026-09-10"), people["Ada"])
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-17')['id']}", status="cancelled")
        window = {"start": "2026-09-08", "end": "2026-09-20"}
        assert chief.dates(series, **window) == ["2026-09-10", "2026-09-17"]
        assert chief.dates(series, **window, include_cancelled=False) == ["2026-09-10"]
        assert [s["date"] for s in chief.get("/sessions", presenter_id=people["Ada"])["sessions"]] == [
            "2026-09-10"]
        chief.get("/sessions", 422, start="2026-10-01", end="2026-09-01")

    def test_a_presenter_on_time_off_is_flagged(self, chief, people, db_session):
        row = crud_requests.create_time_off(
            db_session, fellow_id=people["Ada"], start_date=date(2026, 9, 9),
            end_date=date(2026, 9, 12), kind="vacation")
        crud_requests.decide_time_off(db_session, row, status="approved", decided_at=datetime(2026, 9, 1))
        series = chief.series()
        shown = chief.assign(chief.on(series, "2026-09-10"), people["Ada"], people["Bo"])
        assert [p["on_time_off"] for p in shown["presenters"]] == [True, False]

    def test_listing_a_year_takes_a_fixed_number_of_queries(self, chief, people, db_session):
        from sqlalchemy import event

        import database

        series = chief.series()
        rows = chief.sessions(series)
        for number, row in enumerate(rows[:40]):
            chief.assign(row, list(people.values())[number % 4])
        count = []

        def seen(*args):
            count.append(1)

        event.listen(database.engine, "before_cursor_execute", seen)
        try:
            chief.sessions(series)
        finally:
            event.remove(database.engine, "before_cursor_execute", seen)
        assert len(count) < 20


# ── What trainees may do ──────────────────────────────
class TestTrainees:
    def test_the_two_switches(self, chief, trainee, people):
        series = chief.series(trainees_can_edit=False, trainees_can_schedule=False)
        row = chief.on(series, "2026-09-10")
        url, switches = f"/sessions/{row['id']}", f"/series/{series['id']}"
        topic = {"title": "Topic", "links": [{"title": "S", "url": "https://x.example"}]}
        who = {"presenters": [{"fellow_id": people["Ada"]}], "date": "2026-09-11"}
        chief_only = [{"note": "x"}, {"status": "cancelled"}, {"location": "x"}, {"start_time": "08:00"},
                      {"series_id": None}]

        def allowed(topic_status, who_status):
            trainee("PUT", url, topic_status, **topic)
            trainee("PUT", url, who_status, **who)
            trainee("PUT", url, max(topic_status, who_status), **topic, **who)
            for body in chief_only:
                trainee("PUT", url, 403, **body)
                trainee("PUT", url, 403, **topic, **body)

        assert trainee.get(url)["can_edit"] == []
        allowed(403, 403)
        chief("PUT", switches, trainees_can_edit=True)
        assert trainee.get(url)["can_edit"] == ["links", "title"]
        chief("PUT", switches, articles_enabled=True)
        assert trainee.get(url)["can_edit"] == ["article_ids", "links", "title"]
        allowed(200, 403)
        chief("PUT", switches, trainees_can_edit=False, trainees_can_schedule=True)
        assert trainee.get(url)["can_edit"] == ["date", "presenters"]
        allowed(403, 200)
        chief("PUT", switches, trainees_can_edit=True)
        allowed(200, 200)
        chief("PUT", switches, archived=True)
        allowed(403, 403)

    def test_adding_dates(self, chief, trainee, people):
        closed = chief.series(name="Closed", trainees_can_edit=True)
        opened = chief.series(name="Open", trainees_can_schedule=True)
        body = {"dates": ["2026-09-08"], "presenters": [{"fellow_id": people["Ada"]}]}
        trainee("POST", "/sessions", 403, series_id=closed["id"], **body)
        trainee("POST", "/sessions", 403, **body)
        trainee("POST", "/sessions", 403, series_id="nope", **body)
        made = trainee("POST", "/sessions", 201, series_id=opened["id"], **body)["sessions"][0]
        assert names(made) == ["Ada"]
        for extra in ({"title": "x"}, {"note": "x"}, {"start_time": "08:00"}, {"location": "x"}):
            trainee("POST", "/sessions", 403, series_id=opened["id"], dates=["2026-09-09"], **extra)

    def test_everything_else_is_for_the_chief(self, chief, trainee):
        series = chief.series(trainees_can_edit=True, trainees_can_schedule=True)
        session = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        for method, path in [
            ("POST", "/series"), ("PUT", f"/series/{series['id']}"), ("DELETE", f"/series/{series['id']}"),
            ("DELETE", session), ("POST", f"{session}/from-here"), ("POST", f"{session}/push-back"),
            ("POST", f"{session}/push-back/preview"), ("POST", "/push-backs/x/undo"),
            ("POST", f"/series/{series['id']}/suggest"), ("POST", f"/series/{series['id']}/suggest/apply"),
            ("GET", f"/series/{series['id']}/push-backs"),
        ]:
            trainee(method, path, 403)
        for path in ("/templates", "/series", f"/series/{series['id']}", "/sessions", session, "/tally"):
            trainee.get(path)

    def test_the_old_way_in_follows_the_same_switches(self, client, fellow_client, chief, people, db_session):
        db_session.add(Article(id="art", title="A trial", abstract="x", status="in_pool"))
        db_session.commit()
        body = {"fellow_name": "Ada", "date": "2026-09-10"}
        assert fellow_client.post("/api/schedule", json=body).status_code == 403
        assert chief.get("/series")["series"] == []  # and leaves nothing behind
        made = client.post("/api/schedule", json=body)
        url = f"/api/schedule/{made.json()['id']}"
        club = chief.get("/series")["series"][0]
        assert (club["trainees_can_edit"], club["trainees_can_schedule"]) == (True, False)
        assert fellow_client.put(url, json={"date": "2026-09-17"}).status_code == 403
        assert fellow_client.put(url, json={"article_id": "art"}).status_code == 200

        chief("PUT", f"/series/{club['id']}", trainees_can_schedule=True)
        assert fellow_client.put(url, json={"fellow_name": "Bo", "date": "2026-09-17"}).status_code == 200
        assert fellow_client.post("/api/schedule", json={**body, "date": "2026-09-24"}).status_code == 201

        chief("PUT", f"/series/{club['id']}", trainees_can_schedule=False)
        assert fellow_client.post("/api/schedule", json={**body, "date": "2026-10-01"}).status_code == 403
        assert fellow_client.put(url, json={"date": "2026-09-18"}).status_code == 403
        # The old form sends every field; only what really changes counts.
        db_session.add(Article(id="other", title="Another", abstract="x", status="in_pool"))
        db_session.commit()
        same = {"fellow_name": "Bo", "date": "2026-09-17", "article_id": "other"}
        assert fellow_client.put(url, json=same).status_code == 200
        chief("PUT", f"/series/{club['id']}", trainees_can_edit=False)
        assert fellow_client.put(url, json={**same, "article_id": None}).status_code == 403
        assert client.put(url, json={**same, "article_id": None}).status_code == 200

    def test_archiving_the_journal_club_closes_the_old_way_in(self, chief, fellow_client):
        club = chief("POST", "/series", 201, template="journal_club")["series"]
        chief("PUT", f"/series/{club['id']}", archived=True)
        body = {"fellow_name": "Ada", "date": "2026-09-10"}
        assert fellow_client.post("/api/schedule", json=body).status_code == 409
        assert len(chief.get("/series", include_archived=True)["series"]) == 1


# ── Typed names ───────────────────────────────────────
class TestTypedPresenters:
    """Guests and faculty: anybody who is not on the people list."""

    GUEST = {"name": "Dr. Guest Speaker"}

    def test_a_guest_is_only_a_name(self, chief, people, client):
        series = chief.series()
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        saved = chief("PUT", url, presenters=[{"name": "  Dr. Guest   Speaker "},
                                              {"fellow_id": people["Bo"]}])
        assert saved["presenters"][0] == {
            "fellow_id": None, "name": "Dr. Guest Speaker", "role": None, "on_time_off": False}
        assert len(client.get("/api/fellows").json()["fellows"]) == 4
        assert client.get("/api/accounts").json()["accounts"] == []
        # Sent back as it came, in another order, it stays the same entry.
        again = chief("PUT", url, presenters=[{"fellow_id": people["Bo"]}, self.GUEST])
        assert names(again) == ["Bo", "Dr. Guest Speaker"]
        made = chief("POST", "/sessions", 201, series_id=series["id"],
                     dates=["2026-09-08", "2026-09-09"], presenters=[self.GUEST])["sessions"]
        assert [names(row) for row in made] == [["Dr. Guest Speaker"]] * 2

    @pytest.mark.parametrize("typed", ["Ada", " ada ", "ADA"])
    def test_a_name_on_the_people_list_is_that_person(self, chief, people, typed):
        series = chief.series()
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        saved = chief("PUT", url, presenters=[{"name": typed}])
        assert saved["presenters"][0]["fellow_id"] == people["Ada"]
        assert {r["name"]: r["total"] for r in chief.get("/tally")["rows"]}["Ada"] == 1

    def test_somebody_who_left_can_come_back_as_a_guest(self, chief, people, client):
        client.put(f"/api/fellows/{people['Dee']}", json={"active": False})
        series = chief.series()
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        saved = chief("PUT", url, presenters=[{"name": "Dee"}])
        assert saved["presenters"][0]["fellow_id"] == people["Dee"]

    def test_two_people_of_one_name_are_not_guessed_at(self, chief, db_session):
        for name in ("Sam Lee", "SAM LEE"):
            crud_fellows.create_fellow(db_session, name)
        series = chief.series()
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        assert chief("PUT", url, presenters=[{"name": "sam lee"}])["presenters"][0]["fellow_id"] is None
        assert chief("PUT", url, presenters=[{"name": "Sam Lee"}])["presenters"][0]["fellow_id"]

    def test_a_name_that_became_somebodys_is_linked_when_saved(self, chief, people, client):
        series = chief.series()
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        chief("PUT", url, presenters=[{"name": "Eve"}, {"fellow_id": people["Bo"]}])
        client.put(f"/api/fellows/{people['Ada']}", json={"name": "Eve"})
        client.put(f"/api/fellows/{people['Bo']}", json={"name": "Bob"})
        again = chief("PUT", url, presenters=[{"name": "Eve"}, {"fellow_id": people["Bo"]}])
        assert [p["fellow_id"] for p in again["presenters"]] == [people["Ada"], people["Bo"]]

    def test_a_guest_beside_a_namesake_can_be_saved_again(self, chief, people, client):
        series = chief.series()
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        both = [{"name": "Eve"}, {"fellow_id": people["Ada"]}]
        chief("PUT", url, presenters=both)
        client.put(f"/api/fellows/{people['Ada']}", json={"name": "Eve"})
        assert [p["fellow_id"] for p in chief("PUT", url, presenters=both)["presenters"]] == [
            None, people["Ada"]]

    def test_who_may_type_one(self, chief, trainee):
        closed = chief.series(name="Closed", trainees_can_edit=True)
        opened = chief.series(name="Open", trainees_can_schedule=True)
        for series, status in ((closed, 403), (opened, 200)):
            url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
            trainee("PUT", url, status, presenters=[self.GUEST])

    def test_push_back_and_undo(self, chief, people):
        series = chief.series()
        first = chief.on(series, "2026-09-03")
        chief("PUT", f"/sessions/{first['id']}", presenters=[self.GUEST, {"fellow_id": people["Ada"]}])
        plan = chief("POST", f"/sessions/{first['id']}/push-back/preview")
        assert plan["moves"][0]["presenters"] == ["Dr. Guest Speaker", "Ada"]
        done = chief("POST", f"/sessions/{first['id']}/push-back", plan_id=plan["plan_id"])
        assert names(chief.on(series, "2026-09-10")) == ["Dr. Guest Speaker", "Ada"]
        chief("POST", f"/push-backs/{done['push']['id']}/undo")
        assert names(chief.on(series, "2026-09-03")) == ["Dr. Guest Speaker", "Ada"]

    def test_suggestions_and_tally(self, chief, people):
        series = chief.series(presenters_per_session=2, end_date="2026-09-10")
        first, second = (chief.on(series, day) for day in ("2026-09-03", "2026-09-10"))
        chief("PUT", f"/sessions/{first['id']}", presenters=[self.GUEST])
        chief("PUT", f"/sessions/{second['id']}",
              presenters=[{"name": "dr. guest speaker"}, {"name": "Prof. Other"}])
        found = chief("POST", f"/series/{series['id']}/suggest")["suggestions"]
        assert [s["date"] for s in found] == ["2026-09-03"]  # the guest takes one of two places
        chief("POST", f"/series/{series['id']}/suggest/apply", assignments=[
            {"session_id": first["id"], "fellow_id": found[0]["fellow_id"]}])
        assert names(chief.on(series, "2026-09-03")) == ["Dr. Guest Speaker", found[0]["name"]]
        others = {row["name"]: (row["fellow_id"], row["total"]) for row in chief.get("/tally")["others"]}
        assert others == {"Dr. Guest Speaker": (None, 2), "Prof. Other": (None, 1)}

    def test_feed_and_old_lists(self, chief, client, anon_client):
        club = chief("POST", "/series", 201, template="journal_club", start_date="2026-09-03")["series"]
        chief("PUT", f"/sessions/{chief.on(club, '2026-09-03')['id']}", presenters=[self.GUEST])
        token = client.post("/api/feed/token").json()["token"]
        assert "Journal Club — Dr. Guest Speaker" in anon_client.get(f"/api/feed/{token}.ics").text
        assert client.get("/api/schedule?year=2026").json()["presentations"][0][
            "fellow_name"] == "Dr. Guest Speaker"
        home = client.get("/api/dashboard?today=2026-09-01").json()["upcoming"][0]
        assert home["presenter_name"] == "Dr. Guest Speaker"


# ── Whose turn ────────────────────────────────────────
class TestSuggestions:
    def suggest(self, chief, series, **body):
        return chief("POST", f"/series/{series['id']}/suggest", **body)

    def test_preview_then_apply(self, chief, people, client):
        series = chief.series(end_date="2026-10-01")
        chief.assign(chief.on(series, "2026-09-03"), people["Ada"])
        log = client.get("/api/audit").json()["total"]
        shown = self.suggest(chief, series)
        assert [(s["date"], s["name"]) for s in shown["suggestions"]] == [
            ("2026-09-10", "Bo"), ("2026-09-17", "Cy"), ("2026-09-24", "Dee"), ("2026-10-01", "Ada")]
        assert (shown["suggestions"][-1]["turns_this_year"], shown["suggestions"][-1]["last_turn"]) == (
            1, "2026-09-03")
        assert client.get("/api/audit").json()["total"] == log
        assert names(chief.on(series, "2026-09-10")) == []

        picks = {"assignments": [{k: s[k] for k in ("session_id", "fellow_id")}
                                 for s in shown["suggestions"]]}
        url = f"/series/{series['id']}/suggest/apply"
        assert len(chief("POST", url, **picks)["sessions"]) == 4
        assert names(chief.on(series, "2026-09-24")) == ["Dee"]
        assert self.suggest(chief, series)["suggestions"] == []
        chief("POST", url, 409, **picks)  # a double click

    def test_level_time_off_role_and_activity(self, chief, people, db_session):
        for name, level in (("Ada", 1), ("Bo", 2), ("Cy", 2)):
            crud_fellows.update_fellow(
                db_session, crud_fellows.get_fellow_by_id(db_session, people[name]), training_year=level)
        crud_fellows.create_fellow(db_session, "Aa attending", role="attending", training_year=2)
        crud_fellows.create_fellow(db_session, "Aa inactive", active=False, training_year=2)
        row = crud_requests.create_time_off(
            db_session, fellow_id=people["Bo"], start_date=date(2026, 9, 1), end_date=date(2026, 9, 12),
            kind="vacation")
        series = chief.series(eligible_levels=[2], end_date="2026-09-10")
        assert {s["name"] for s in self.suggest(chief, series)["suggestions"]} == {"Bo", "Cy"}
        crud_requests.decide_time_off(db_session, row, status="approved", decided_at=datetime(2026, 9, 1))
        assert [s["name"] for s in self.suggest(chief, series)["suggestions"]] == ["Cy", "Cy"]
        third = chief.series(name="Third years", eligible_levels=[3], end_date="2026-09-10")
        found = self.suggest(chief, third)
        assert found["suggestions"] == [] and len(found["still_open"]) == 2
        url = f"/series/{series['id']}/suggest/apply"
        chief("POST", url, 409, assignments=[
            {"session_id": chief.on(series, "2026-09-10")["id"], "fellow_id": people["Bo"]}])

    def test_the_level_is_asked_for_the_day_of_the_session(self, chief, people, db_session, monkeypatch):
        """Levels will advance every July; only services/people.py needs to know."""
        monkeypatch.setattr(people_service, "training_level",
                            lambda person, on: 2 if on >= date(2027, 7, 1) else 1)
        series = chief.series(recurrence="none", start_date=None, eligible_levels=[2],
                              dates=["2027-06-24", "2027-07-08"])
        found = self.suggest(chief, series, start="2027-06-01", end="2027-07-31")
        assert [s["date"] for s in found["suggestions"]] == ["2027-07-08"]
        assert [s["date"] for s in found["still_open"]] == ["2027-06-24"]

    def test_only_one_place_reads_the_training_year(self):
        from pathlib import Path

        api = Path(people_service.__file__).parents[1]
        for path in [*api.glob("services/conference*.py"), *api.glob("crud/conference*.py"),
                     *api.glob("routers/conference*.py")]:
            assert "training_year" not in path.read_text(), path

    def test_several_presenters_and_cancelled_sessions(self, chief, people):
        series = chief.series(presenters_per_session=2, end_date="2026-09-17")
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-10')['id']}", status="cancelled")
        chief.assign(chief.on(series, "2026-09-17"), people["Cy"])
        found = [(s["date"], s["name"]) for s in self.suggest(chief, series)["suggestions"]]
        assert found == [("2026-09-03", "Ada"), ("2026-09-03", "Bo"), ("2026-09-17", "Dee")]

    def test_nobody_is_needed_for_a_conference_without_presenters(self, chief, people):
        series = chief.series(presenters_per_session=0)
        assert self.suggest(chief, series)["suggestions"] == []


class TestTally:
    def test_per_series_and_overall(self, chief, people, db_session):
        prof = crud_fellows.create_fellow(db_session, "Prof", role="attending").id
        one = chief.series(name="One", start_date="2026-08-06")
        two = chief.series(name="Two", start_date="2026-08-07")
        chief.assign(chief.on(one, "2026-08-06"), people["Ada"], prof)
        chief.assign(chief.on(one, "2026-09-10"), people["Ada"])
        chief.assign(chief.on(two, "2026-08-14"), people["Ada"])
        skipped = chief.on(one, "2026-09-17")
        chief.assign(skipped, people["Bo"], status="cancelled")

        both = chief.get("/tally")
        assert (both["start"], both["end"]) == ("2026-07-01", "2027-06-30")
        rows = {row["name"]: row for row in both["rows"]}
        assert list(rows) == ["Ada", "Bo", "Cy", "Dee"]
        ada = rows["Ada"]
        assert (ada["presented"], ada["upcoming"], ada["total"]) == (2, 1, 3)
        assert (ada["last_date"], ada["next_date"]) == ("2026-08-14", "2026-09-10")
        assert ada["by_series"] == {one["id"]: 2, two["id"]: 1}
        assert rows["Bo"]["total"] == 0  # the cancelled one does not count
        assert [row["name"] for row in both["others"]] == ["Prof"]
        alone = {row["name"]: row["total"] for row in chief.get("/tally", series_id=two["id"])["rows"]}
        assert alone == {"Ada": 1, "Bo": 0, "Cy": 0, "Dee": 0}
        assert chief.get("/tally", start="2026-08-10", end="2026-08-20")["rows"][0]["total"] == 1


# ── People, articles, change log, feed ────────────────
class TestAround:
    def test_a_presenter_cannot_be_deleted(self, chief, people, client):
        series = chief.series()
        row = chief.assign(chief.on(series, "2026-09-10"), people["Ada"])
        refused = client.delete(f"/api/fellows/{people['Ada']}")
        assert refused.status_code == 409 and "conferences" in refused.json()["detail"]
        assert names(chief.get(f"/sessions/{row['id']}")) == ["Ada"]

    def test_whoever_is_added_under_a_typed_name_takes_it_over(self, chief, people, client):
        series = chief.series()
        url = f"/sessions/{chief.on(series, '2026-09-10')['id']}"
        chief("PUT", url, presenters=[{"name": "Eve"}, {"fellow_id": people["Bo"]}])
        eve = client.post("/api/fellows", json={"name": "eve"}).json()["id"]
        assert chief.get(url)["presenters"][0]["fellow_id"] == eve

    def test_deleting_an_article_keeps_the_session(self, chief, client, people, db_session):
        db_session.add(Article(id="art", title="A trial", abstract="x", status="in_pool"))
        db_session.commit()
        series = chief.series(articles_enabled=True)
        row = chief.assign(chief.on(series, "2026-09-10"), people["Ada"], article_ids=["art"])
        shown = client.get("/api/articles/art").json()["presentations"][0]
        assert (shown["fellow_name"], shown["date"], shown["series_name"]) == (
            "Ada", "2026-09-10", "Case conference")
        assert client.get("/api/search?q=trial").json()["results"][0]["presentations"] == [
            {"fellow_name": "Ada", "date": "2026-09-10"}]
        assert client.delete("/api/articles/art").json()["deleted_presentation_count"] == 1
        after = chief.get(f"/sessions/{row['id']}")
        assert after["articles"] == [] and names(after) == ["Ada"]

    def test_every_write_is_in_the_change_log(self, chief, trainee, people, client):
        def log():
            return [(e["entity"], e["action"], e["actor_role"])
                    for e in client.get("/api/audit?limit=100").json()["entries"]]

        expected = log()
        series = chief.series(trainees_can_edit=True)
        expected.insert(0, ("conference_series", "create", "chief"))
        assert log() == expected
        row = chief.on(series, "2026-09-10")
        trainee("PUT", f"/sessions/{row['id']}", title="Topic")
        expected.insert(0, ("conference_session", "update", "fellow"))
        chief("PUT", f"/sessions/{row['id']}", title="Topic")  # nothing changed
        assert log() == expected
        entry = client.get("/api/audit").json()["entries"][0]
        assert (entry["before"]["title"], entry["after"]["title"]) == (None, "Topic")
        chief("PUT", f"/series/{series['id']}", weekday=2)
        expected.insert(0, ("conference_series", "update", "chief"))
        chief("POST", "/sessions", 201, series_id=series["id"], dates=["2026-09-01", "2026-09-04"])
        expected.insert(0, ("conference_session", "create", "chief"))
        chief("DELETE", f"/sessions/{chief.on(series, '2026-09-04')['id']}")
        expected.insert(0, ("conference_session", "delete", "chief"))
        assert log() == expected

    def test_topping_up_is_logged_once_not_daily(self, chief, db_session, client):
        chief.series()
        entries = []
        for day in range(0, 200):
            if crud.top_up(db_session, TODAY + timedelta(days=day)):
                entries.append(day)
        assert len(entries) == 2
        entry = client.get("/api/audit?entity=conference_session").json()["entries"][0]
        assert entry["actor_role"] == "system" and entry["after"]["count"] > 5
        last = db_session.query(ConferenceSession).order_by(ConferenceSession.date.desc()).first()
        assert last.date > TODAY + timedelta(days=199 + 270)

    def test_calendar_feed(self, chief, people, client, anon_client):
        series = chief.series(name="Journal Club")
        chief.assign(chief.on(series, "2026-09-10"), people["Ada"], title="Bleeding", note="SECRETNOTE")
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-17')['id']}", status="cancelled")
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-24')['id']}", title="Spring journal club")
        token = client.post("/api/feed/token").json()["token"]
        text = anon_client.get(f"/api/feed/{token}.ics").text
        assert "SUMMARY:Journal Club: Bleeding — Ada" in text
        assert "SUMMARY:Spring journal club\r\n" in text
        assert "20260917" not in text and "SECRETNOTE" not in text

    def test_the_old_lists_show_every_session_exactly_once(self, chief, client, people):
        club = chief("POST", "/series", 201, template="journal_club", start_date="2026-09-03",
                     end_date="2026-10-15")["series"]
        chief.assign(chief.on(club, "2026-09-17"), people["Ada"])
        chief.assign(chief.on(club, "2026-10-01"), people["Bo"], title="Guest talk")
        chief("PUT", f"/sessions/{chief.on(club, '2026-10-15')['id']}", status="cancelled")
        chief("POST", "/sessions", 201, kind="deadline", dates=["2026-09-20"], title="Due")
        talks = client.get("/api/schedule?year=2026").json()
        events = client.get("/api/events").json()["events"]
        assert [(t["date"], t["fellow_name"]) for t in talks["presentations"]] == [("2026-09-17", "Ada")]
        assert [(e["date"], e["title"], e["kind"]) for e in events] == [
            ("2026-09-03", "Journal Club", "journal_club"), ("2026-09-20", "Due", "deadline"),
            ("2026-10-01", "Guest talk", "journal_club")]
        assert talks["unassigned_dates"] == ["2026-09-03"]
        # Assigning on an open date fills that session instead of adding one.
        body = {"fellow_name": "Cy", "date": "2026-09-03"}
        assert client.post("/api/schedule", json=body).status_code == 201
        assert names(chief.on(club, "2026-09-03")) == ["Cy"]
        assert client.post("/api/schedule", json=body).status_code == 409
