"""Call rules, rather-not dates, holiday history and reasons over HTTP.

2026-09-14 is a Monday. The rotation CSV omits the year, so the upload tests
store the parsed structure directly where the date matters.
"""

from datetime import date, timedelta

import pytest

from crud import call as crud_call
from crud import fellows as crud_fellows
from crud import rotations as crud_rotations
from models import CallShift
from services.rotation_parser import parse_rotation_csv

TODAY = date(2026, 9, 7)


@pytest.fixture
def people(db_session):
    crud_call.seed_shift_types(db_session)
    return {name: str(crud_fellows.create_fellow(db_session, name).id)
            for name in ("Ada", "Bo", "Cy")}


@pytest.fixture
def type_ids(people, db_session):
    return {row.key: str(row.id) for row in crud_call.list_shift_types(db_session)}


def _load(db, *blocks):
    """Upload weekly blocks ``(header, rows)`` written like the real file."""
    text = "\n,,\n".join("\n".join((header, *rows)) for header, rows in blocks)
    crud_rotations.replace_schedule(db, parse_rotation_csv(text, today=TODAY))


SEP14 = "\u0100,Mon Sept 14,Tues Sept 15,Wed Sept 16,Thurs Sept 17,Fri Sept 18"
SEP21 = "\u0100,Mon Sept 21,Tues Sept 22,Wed Sept 23,Thurs Sept 24,Fri Sept 25"
SEP28 = "\u0100,Mon Sept 28,Tues Sept 29,Wed Sept 30,Thurs Oct 1,Fri Oct 2"
TWO_WEEKS = (
    (SEP14, ["Ada (Away),x,x,x,x,x", "Bo (Wards),Read,Read / Clinic,Read,Read,Read",
             "Dr C (Wards),Read,Read,Read,Read,Read"]),
    (SEP21, ["Ada (Wards),x,x,x,x,x", "Bo (Wards),Read,Read,Read,Read,Read"]),
)


def _shift(client, people, type_ids, day, key, name):
    return client.post("/api/call/shifts", json={
        "date": day, "shift_type_id": type_ids[key], "fellow_id": people[name]})


def _fill(client, start, end, **more):
    response = client.post("/api/call/autofill", json={"start": start, "end": end, **more})
    assert response.status_code == 200, response.text
    return response.json()


# ── Rules ─────────────────────────────────────────────
class TestRules:
    def test_defaults_are_off(self, fellow_client, people):
        assert fellow_client.get("/api/call/rules").json() == {
            "exempt_rotations": [], "no_call_sessions": [], "make_up_exempt_call": False,
            "preference_day_cap": 20, "rotation_aliases": []}

    def test_partial_update_and_audit(self, client, people):
        first = client.put("/api/call/rules", json={
            "exempt_rotations": [{"name": "  Away  "}], "no_call_sessions": ["Clinic", " clinic "],
            "rotation_aliases": [{"name": "Dr C", "fellow_id": people["Cy"]}]})
        assert first.status_code == 200, first.text
        second = client.put("/api/call/rules", json={"make_up_exempt_call": True}).json()
        assert second == {
            "exempt_rotations": [
                {"name": "Away", "exempt_weekdays": True, "exempt_weekends": False}],
            "no_call_sessions": ["Clinic"], "make_up_exempt_call": True, "preference_day_cap": 20,
            "rotation_aliases": [
                {"name": "Dr C", "fellow_id": people["Cy"], "fellow_name": "Cy"}]}
        # The same alias again, for somebody else: the list is replaced.
        third = client.put("/api/call/rules", json={
            "rotation_aliases": [{"name": "dr c", "fellow_id": people["Bo"]}]}).json()
        assert [a["fellow_name"] for a in third["rotation_aliases"]] == ["Bo"]
        log = client.get("/api/audit", params={"entity": "call_rules"}).json()["entries"]
        assert len(log) == 3 and log[1]["before"]["make_up_exempt_call"] is False
        assert log[1]["after"]["make_up_exempt_call"] is True

    @pytest.mark.parametrize("body,status", [
        ({"exempt_rotations": None}, 422),
        ({"exempt_rotations": [{"name": " "}]}, 422),
        ({"exempt_rotations": [{"name": "A"}, {"name": "a "}]}, 422),
        ({"exempt_rotations": [{"name": "A", "exempt_weekdays": False}]}, 422),
        ({"exempt_rotations": [{"name": "MRN 12345"}]}, 422),
        ({"no_call_sessions": ["pt Smith Jones"]}, 422),
        ({"rotation_aliases": [{"name": "MRN 12345", "fellow_id": "x"}]}, 422),
        ({"rotation_aliases": [{"name": "A", "fellow_id": "x"}]}, 404),
        ({"preference_day_cap": -1}, 422),
        ({"preference_day_cap": 367}, 422),
    ])
    def test_refused_and_nothing_stored(self, client, people, body, status):
        before = client.get("/api/call/rules").json()
        assert client.put("/api/call/rules", json=body).status_code == status
        assert client.get("/api/call/rules").json() == before

    def test_chief_only(self, fellow_client, people):
        assert fellow_client.put("/api/call/rules", json={}).status_code == 403

    def test_a_person_with_an_alias_cannot_be_deleted(self, client, people):
        client.put("/api/call/rules", json={
            "rotation_aliases": [{"name": "Dr C", "fellow_id": people["Cy"]}]})
        refused = client.delete(f"/api/fellows/{people['Cy']}")
        assert refused.status_code == 409 and "the call rules" in refused.json()["detail"]
        client.put("/api/call/rules", json={"rotation_aliases": []})
        assert client.delete(f"/api/fellows/{people['Cy']}").status_code == 200

    def test_names_found_in_the_schedule(self, client, fellow_client, people, db_session):
        assert client.get("/api/call/rules/schedule-names").json()["has_schedule"] is False
        _load(db_session, *TWO_WEEKS)
        client.put("/api/call/rules", json={
            "exempt_rotations": [{"name": "away"}, {"name": "Electives"}]})
        body = fellow_client.get("/api/call/rules/schedule-names").json()
        assert body == {
            "has_schedule": True, "start_date": "2026-09-14", "end_date": "2026-09-25",
            "rotations": ["Away", "Wards"], "sessions": ["Clinic", "Read", "x"],
            "unmatched_names": ["Dr C"],
            "fellows_not_in_schedule": [{"fellow_id": people["Cy"], "name": "Cy"}],
            "rules_not_in_schedule": ["Electives"]}


# ── What the rules do ─────────────────────────────────
class TestExemption:
    @pytest.fixture
    def rules(self, client, people, db_session):
        _load(db_session, *TWO_WEEKS)
        body = {"exempt_rotations": [{"name": "Away"}], "no_call_sessions": ["Clinic"]}
        assert client.put("/api/call/rules", json=body).status_code == 200

    def test_warnings_on_save_and_in_the_tally(self, client, people, type_ids, rules):
        saved = _shift(client, people, type_ids, "2026-09-16", "weeknight", "Ada")
        assert saved.status_code == 201  # a warning, never a block
        assert saved.json()["warnings"] == [{
            "code": "exempt_rotation", "dates": ["2026-09-16"],
            "message": "Shift during a rotation that is exempt from call"}]
        # Weekend call does not depend on the rotation, unless ticked.
        weekend = _shift(client, people, type_ids, "2026-09-19", "weekend_call", "Ada").json()
        assert weekend["warnings"] == []
        clinic = _shift(client, people, type_ids, "2026-09-15", "weeknight", "Bo").json()
        assert [w["code"] for w in clinic["warnings"]] == ["no_call_session"]
        moved = client.put(f"/api/call/shifts/{clinic['id']}", json={"date": "2026-09-22"})
        assert moved.json()["warnings"] == []

        rows = {r["name"]: r for r in client.get("/api/call/tally", params={
            "start": "2026-09-14", "end": "2026-09-27"}).json()["fellows"]}
        assert [w["code"] for w in rows["Ada"]["warnings"]] == ["exempt_rotation"]
        assert (rows["Ada"]["exempt_days"], rows["Bo"]["exempt_days"]) == (5, 0)

    def test_ticking_weekends_covers_the_weekend_after(self, client, people, type_ids, rules):
        client.put("/api/call/rules", json={
            "exempt_rotations": [{"name": "Away", "exempt_weekends": True}]})
        for day, warned in (("2026-09-19", True), ("2026-09-20", True), ("2026-09-26", False)):
            saved = _shift(client, people, type_ids, day, "weekend_call", "Ada").json()
            assert bool(saved["warnings"]) is warned, day

    def test_swap_preview_warns(self, client, people, type_ids, rules):
        shift = _shift(client, people, type_ids, "2026-09-16", "weeknight", "Bo").json()
        swap = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Ada"]}).json()
        preview = client.get(f"/api/swaps/{swap['id']}/preview").json()
        assert [w["code"] for w in preview["warnings"]] == ["exempt_rotation"]
        assert client.post(f"/api/swaps/{swap['id']}/decide",
                           json={"decision": "approved"}).status_code == 200

    def test_giveaway_preview_warns_for_the_named_receiver(self, client, people,
                                                            type_ids, rules):
        """Spec B.7: the preview takes to_fellow_id and gives the same
        warnings a normal swap gets, exempt rotation included."""
        shift = _shift(client, people, type_ids, "2026-09-16", "weeknight", "Bo").json()
        swap = client.post("/api/swaps", json={"shift_id": shift["id"]}).json()
        assert swap["to_fellow_id"] is None
        preview = client.get(f"/api/swaps/{swap['id']}/preview",
                             params={"to_fellow_id": people["Ada"]}).json()
        assert preview["fellow_name"] == "Ada"
        assert [w["code"] for w in preview["warnings"]] == ["exempt_rotation"]

    def test_autofill_skips_and_reports(self, client, people, rules):
        """Sep 14-18: Ada is exempt, Bo has clinic on the 15th, Cy is unknown."""
        body = _fill(client, "2026-09-14", "2026-10-04", shift_type_keys=["weeknight"])
        booked = {(a["date"], a["fellow_id"]) for a in body["assignments"]}
        assert not any((f"2026-09-{d}", people["Ada"]) in booked for d in range(14, 19))
        assert ("2026-09-15", people["Cy"]) in booked
        assert body["rotation_coverage"] == {
            "rules_active": True,
            "uncovered_dates": [{"start": "2026-09-28", "end": "2026-10-04"}],
            "unmatched_names": ["Dr C"],
            "fellows_without_schedule": [{"fellow_id": people["Cy"], "name": "Cy", "days": 14}]}
        ada = next(b for b in body["balance"] if b["name"] == "Ada")
        assert (ada["exempt_days"], ada["time_off_days"], ada["no_call_days"]) == (5, 0, 0)
        assert ada["available_days"] == 16
        text = next(a["reason"] for a in body["assignments"] if a["date"] == "2026-09-15")
        assert "Unavailable: 2 of 2 others" in text
        assert "1 exempt rotation" in text and "1 no-call session" in text
        assert not any(name in a["reason"] for a in body["assignments"] for name in people)

    def test_apply_refuses_an_exempt_fellow(self, client, people, rules):
        rows = [{"date": "2026-09-16", "shift_type_key": "weeknight", "fellow_id": people["Ada"]},
                {"date": "2026-09-15", "shift_type_key": "weeknight", "fellow_id": people["Bo"]}]
        response = client.post("/api/call/autofill/apply", json={"assignments": rows})
        assert response.status_code == 422
        assert response.json()["detail"] == (
            "row 1: that fellow is on a rotation exempt from this call; "
            "row 2: that fellow has a no-call session that day")

    def test_an_alias_makes_the_rule_apply(self, client, people, rules, db_session):
        _load(db_session, (SEP14, ["Dr C (Away),x,x,x,x,x"]))
        client.put("/api/call/rules", json={
            "rotation_aliases": [{"name": "DR C", "fellow_id": people["Cy"]}]})
        body = _fill(client, "2026-09-14", "2026-09-18", shift_type_keys=["weeknight"])
        assert people["Cy"] not in {a["fellow_id"] for a in body["assignments"]}
        assert body["rotation_coverage"]["unmatched_names"] == []

    def test_without_rules_the_schedule_is_not_consulted(self, client, people, db_session):
        _load(db_session, *TWO_WEEKS)
        body = _fill(client, "2026-09-14", "2026-09-18")
        assert body["rotation_coverage"] == {
            "rules_active": False, "uncovered_dates": [], "unmatched_names": [],
            "fellows_without_schedule": []}
        assert all(b["exempt_days"] == 0 for b in body["balance"])

    def test_no_make_up_across_two_fills_and_a_new_upload(self, client, people, type_ids,
                                                          db_session):
        """Ada is Away Sep 14-25: the ten nights are Bo's and Cy's, 5 each.

        Then a new CSV replaces the schedule. Its file says nothing about
        September, but Ada must not be given those nights back in the next ten:
        they are shared 10/3 each. Expected for the year: 3.33, 8.33, 8.33.
        """
        away = ["Ada (Away),x,x,x,x,x", "Bo (Wards),x,x,x,x,x", "Cy (Wards),x,x,x,x,x"]
        _load(db_session, (SEP14, away), (SEP21, away))
        client.put("/api/call/rules", json={"exempt_rotations": [{"name": "Away"}]})
        nights = {"shift_type_keys": ["weeknight"]}
        first = _fill(client, "2026-09-14", "2026-09-25", **nights)
        assert [b["range_points"] for b in first["balance"]] == [0.0, 5.0, 5.0]
        client.post("/api/call/autofill/apply", json={"assignments": first["assignments"]})

        _load(db_session, (SEP28, [row.replace("Away", "Wards") for row in away]))
        assert client.get("/api/rotations").json()["start_date"] == "2026-09-28"
        second = _fill(client, "2026-09-28", "2026-10-09", **nights)
        assert [b["target_points"] for b in second["balance"]] == [3.33, 8.33, 8.33]
        assert sorted(b["range_points"] for b in second["balance"]) == [3.0, 3.0, 4.0]
        client.post("/api/call/autofill/apply", json={"assignments": second["assignments"]})

        rows = {r["name"]: r for r in client.get("/api/call/tally", params={
            "start": "2026-07-01", "end": "2027-06-30"}).json()["fellows"]}
        assert [rows[n]["expected_points"] for n in ("Ada", "Bo", "Cy")] == [3.33, 8.33, 8.33]
        assert rows["Ada"]["exempt_days"] == 10
        assert all(abs(r["delta_from_expected"]) < 1 for r in rows.values())
        # The switch decides: made up, Ada would have been aimed at half of the ten.
        client.put("/api/call/rules", json={"make_up_exempt_call": True})
        for shift in client.get("/api/call/shifts", params={"start": "2026-09-28"}).json()["shifts"]:
            client.delete(f"/api/call/shifts/{shift['id']}")
        caught_up = _fill(client, "2026-09-28", "2026-10-09", **nights)
        assert caught_up["balance"][0]["range_points"] == 5.0


class TestEarlierSchedules:
    def test_a_new_file_wins_from_its_first_week_on(self, client, people, db_session):
        """Sep 14 stays Away. Sep 21 is in the new file, which says Wards."""
        away = ["Ada (Away),x,x,x,x,x"]
        _load(db_session, (SEP14, away), (SEP21, away), (SEP28, away))
        _load(db_session, (SEP21, ["Ada (Wards),x,x,x,x,x"]))
        client.put("/api/call/rules", json={"exempt_rotations": [{"name": "Away"}]})
        tally = client.get("/api/call/tally", params={
            "start": "2026-09-01", "end": "2026-10-31"}).json()
        assert next(r for r in tally["fellows"] if r["name"] == "Ada")["exempt_days"] == 5
        entries = crud_rotations.all_entries(db_session)
        assert len(entries) == 10 and entries[0]["date"] == "2026-09-14"


# ── Rather-not dates ──────────────────────────────────
class TestPreferences:
    def _add(self, client, people, start, end, name="Ada", **more):
        return client.post("/api/call/preferences", json={
            "fellow_id": people[name], "start_date": start, "end_date": end, **more})

    def test_fellow_creates_lists_and_deletes(self, fellow_client, client, people):
        row = self._add(fellow_client, people, "2026-10-01", "2026-10-03", note="Family")
        assert row.status_code == 201
        assert row.json()["fellow_name"] == "Ada" and row.json()["note"] == "Family"
        listed = fellow_client.get("/api/call/preferences", params={
            "start": "2026-10-03", "end": "2026-10-31"}).json()
        assert listed["day_cap"] == 20 and len(listed["preferences"]) == 1
        path = f"/api/call/preferences/{row.json()['id']}"
        assert fellow_client.delete(path).status_code == 200
        assert fellow_client.delete(path).status_code == 404
        actions = [e["action"] for e in client.get(
            "/api/audit", params={"entity": "call_preference"}).json()["entries"]]
        assert actions == ["delete", "create"]

    def test_validation(self, client, people, db_session):
        assert self._add(client, people, "2026-10-03", "2026-10-01").status_code == 422
        assert self._add(client, people, "2026-10-01", "2026-10-01",
                         note="MRN 12345").status_code == 422
        crud_fellows.update_fellow(
            db_session, crud_fellows.get_fellow_by_name(db_session, "Cy"), active=False)
        assert self._add(client, people, "2026-10-01", "2026-10-01", "Cy").status_code == 422

    def test_cap_is_per_academic_year(self, client, people):
        client.put("/api/call/rules", json={"preference_day_cap": 5})
        assert self._add(client, people, "2027-06-01", "2027-06-03").status_code == 201
        overlap = self._add(client, people, "2027-06-03", "2027-06-04")
        assert overlap.status_code == 409 and "already on" in overlap.json()["detail"]
        # Jun 28 - Jul 2: three more days this year (6 of 5), two next year.
        over = self._add(client, people, "2027-06-28", "2027-07-02")
        assert over.status_code == 409
        assert over.json()["detail"] == (
            "3 of 5 rather-not days are used in the academic year 2026-2027; this would add 3")
        assert self._add(client, people, "2027-06-29", "2027-07-05").status_code == 201
        assert self._add(client, people, "2027-06-10", "2027-06-10").status_code == 409
        assert self._add(client, people, "2027-06-10", "2027-06-10", "Bo").status_code == 201

    def test_the_date_moves_and_points_stay(self, client, people):
        plain = _fill(client, "2026-09-14", "2026-09-18", shift_type_keys=["weeknight"])
        mine = [a["date"] for a in plain["assignments"] if a["fellow_id"] == people["Ada"]]
        self._add(client, people, mine[0], mine[0])
        asked = _fill(client, "2026-09-14", "2026-09-18", shift_type_keys=["weeknight"])
        assert [b["total_points"] for b in asked["balance"]] == [
            b["total_points"] for b in plain["balance"]]
        hit = [a for a in asked["assignments"]
               if a["fellow_id"] == people["Ada"] and a["date"] == mine[0]]
        assert [(p["fellow_id"], p["name"], p["date"]) for p in asked["broken_preferences"]] == [
            (people["Ada"], "Ada", a["date"]) for a in hit]

    def test_a_wish_that_cannot_be_kept_is_listed(self, client, people):
        self._add(client, people, "2026-09-16", "2026-09-16")
        body = _fill(client, "2026-09-16", "2026-09-16", fellow_ids=[people["Ada"]])
        assert body["broken_preferences"] == [{
            "fellow_id": people["Ada"], "name": "Ada", "date": "2026-09-16",
            "shift_type_key": "weeknight"}]
        assert body["assignments"][0]["reason"].endswith("Falls on a rather-not date.")


# ── Holiday memory ────────────────────────────────────
class TestHolidayHistory:
    @pytest.fixture
    def christmas(self, client, people, type_ids):
        for year in (2025, 2026):
            client.post(f"/api/call/holidays/us/{year}")
        assert _shift(client, people, type_ids, "2025-12-25", "holiday", "Ada").status_code == 201

    def test_history(self, client, fellow_client, people, christmas):
        body = fellow_client.get("/api/call/holiday-history",
                                 params={"through": 2026, "years": 2}).json()
        assert body["years"] == [2025, 2026]
        rows = {r["name"]: r["entries"] for r in body["holidays"]}
        assert rows["Christmas Day"] == [
            {"year": 2025, "date": "2025-12-25",
             "fellows": [{"fellow_id": people["Ada"], "name": "Ada"}], "draft": False},
            {"year": 2026, "date": "2026-12-25", "fellows": [], "draft": False}]
        # 2025-01 lies in 2024-25 and is not shown; July leads the academic year.
        assert body["holidays"][0]["name"] == "Independence Day"
        assert [e["date"] for e in rows["New Year's Day"]] == ["2026-01-01"]

    def test_history_follows_the_start_month(self, client, fellow_client, people,
                                             christmas):
        """A January start shows the calendar year and leads with January."""
        assert client.put("/api/settings/academic_year_start_month",
                          json={"value": 1}).status_code == 200
        body = fellow_client.get("/api/call/holiday-history",
                                 params={"through": 2026, "years": 2}).json()
        assert body["years"] == [2025, 2026]
        rows = {r["name"]: r["entries"] for r in body["holidays"]}
        # 2025-01-01 is inside the window now, and January leads the year.
        assert [e["date"] for e in rows["New Year's Day"]] == ["2025-01-01", "2026-01-01"]
        assert body["holidays"][0]["name"] == "New Year's Day"

    def test_autofill_gives_the_holiday_to_somebody_else(self, client, people, type_ids,
                                                         christmas):
        """All level this year, so the first by name would get it: Ada again."""
        body = _fill(client, "2026-12-25", "2026-12-25")
        assert body["assignments"][0]["fellow_id"] != people["Ada"]
        assert body["repeated_holidays"] == []
        # Never at the cost of this year's balance: with Bo and Cy ahead, it is Ada's.
        for name, day in (("Bo", "2026-09-16"), ("Cy", "2026-09-17")):
            _shift(client, people, type_ids, day, "weeknight", name)
        body = _fill(client, "2026-12-25", "2026-12-25")
        assert body["repeated_holidays"] == [{
            "fellow_id": people["Ada"], "name": "Ada", "date": "2026-12-25",
            "shift_type_key": "holiday", "holiday": "Christmas Day"}]
        assert "Also worked this holiday last academic year." in body["assignments"][0]["reason"]


# ── Stored reasons ────────────────────────────────────
class TestReasons:
    def _apply(self, client, assignments):
        response = client.post("/api/call/autofill/apply", json={"assignments": assignments})
        assert response.status_code == 200, response.text
        return response.json()["shifts"]

    def test_apply_stores_the_words_of_the_preview(self, client, people):
        body = _fill(client, "2026-09-14", "2026-09-27", weekend_as_block=True)
        shifts = self._apply(client, body["assignments"])
        assert {(s["date"], s["shift_type_key"]): s["reason"] for s in shifts} == {
            (a["date"], a["shift_type_key"]): a["reason"] for a in body["assignments"]}

    def test_a_submitted_reason_is_ignored_and_edits_are_described(self, client, people):
        row = {"date": "2026-09-16", "shift_type_key": "weeknight", "fellow_id": people["Cy"],
               "reason": "pt Smith Jones"}
        assert self._apply(client, [row])[0]["reason"] == (
            "Before this fill: 0 points (team average 0) this academic year. "
            "After it: 1 point (team average 0.33). "
            "Unavailable: 0 of 2 others.")

    @pytest.fixture
    def filled(self, client, people):
        shift = self._apply(client, [{"date": "2026-09-16", "shift_type_key": "weeknight",
                                      "fellow_id": people["Ada"]}])[0]
        assert shift["reason"]
        return shift

    def test_kept_when_only_the_note_changes(self, client, people, filled):
        path = f"/api/call/shifts/{filled['id']}"
        saved = client.put(path, json={"note": "x", "fellow_id": people["Ada"]}).json()
        assert saved["reason"] == filled["reason"]

    def test_cleared_by_an_edit(self, client, people, filled):
        path = f"/api/call/shifts/{filled['id']}"
        assert client.put(path, json={"fellow_id": people["Bo"]}).json()["reason"] is None

    def test_cleared_by_a_move_to_another_date(self, client, filled):
        path = f"/api/call/shifts/{filled['id']}"
        assert client.put(path, json={"date": "2026-09-17"}).json()["reason"] is None

    def test_cleared_by_a_swap(self, client, people, filled, db_session):
        swap = client.post("/api/swaps", json={
            "shift_id": filled["id"], "to_fellow_id": people["Bo"]}).json()
        client.post(f"/api/swaps/{swap['id']}/decide", json={"decision": "approved"})
        assert db_session.query(CallShift).one().reason is None

    def test_cleared_by_a_cover(self, client, people, filled):
        body = client.post(f"/api/call/shifts/{filled['id']}/cover",
                           json={"coverer_fellow_id": people["Bo"]}).json()
        assert body["shift"]["reason"] is None


def test_carried_days_match_the_parser(db_session, people):
    """The weekday rule holds on what the real parser produces, blanks included."""
    from services import call_context

    _load(db_session, (SEP14, ["Ada (Away),x,x,x,,"]))
    schedule = call_context.load_schedule(db_session)
    monday = date(2026, 9, 14)
    assert schedule.rotations[people["Ada"]] == {
        monday + timedelta(days=k): {"away"} for k in range(7)}
    assert set(schedule.sessions[people["Ada"]]) == {monday + timedelta(days=k) for k in range(3)}
