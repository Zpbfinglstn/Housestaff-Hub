"""Push back: the talks move one session later, up to the first open one.

A weekly Thursday conference from 3 September 2026. Ada, Bo and Cy present on
3, 10 and 17 September; 24 September is open; Dee presents on 1 October.
"""

from datetime import date

import pytest

from crud import requests as crud_requests
from models import Holiday
from test_conferences import _today, chief, names, people  # noqa: F401 - fixtures

DAYS = ["2026-09-03", "2026-09-10", "2026-09-17", "2026-09-24", "2026-10-01", "2026-10-08"]


@pytest.fixture
def series(chief, people):  # noqa: F811
    made = chief.series()
    for day, name in zip(DAYS, ["Ada", "Bo", "Cy", None, "Dee"]):
        if name:
            chief.assign(chief.on(made, day), people[name], title=f"Topic {name}")
    return made


def table(chief, series, until="2026-10-08"):  # noqa: F811
    """``{date: presenter, "" when open, "cancelled"}``."""
    return {s["date"]: "cancelled" if s["status"] == "cancelled" else ", ".join(names(s))
            for s in chief.sessions(series, end=until)}


BEFORE = dict(zip(DAYS, ["Ada", "Bo", "Cy", "", "Dee", ""]))


def moves(plan):
    return [(m["presenters"][0], m["from_date"], m["to_date"]) for m in plan["moves"]]


def push(chief, series, day, status=200, preview=False, **body):  # noqa: F811
    row = chief.on(series, day)
    return chief("POST", f"/sessions/{row['id']}/push-back{'/preview' if preview else ''}",
                 status, **body)


class TestCancel:
    def test_the_preview_shows_exactly_what_happens(self, chief, series):  # noqa: F811
        everything = chief.sessions(series)
        plan = push(chief, series, "2026-09-10", preview=True)
        assert moves(plan) == [("Bo", "2026-09-10", "2026-09-17"), ("Cy", "2026-09-17", "2026-09-24")]
        assert plan["cancelled_date"] == "2026-09-10" and plan["freed_date"] is None
        assert plan["absorbed"]["date"] == "2026-09-24"
        assert (plan["pushes_others"], plan["needs_date"], plan["added_date"]) == (True, False, None)
        assert chief.sessions(series) == everything

        done = push(chief, series, "2026-09-10", plan_id=plan["plan_id"])
        assert [(names(s)[0], s["date"]) for s in done["sessions"]] == [
            (m[0], m[2]) for m in moves(plan)]
        # Nobody else is affected: nothing outside the plan changed.
        touched = {m["session_id"] for m in plan["moves"]} | {
            plan["absorbed"]["session_id"], done["cancelled_session_id"]}
        assert [s for s in chief.sessions(series) if s["id"] not in touched] == [
            s for s in everything if s["id"] not in touched]

    def test_the_first_open_session_absorbs_the_shift(self, chief, series):  # noqa: F811
        push(chief, series, "2026-09-03")
        assert table(chief, series) == {
            "2026-09-03": "cancelled", "2026-09-10": "Ada", "2026-09-17": "Bo", "2026-09-24": "Cy",
            "2026-10-01": "Dee", "2026-10-08": ""}

    def test_talks_take_everything_along_but_time_and_place(self, chief, series, people):  # noqa: F811
        bo = chief.on(series, "2026-09-10")
        chief("PUT", f"/sessions/{bo['id']}", note="Bring slides", start_time="08:00",
              links=[{"title": "Slides", "url": "https://x.example/1"}])
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-17')['id']}", location="Annex")
        push(chief, series, "2026-09-10")
        moved = chief.on(series, "2026-09-17")
        assert moved["id"] == bo["id"]
        assert (moved["title"], moved["note"], moved["links"][0]["title"]) == (
            "Topic Bo", "Bring slides", "Slides")
        assert (moved["start_time"], moved["location"]) == ("12:00:00", "Annex")
        assert chief.on(series, "2026-09-10")["start_time"] == "08:00:00"

    def test_a_topic_alone_is_enough_to_be_pushed_along(self, chief, series):  # noqa: F811
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-24')['id']}", title="Board questions")
        plan = push(chief, series, "2026-09-17", preview=True)
        assert [(m["title"], m["to_date"]) for m in plan["moves"]] == [
            ("Topic Cy", "2026-09-24"), ("Board questions", "2026-10-01"), ("Topic Dee", "2026-10-08")]

    def test_a_note_on_the_open_session_stays_with_its_date(self, chief, series):  # noqa: F811
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-24')['id']}", note="Room is locked",
              links=[{"title": "Map", "url": "https://x.example/map"}])
        plan = push(chief, series, "2026-09-17", preview=True)
        assert (plan["absorbed"]["note"], plan["absorbed"]["links"]) == ("Room is locked", 1)
        done = push(chief, series, "2026-09-17")
        cy = chief.on(series, "2026-09-24")
        assert (names(cy), cy["note"], len(cy["links"])) == (["Cy"], "Room is locked", 1)
        chief("POST", f"/push-backs/{done['push']['id']}/undo")
        assert table(chief, series) == BEFORE
        assert chief.on(series, "2026-09-17")["note"] is None
        assert chief.on(series, "2026-09-17")["links"] == []
        assert chief.on(series, "2026-09-24")["note"] == "Room is locked"

    def test_cancelled_sessions_are_passed_over(self, chief, series):  # noqa: F811
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-24')['id']}", status="cancelled")
        assert moves(push(chief, series, "2026-09-17", preview=True)) == [
            ("Cy", "2026-09-17", "2026-10-01"), ("Dee", "2026-10-01", "2026-10-08")]

    def test_an_open_session_pushes_nobody(self, chief, series):  # noqa: F811
        plan = push(chief, series, "2026-09-24", preview=True)
        assert (plan["moves"], plan["pushes_others"]) == ([], False)
        done = push(chief, series, "2026-09-24")
        assert done["push"] is None and done["sessions"] == []
        assert table(chief, series) == {**BEFORE, "2026-09-24": "cancelled"}

    def test_problems_on_the_new_dates_are_shown(self, chief, series, people, db_session):  # noqa: F811
        from datetime import datetime

        db_session.add(Holiday(date=date(2026, 9, 24), name="Founders Day"))
        row = crud_requests.create_time_off(
            db_session, fellow_id=people["Bo"], start_date=date(2026, 9, 14),
            end_date=date(2026, 9, 18), kind="vacation")
        crud_requests.decide_time_off(db_session, row, status="approved", decided_at=datetime(2026, 9, 1))
        first, second = push(chief, series, "2026-09-10", preview=True)["moves"]
        assert (first["on_time_off"], first["holiday"]) == (["Bo"], None)
        assert (second["on_time_off"], second["holiday"]) == ([], "Founders Day")

    def test_restoring_the_cancelled_date_gives_an_open_session(self, chief, series):  # noqa: F811
        done = push(chief, series, "2026-09-10")
        chief("PUT", f"/sessions/{done['cancelled_session_id']}", status="scheduled")
        assert table(chief, series)["2026-09-10"] == ""


class TestMove:
    def test_onto_the_next_session(self, chief, series):  # noqa: F811
        plan = push(chief, series, "2026-09-10", preview=True, new_date="2026-09-17")
        assert moves(plan) == [("Bo", "2026-09-10", "2026-09-17"), ("Cy", "2026-09-17", "2026-09-24")]
        assert (plan["cancelled_date"], plan["freed_date"]) == (None, "2026-09-10")
        push(chief, series, "2026-09-10", new_date="2026-09-17")
        after = {**BEFORE, "2026-09-17": "Bo", "2026-09-24": "Cy"}
        del after["2026-09-10"]
        assert table(chief, series) == after
        # The rule does not bring the free date back.
        chief("PUT", f"/series/{series['id']}", end_date="2027-03-31")
        assert table(chief, series) == after

    def test_further_on_leaves_those_in_between(self, chief, series):  # noqa: F811
        plan = push(chief, series, "2026-09-03", preview=True, new_date="2026-09-17")
        assert moves(plan) == [("Ada", "2026-09-03", "2026-09-17"), ("Cy", "2026-09-17", "2026-09-24")]

    def test_to_a_free_day_moves_only_this_one(self, chief, series):  # noqa: F811
        plan = push(chief, series, "2026-09-10", preview=True, new_date="2026-09-11")
        assert moves(plan) == [("Bo", "2026-09-10", "2026-09-11")] and not plan["pushes_others"]
        done = push(chief, series, "2026-09-10", new_date="2026-09-11")
        assert done["push"] is None and done["sessions"][0]["date"] == "2026-09-11"
        assert done["sessions"][0]["rule_date"] == "2026-09-10"

    def test_only_later(self, chief, series):  # noqa: F811
        for day in ("2026-09-10", "2026-09-03"):
            push(chief, series, "2026-09-10", 422, new_date=day)


class TestAtTheEnd:
    @pytest.fixture
    def full(self, chief, people):  # noqa: F811
        """Three sessions, all taken, and a rule that ends with them."""
        made = chief.series(end_date="2026-09-17")
        for day, name in zip(DAYS, ["Ada", "Bo", "Cy"]):
            chief.assign(chief.on(made, day), people[name])
        return made

    def test_the_last_talk_needs_a_date(self, chief, full):  # noqa: F811
        plan = push(chief, full, "2026-09-10", preview=True)
        assert plan["needs_date"] is True and moves(plan)[-1] == ("Cy", "2026-09-17", None)
        push(chief, full, "2026-09-10", 422)
        assert table(chief, full) == dict(zip(DAYS, ["Ada", "Bo", "Cy"]))
        push(chief, full, "2026-09-10", 422, extra_date="2026-09-17")
        plan = push(chief, full, "2026-09-10", preview=True, extra_date="2026-09-22")
        assert (plan["needs_date"], plan["added_date"]) == (False, "2026-09-22")
        push(chief, full, "2026-09-10", extra_date="2026-09-22")
        assert table(chief, full) == {"2026-09-03": "Ada", "2026-09-10": "cancelled",
                                      "2026-09-17": "Bo", "2026-09-22": "Cy"}

    def test_the_preview_that_asked_for_the_date_can_be_applied_with_it(self, chief, full):  # noqa: F811
        """The screen shows one preview, asks for the date and applies: it used to
        be a 409 every time, so such a conference could not be pushed back at all."""
        plan = push(chief, full, "2026-09-10", preview=True)
        assert plan["needs_date"]
        push(chief, full, "2026-09-10", plan_id=plan["plan_id"], extra_date="2026-09-22")
        assert table(chief, full) == {"2026-09-03": "Ada", "2026-09-10": "cancelled",
                                      "2026-09-17": "Bo", "2026-09-22": "Cy"}

    def test_the_date_does_not_hide_a_change_since_the_preview(self, chief, full, people):  # noqa: F811
        plan = push(chief, full, "2026-09-10", preview=True)
        chief.assign(chief.on(full, "2026-09-17"), people["Dee"])
        push(chief, full, "2026-09-10", 409, plan_id=plan["plan_id"], extra_date="2026-09-22")

    def test_a_date_nobody_asked_for_needs_its_own_preview(self, chief, full):  # noqa: F811
        chief("PUT", f"/series/{full['id']}", end_date=None)
        for row in chief.sessions(full, start="2026-09-24"):
            chief("DELETE", f"/sessions/{row['id']}")
        plan = push(chief, full, "2026-09-10", preview=True)
        assert not plan["needs_date"]
        push(chief, full, "2026-09-10", 409, plan_id=plan["plan_id"], extra_date="2026-09-22")

    def test_the_rule_gives_the_next_date(self, chief, full):  # noqa: F811
        chief("PUT", f"/series/{full['id']}", end_date="2026-09-24")
        chief("DELETE", f"/sessions/{chief.on(full, '2026-09-24')['id']}")
        assert push(chief, full, "2026-09-17", preview=True)["needs_date"]  # deleted stays deleted
        chief("PUT", f"/series/{full['id']}", end_date=None)
        plan = push(chief, full, "2026-09-17", preview=True)
        assert (moves(plan), plan["added_date"]) == ([("Cy", "2026-09-17", "2026-10-01")], None)

    def test_hand_picked_dates(self, chief, people):  # noqa: F811
        made = chief.series(recurrence="none", start_date=None, dates=["2026-09-08", "2026-10-20"])
        chief.assign(chief.on(made, "2026-09-08"), people["Ada"])
        chief.assign(chief.on(made, "2026-10-20"), people["Bo"])
        assert push(chief, made, "2026-09-08", preview=True)["needs_date"]
        push(chief, made, "2026-09-08", extra_date="2026-11-05")
        assert table(chief, made, "2026-12-31") == {
            "2026-09-08": "cancelled", "2026-10-20": "Ada", "2026-11-05": "Bo"}


class TestUndo:
    @pytest.mark.parametrize("body", [{}, {"new_date": "2026-09-17"}])
    def test_everything_is_as_before(self, chief, series, body):  # noqa: F811
        def state():
            return [{k: v for k, v in s.items() if k not in ("updated_at", "created_at")}
                    for s in chief.sessions(series)]

        before = state()
        done = push(chief, series, "2026-09-10", **body)
        assert state() != before
        url = f"/push-backs/{done['push']['id']}/undo"
        assert chief("POST", url)["undone_at"]
        assert state() == before
        chief("POST", url, 409)
        listed = chief.get(f"/series/{series['id']}/push-backs")["pushes"]
        assert [(p["from_date"], p["moved_count"], bool(p["undone_at"])) for p in listed] == [
            ("2026-09-10", 2, True)]

    def test_not_after_somebody_changed_a_date(self, chief, series):  # noqa: F811
        done = push(chief, series, "2026-09-10")
        chief("PUT", f"/sessions/{chief.on(series, '2026-09-24')['id']}", date="2026-09-25")
        chief("POST", f"/push-backs/{done['push']['id']}/undo", 409)
        assert table(chief, series)["2026-09-17"] == "Bo"  # not half undone

    def test_a_filled_in_topic_does_not_block_it_and_is_kept(self, chief, series):  # noqa: F811
        done = push(chief, series, "2026-09-10")
        bo = chief.on(series, "2026-09-17")
        chief("PUT", f"/sessions/{bo['id']}", title="Better topic")
        chief("POST", f"/push-backs/{done['push']['id']}/undo")
        assert chief.on(series, "2026-09-10")["title"] == "Better topic"

    def test_two_pushes_are_undone_last_first(self, chief, series):  # noqa: F811
        one = push(chief, series, "2026-09-03")["push"]["id"]
        two = push(chief, series, "2026-09-10")["push"]["id"]
        chief("POST", f"/push-backs/{one}/undo", 409)
        chief("POST", f"/push-backs/{two}/undo")
        chief("POST", f"/push-backs/{one}/undo")
        assert table(chief, series) == BEFORE


class TestSafety:
    def test_a_stale_preview_is_refused(self, chief, series, people):  # noqa: F811
        plan = push(chief, series, "2026-09-10", preview=True)
        chief.assign(chief.on(series, "2026-09-24"), people["Dee"])
        push(chief, series, "2026-09-10", 409, plan_id=plan["plan_id"])
        push(chief, series, "2026-09-10", 422, plan_id="nonsense")

    def test_a_cancelled_session_cannot_be_pushed(self, chief, series):  # noqa: F811
        done = push(chief, series, "2026-09-10")
        chief("POST", f"/sessions/{done['cancelled_session_id']}/push-back", 409)

    def test_a_later_rule_change_keeps_the_new_order(self, chief, series):  # noqa: F811
        push(chief, series, "2026-09-10")
        chief("PUT", f"/series/{series['id']}", weekday=2)
        assert table(chief, series, "2026-10-01") == {
            "2026-09-02": "Ada", "2026-09-09": "cancelled", "2026-09-16": "Bo", "2026-09-23": "Cy",
            "2026-09-30": "Dee"}

    def test_it_is_in_the_change_log(self, chief, series, people, client):  # noqa: F811
        done = push(chief, series, "2026-09-10")
        chief("POST", f"/push-backs/{done['push']['id']}/undo")
        undone, pushed = client.get("/api/audit?entity=conference_push").json()["entries"]
        assert pushed["after"]["moved"][0] == {
            "from": "2026-09-10", "to": "2026-09-17", "title": "Topic Bo",
            "presenters": [{"fellow_id": people["Bo"]}]}
        assert undone["after"]["undone"] is True
        assert undone["after"]["moved"][0]["to"] == "2026-09-10"
