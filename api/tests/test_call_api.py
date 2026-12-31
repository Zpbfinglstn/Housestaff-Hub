"""Phase 4 call endpoints: contract, access, audit and end-to-end fairness.

The db_session fixture wipes every table between tests, so shift types are
re-seeded per test through the ``call_db`` fixture. Dates are chosen against
the real 2026 calendar (2026-09-05 is a Saturday; 2026-09-07 is Labor Day).
"""

import time
from datetime import date

import pytest

from crud import call as crud_call
from crud import fellows as crud_fellows
from services import clock

FIXED_TODAY = date(2026, 9, 7)  # a Monday, inside AY 2026-07-01..2027-06-30


@pytest.fixture
def call_db(db_session):
    """Empty DB holding the four seeded shift types."""
    crud_call.seed_shift_types(db_session)
    return db_session


@pytest.fixture
def people(call_db):
    """Six active fellows plus one inactive and one non-fellow, by name."""
    names = ["Ada", "Bo", "Cy", "Dee", "Ed", "Fay"]
    ids = {name: str(crud_fellows.create_fellow(call_db, name).id) for name in names}
    ids["Sleeping"] = str(crud_fellows.create_fellow(
        call_db, "Sleeping", active=False).id)
    ids["Attending"] = str(crud_fellows.create_fellow(
        call_db, "Attending", role="attending").id)
    return ids


@pytest.fixture
def type_ids(call_db):
    return {row.key: str(row.id) for row in crud_call.list_shift_types(call_db)}


def _pin_today(monkeypatch):
    """Freeze the router's clock so default-range expectations never drift."""
    monkeypatch.setattr(clock, "today", lambda: date(2026, 9, 7))


def _create(client, people, day, key, fellow, type_ids, note=None):
    body = {"date": day.isoformat(), "shift_type_id": type_ids[key],
            "fellow_id": people[fellow]}
    if note is not None:
        body["note"] = note
    return client.post("/api/call/shifts", json=body)


# ── Shift types ───────────────────────────────────────
class TestShiftTypes:
    def test_seeded_exactly_as_spec(self, client, call_db):
        rows = client.get("/api/call/shift-types").json()["shift_types"]
        assert {r["key"]: (r["weight"], r["days"], r["color"]) for r in rows} == {
            "weeknight": (1.0, "weekday", "#3B82F6"),
            "weekend_call": (2.0, "weekend", "#F59E0B"),
            "weekend_rounds": (1.5, "weekend", "#8B5CF6"),
            "holiday": (3.0, "holiday", "#EF4444"),
        }
        assert all(r["active"] for r in rows)

    def test_create_and_conflicts(self, client, type_ids):
        created = client.post("/api/call/shift-types", json={
            "key": "float", "name": "Float night", "weight": 2.5,
            "color": "#123456", "days": "any",
        })
        assert created.status_code == 201
        body = created.json()
        assert body["key"] == "float" and body["weight"] == 2.5
        # Duplicate key and duplicate name are both refused.
        dup_key = client.post("/api/call/shift-types", json={
            "key": "float", "name": "Other", "weight": 1.0})
        assert dup_key.status_code == 409
        dup_name = client.post("/api/call/shift-types", json={
            "key": "other", "name": "Float night", "weight": 1.0})
        assert dup_name.status_code == 409

    def test_seeding_never_undoes_a_rename(self, client, type_ids, call_db):
        """Startup seeds every time; a renamed type must survive a restart."""
        assert client.put(f"/api/call/shift-types/{type_ids['weeknight']}",
                          json={"key": "night"}).status_code == 200
        crud_call.seed_shift_types(call_db)
        keys = {r["key"] for r in client.get("/api/call/shift-types").json()["shift_types"]}
        assert keys == {"night", "weekend_call", "weekend_rounds", "holiday"}

    @pytest.mark.parametrize("weight", ["Infinity", "NaN", "1e999", "101"])
    def test_weight_must_be_a_sane_number(self, client, type_ids, weight):
        headers = {"Content-Type": "application/json"}
        assert client.put(f"/api/call/shift-types/{type_ids['weeknight']}", headers=headers,
                          content='{"weight": %s}' % weight).status_code == 422
        assert client.post("/api/call/shift-types", headers=headers,
                           content='{"key": "x", "name": "X", "weight": %s}' % weight
                           ).status_code == 422

    @pytest.mark.parametrize("body,status", [
        ({"key": "a,b", "name": "X", "weight": 1.0}, 422),
        ({"key": "", "name": "X", "weight": 1.0}, 422),
        ({"key": "x", "name": "", "weight": 1.0}, 422),
        ({"key": "x", "name": "X", "weight": 1.0, "days": "sometimes"}, 422),
        ({"key": "x", "name": "X", "weight": 0}, 422),
        ({"key": "x", "name": "X", "weight": -1.0}, 422),
        ({"key": "x", "name": "X", "weight": 1.0, "color": "red"}, 422),
        # StrictText on the name: MRN-style content is refused.
        ({"key": "x", "name": "Call MRN 12345", "weight": 1.0}, 422),
    ])
    def test_invalid_payloads(self, client, body, status):
        assert client.post("/api/call/shift-types", json=body).status_code == status

    def test_update_rules(self, client, type_ids):
        tid = type_ids["weeknight"]
        assert client.put(f"/api/call/shift-types/{tid}",
                          json={"weight": 1.25}).json()["weight"] == 1.25
        # Non-nullable fields cannot be set to null; color may be cleared.
        assert client.put(f"/api/call/shift-types/{tid}",
                          json={"name": None}).status_code == 422
        assert client.put(f"/api/call/shift-types/{tid}",
                          json={"color": None}).status_code == 200
        assert client.put("/api/call/shift-types/missing",
                          json={"weight": 1.0}).status_code == 404
        # Renaming onto an existing key is refused and leaves the row untouched.
        assert client.put(f"/api/call/shift-types/{tid}",
                          json={"key": "holiday"}).status_code == 409
        rows = {r["key"]: r for r in client.get("/api/call/shift-types").json()["shift_types"]}
        assert rows["weeknight"]["key"] == "weeknight"


# ── Shifts ────────────────────────────────────────────
class TestShifts:
    def test_create_list_update_delete(self, client, people, type_ids):
        created = _create(client, people, date(2026, 9, 8), "weeknight", "Ada",
                          type_ids, note="covered")
        assert created.status_code == 201
        body = created.json()
        assert body["shift_type_key"] == "weeknight"
        assert body["fellow_name"] == "Ada"
        assert body["note"] == "covered"
        shift_id = body["id"]

        # The exact triple is refused.
        assert _create(client, people, date(2026, 9, 8), "weeknight", "Ada",
                       type_ids).status_code == 409
        # A different type on the same date is fine (the unique rule is the triple).
        assert _create(client, people, date(2026, 9, 8), "weeknight", "Bo",
                       type_ids).status_code == 201

        listed = client.get("/api/call/shifts",
                            params={"start": "2026-09-08", "end": "2026-09-08"}).json()
        assert len(listed["shifts"]) == 2
        # Range filter excludes it.
        assert client.get("/api/call/shifts", params={"start": "2026-09-09"}
                          ).json()["shifts"] == []

        moved = client.put(f"/api/call/shifts/{shift_id}",
                           json={"date": "2026-09-15", "note": None})
        assert moved.status_code == 200
        assert moved.json()["date"] == "2026-09-15" and moved.json()["note"] is None
        # Moving onto an existing triple (Bo's Sep 8 weeknight) is refused.
        assert client.put(f"/api/call/shifts/{shift_id}",
                          json={"date": "2026-09-08", "fellow_id": people["Bo"]}
                          ).status_code == 409
        assert client.put(f"/api/call/shifts/{shift_id}",
                          json={"date": None}).status_code == 422

        assert client.delete(f"/api/call/shifts/{shift_id}").status_code == 200
        assert client.delete(f"/api/call/shifts/{shift_id}").status_code == 404
        assert client.put("/api/call/shifts/missing", json={"date": "2026-09-08"}
                          ).status_code == 404

    def test_only_active_fellows_take_call(self, client, people, type_ids):
        # Inactive fellow and non-fellow role are refused; unknown id is 404.
        for fellow, status in (("Sleeping", 422), ("Attending", 422)):
            response = _create(client, people, date(2026, 9, 8), "weeknight",
                               fellow, type_ids)
            assert response.status_code == status, fellow
        response = client.post("/api/call/shifts", json={
            "date": "2026-09-08", "shift_type_id": type_ids["weeknight"],
            "fellow_id": "missing-id"})
        assert response.status_code == 404
        assert client.get("/api/call/shifts").json()["shifts"] == []

    def test_unknown_shift_type(self, client, people):
        response = client.post("/api/call/shifts", json={
            "date": "2026-09-08", "shift_type_id": "missing",
            "fellow_id": people["Ada"]})
        assert response.status_code == 404

    def test_note_is_strict_phi(self, client, people, type_ids):
        response = _create(client, people, date(2026, 9, 8), "weeknight", "Ada",
                           type_ids, note="pt Smith Jones seen in clinic")
        assert response.status_code == 422
        assert "Smith" not in response.text  # the violation never echoes the text
        assert client.get("/api/call/shifts").json()["shifts"] == []

    def test_range_validation(self, client):
        assert client.get("/api/call/shifts", params={
            "start": "2026-09-10", "end": "2026-09-01"}).status_code == 422

    def test_half_typed_years_are_refused(self, client, people, type_ids):
        assert _create(client, people, date(202, 9, 8), "weeknight", "Ada",
                       type_ids).status_code == 422
        assert client.get("/api/call/tally", params={"start": "0001-01-01"}).status_code == 422
        assert client.post("/api/call/autofill", json={
            "start": "2026-07-01", "end": "9999-12-31"}).status_code == 422


# ── Tally ─────────────────────────────────────────────
class TestTally:
    def test_hand_computed_equity(self, client, people, type_ids):
        client.post("/api/call/holidays/us/2026")  # Sep 7 is Labor Day
        _create(client, people, date(2026, 9, 5), "weekend_call", "Ada", type_ids)
        _create(client, people, date(2026, 9, 6), "weekend_call", "Ada", type_ids)
        _create(client, people, date(2026, 9, 7), "holiday", "Bo", type_ids)
        body = client.get("/api/call/tally", params={
            "start": "2026-09-01", "end": "2026-09-30"}).json()
        rows = {r["name"]: r for r in body["fellows"]}
        # mean = (4 + 3 + 0 + 0 + 0 + 0) / 6 = 1.1667
        assert rows["Ada"]["weekend_shifts"] == 2
        assert rows["Ada"]["weekends_worked"] == 1
        assert rows["Ada"]["weighted_points"] == 4.0
        assert rows["Ada"]["delta_from_mean"] == pytest.approx(2.83, abs=0.01)
        assert rows["Bo"]["holiday_shifts"] == 1
        assert rows["Bo"]["weighted_points"] == 3.0
        assert rows["Bo"]["delta_from_mean"] == pytest.approx(1.83, abs=0.01)
        # Zero-shift fellows are in the pool, and the inactive/non-fellow are not.
        assert rows["Fay"]["total"] == 0
        assert rows["Fay"]["delta_from_mean"] == pytest.approx(-1.17, abs=0.01)
        assert "Sleeping" not in rows and "Attending" not in rows
        # Warnings are labelled as scheduling checks, never compliance.
        assert "ACGME" in body["note"] and "not" in body["note"]

    def test_default_range_is_the_academic_year(self, client, people, type_ids,
                                                monkeypatch):
        _pin_today(monkeypatch)
        _create(client, people, date(2026, 7, 5), "weeknight", "Ada", type_ids)
        body = client.get("/api/call/tally").json()
        assert body["start"] == "2026-07-01" and body["end"] == "2027-06-30"
        assert {r["name"] for r in body["fellows"] if r["total"]} == {"Ada"}
        # A one-sided range keeps the given date and extends to the academic
        # year that contains it.
        partial = client.get("/api/call/tally", params={"start": "2026-09-01"}).json()
        assert partial["start"] == "2026-09-01" and partial["end"] == "2027-06-30"

    def test_academic_year_starts_on_july_first(self, client, people, type_ids):
        """Jun 30 and Jul 1 are neighbours in different years."""
        _create(client, people, date(2026, 6, 30), "weeknight", "Ada", type_ids)
        _create(client, people, date(2026, 7, 1), "weeknight", "Ada", type_ids)
        old = client.get("/api/call/tally", params={"end": "2026-06-30"}).json()
        new = client.get("/api/call/tally", params={"start": "2026-07-01"}).json()
        assert (old["start"], old["end"]) == ("2025-07-01", "2026-06-30")
        assert (new["start"], new["end"]) == ("2026-07-01", "2027-06-30")
        for body in (old, new):
            ada = next(r for r in body["fellows"] if r["name"] == "Ada")
            assert ada["weighted_points"] == 1.0  # each year counts its own
            assert ada["delta_from_mean"] == 0.83  # 1 - 1/6
            assert [w["code"] for w in ada["warnings"]] == ["back_to_back"]

    def test_default_range_follows_the_start_month(self, client, people, type_ids,
                                                   monkeypatch):
        """The setting moves the equity year too, not just the levels."""
        _pin_today(monkeypatch)
        assert client.put("/api/settings/academic_year_start_month",
                          json={"value": 1}).status_code == 200
        _create(client, people, date(2026, 3, 2), "weeknight", "Ada", type_ids)
        body = client.get("/api/call/tally").json()
        assert body["start"] == "2026-01-01" and body["end"] == "2026-12-31"
        assert {r["name"] for r in body["fellows"] if r["total"]} == {"Ada"}

    def test_back_to_back_warning_surfaces(self, client, people, type_ids):
        _create(client, people, date(2026, 9, 8), "weeknight", "Ada", type_ids)
        _create(client, people, date(2026, 9, 9), "weeknight", "Ada", type_ids)
        body = client.get("/api/call/tally", params={
            "start": "2026-09-01", "end": "2026-09-30"}).json()
        ada = next(r for r in body["fellows"] if r["name"] == "Ada")
        codes = {w["code"] for w in ada["warnings"]}
        assert "back_to_back" in codes


# ── Autofill ──────────────────────────────────────────
class TestAutofill:
    def _four_weekend_blocks(self, client, people):
        return client.post("/api/call/autofill", json={
            "start": "2026-08-15", "end": "2026-09-06",
            "shift_type_keys": ["weekend_call"],
            "fellow_ids": [people[n] for n in ("Ada", "Bo", "Cy", "Dee")],
            "weekend_as_block": True,
        })

    def test_block_fairness_end_to_end(self, client, people):
        body = self._four_weekend_blocks(client, people).json()
        assert body["unmet"] == [] and body["relaxed"] == []
        assert len(body["assignments"]) == 8  # 4 blocks x Sat+Sun
        # The proposal itself writes nothing.
        assert client.get("/api/call/shifts").json()["shifts"] == []
        # Projected tally: each of the four worked exactly one weekend. The
        # mean covers all six active fellows (Ed/Fay zero), so their deltas
        # are 4 - 16/6 = 1.33 and 0 - 16/6 = -2.67.
        projected = {r["name"]: r for r in body["projected_tally"]["fellows"]}
        for name in ("Ada", "Bo", "Cy", "Dee"):
            row = projected[name]
            assert row["weekends_worked"] == 1
            assert row["weekend_shifts"] == 2
            assert row["weighted_points"] == 4.0
            assert row["delta_from_mean"] == pytest.approx(1.33, abs=0.01)
        assert projected["Ed"]["delta_from_mean"] == pytest.approx(-2.67, abs=0.01)
        # Every assigned date really is a weekend.
        assert all(date.fromisoformat(a["date"]).weekday() >= 5
                   for a in body["assignments"])

    def test_apply_is_all_or_nothing(self, client, people):
        body = self._four_weekend_blocks(client, people).json()
        applied = client.post("/api/call/autofill/apply",
                              json={"assignments": body["assignments"]})
        assert applied.status_code == 200
        assert applied.json()["created"] == 8
        assert len(client.get("/api/call/shifts").json()["shifts"]) == 8
        # Applying the same proposal again is refused wholesale.
        again = client.post("/api/call/autofill/apply",
                            json={"assignments": body["assignments"]})
        assert again.status_code == 422
        assert len(client.get("/api/call/shifts").json()["shifts"]) == 8

    def test_history_fellow_gets_fewer(self, client, people, type_ids):
        for day in (date(2026, 7, 6), date(2026, 7, 7), date(2026, 7, 8)):
            _create(client, people, day, "weeknight", "Ada", type_ids)
        body = client.post("/api/call/autofill", json={
            "start": "2026-09-08", "end": "2026-09-11",
            "shift_type_keys": ["weeknight"],
            "fellow_ids": [people[n] for n in ("Ada", "Bo", "Cy")],
        }).json()
        counts = {}
        for a in body["assignments"]:
            counts[a["fellow_id"]] = counts.get(a["fellow_id"], 0) + 1
        assert counts.get(people["Ada"], 0) == 0  # history keeps Ada out
        assert counts.get(people["Bo"], 0) == 2
        assert counts.get(people["Cy"], 0) == 2

    def test_three_month_spread_within_one_weekend_call(self, client, people):
        client.post("/api/call/holidays/us/2026")
        body = client.post("/api/call/autofill", json={
            "start": "2026-07-01", "end": "2026-09-30",
            "fellow_ids": [people[n] for n in ("Ada", "Bo", "Cy", "Dee", "Ed", "Fay")],
        }).json()
        assert body["unmet"] == []
        points = [r["weighted_points"] for r in body["projected_tally"]["fellows"]]
        assert max(points) - min(points) <= 2.0

    def test_range_across_the_academic_year_boundary(self, client, people, type_ids):
        """Jun 29 (Tue) - Jul 2 2027 (Fri), traced by hand.

        History is the year of the start date: Ada's Jun 1 counts (1.0); her
        Jun 1 2026 and Bo's Jul 12 2027 belong to other years and do not.
        Ada already holds Jul 1, which must be kept, counted and not refilled.
        Jun 30 and Jul 2 touch it, so both are Bo's; Jun 29 touches Bo's
        Jun 30, so it is Ada's. Totals: Ada 1 + 2 = 3, Bo 2.
        """
        for day, name in ((date(2026, 6, 1), "Ada"), (date(2027, 6, 1), "Ada"),
                          (date(2027, 7, 1), "Ada"), (date(2027, 7, 12), "Bo")):
            assert _create(client, people, day, "weeknight", name, type_ids).status_code == 201
        body = client.post("/api/call/autofill", json={
            "start": "2027-06-29", "end": "2027-07-02",
            "shift_type_keys": ["weeknight"],
            "fellow_ids": [people["Ada"], people["Bo"]],
        }).json()
        assert [(a["date"], a["fellow_id"]) for a in body["assignments"]] == [
            ("2027-06-29", people["Ada"]), ("2027-06-30", people["Bo"]),
            ("2027-07-02", people["Bo"])]
        assert body["relaxed"] == [] and body["unmet"] == []
        assert [(b["name"], b["history_points"], b["range_points"], b["total_points"],
                 b["target_points"], b["available_days"]) for b in body["balance"]] == [
            ("Ada", 1.0, 2.0, 3.0, 2.5, 4), ("Bo", 0.0, 2.0, 2.0, 2.5, 4)]
        # The projected tally is the range alone, over all six active fellows:
        # Ada and Bo 2.0 each, mean 4 / 6 = 0.67.
        rows = {r["name"]: r for r in body["projected_tally"]["fellows"]}
        assert (rows["Ada"]["weighted_points"], rows["Bo"]["weighted_points"]) == (2.0, 2.0)
        assert (rows["Ada"]["delta_from_mean"], rows["Fay"]["delta_from_mean"]) == (1.33, -0.67)

    def test_spacing_holds_across_july_first(self, client, people, type_ids):
        """Ada is first in line, but worked Jun 30 - in the previous year."""
        _create(client, people, date(2026, 6, 30), "weeknight", "Ada", type_ids)
        body = client.post("/api/call/autofill", json={
            "start": "2026-07-01", "end": "2026-07-01"}).json()
        assert [a["fellow_id"] for a in body["assignments"]] == [people["Bo"]]
        assert all(b["history_points"] == 0.0 for b in body["balance"])

    def test_autofill_baseline_follows_the_start_month(self, client, people, type_ids):
        """The baseline year moves with the setting: a March shift is history
        for a September auto-fill under a January start, and not under July."""
        assert client.put("/api/settings/academic_year_start_month",
                          json={"value": 1}).status_code == 200
        _create(client, people, date(2026, 3, 2), "weeknight", "Ada", type_ids)
        body = client.post("/api/call/autofill", json={
            "start": "2026-09-08", "end": "2026-09-08"}).json()
        ada = next(b for b in body["balance"] if b["name"] == "Ada")
        assert ada["history_points"] == 1.0
        # Ada carries history, so the day goes to Bo.
        assert [a["fellow_id"] for a in body["assignments"]] == [people["Bo"]]

    def test_approved_time_off_reaches_every_step(self, client, people, monkeypatch):
        """The phase 5 hook: autofill avoids it and apply refuses it."""
        from routers import call as call_router

        off = frozenset({(people["Ada"], date(2026, 9, 8))})
        assignment = {"date": "2026-09-08", "shift_type_key": "weeknight",
                      "fellow_id": people["Ada"]}
        monkeypatch.setattr(call_router, "_unavailable", lambda db, start, end: off)
        body = client.post("/api/call/autofill", json={
            "start": "2026-09-08", "end": "2026-09-08"}).json()
        assert [a["fellow_id"] for a in body["assignments"]] == [people["Bo"]]
        assert client.post("/api/call/autofill/apply",
                           json={"assignments": [assignment]}).status_code == 422

    def test_stale_proposal_never_double_books(self, client, people, type_ids):
        body = client.post("/api/call/autofill", json={
            "start": "2026-09-08", "end": "2026-09-08"}).json()
        assert body["assignments"][0]["fellow_id"] == people["Ada"]
        _create(client, people, date(2026, 9, 8), "weeknight", "Bo", type_ids)
        response = client.post("/api/call/autofill/apply",
                               json={"assignments": body["assignments"]})
        assert response.status_code == 422
        assert "already filled" in response.json()["detail"]
        assert len(client.get("/api/call/shifts").json()["shifts"]) == 1

    def test_full_year_applies_and_tallies_as_projected(self, client, people):
        for year in (2026, 2027):
            client.post(f"/api/call/holidays/us/{year}")
        span = {"start": "2026-07-01", "end": "2027-06-30"}
        body = client.post("/api/call/autofill", json={**span, "weekend_as_block": True}).json()
        applied = client.post("/api/call/autofill/apply",
                              json={"assignments": body["assignments"]})
        assert applied.status_code == 200
        assert client.get("/api/call/tally", params=span).json() == body["projected_tally"]
        # Nothing is left to fill.
        again = client.post("/api/call/autofill", json=span).json()
        assert again["assignments"] == [] and again["unmet"] == []

    def test_full_year_is_fast(self, client, people):
        client.post("/api/call/holidays/us/2026")
        began = time.monotonic()
        body = client.post("/api/call/autofill", json={
            "start": "2026-01-01", "end": "2026-12-31",
            "fellow_ids": [people[n] for n in ("Ada", "Bo", "Cy", "Dee", "Ed", "Fay")],
        }).json()
        assert time.monotonic() - began < 5.0
        assert body["unmet"] == []

    def test_relaxed_and_unmet_are_reported(self, client, people):
        # One fellow over consecutive weekdays: back-to-back must be relaxed.
        body = client.post("/api/call/autofill", json={
            "start": "2026-09-08", "end": "2026-09-09",
            "shift_type_keys": ["weeknight"],
            "fellow_ids": [people["Ada"]],
        }).json()
        assert len(body["assignments"]) == 2
        assert [r["constraint"] for r in body["relaxed"]] == ["back_to_back"]

    def test_block_gives_one_fellow_the_whole_weekend(self, client, people):
        body = client.post("/api/call/autofill", json={
            "start": "2026-09-05", "end": "2026-09-06",
            "shift_type_keys": ["weekend_call"],
            "fellow_ids": [people["Ada"]],
            "weekend_as_block": True,
        }).json()
        assert len(body["assignments"]) == 2
        assert {a["fellow_id"] for a in body["assignments"]} == {people["Ada"]}
        assert {a["date"] for a in body["assignments"]} == {
            "2026-09-05", "2026-09-06"}
        assert body["relaxed"] == [] and body["unmet"] == []

    def test_request_validation(self, client, people, type_ids):
        base = {"start": "2026-09-08", "end": "2026-09-11",
                "fellow_ids": [people["Ada"]]}
        assert client.post("/api/call/autofill",
                           json={**base, "end": "2026-09-01"}).status_code == 422
        assert client.post("/api/call/autofill",
                           json={**base, "shift_type_keys": ["nope"]}).status_code == 404
        assert client.post("/api/call/autofill",
                           json={**base, "fellow_ids": ["missing"]}).status_code == 404
        assert client.post("/api/call/autofill",
                           json={**base, "fellow_ids": [people["Sleeping"]]}
                           ).status_code == 422
        assert client.post("/api/call/autofill/apply",
                           json={"assignments": []}).status_code == 422

    def test_apply_rejects_bad_rows_wholesale(self, client, people, type_ids):
        good = {"date": "2026-09-08", "shift_type_key": "weeknight",
                "fellow_id": people["Ada"]}
        bad = {"date": "2026-09-09", "shift_type_key": "weeknight",
               "fellow_id": people["Sleeping"]}
        response = client.post("/api/call/autofill/apply",
                               json={"assignments": [good, bad]})
        assert response.status_code == 422
        assert client.get("/api/call/shifts").json()["shifts"] == []


# ── Holidays ──────────────────────────────────────────
class TestHolidays:
    def test_add_us_holidays_is_idempotent(self, client):
        first = client.post("/api/call/holidays/us/2026").json()
        assert first["added"] == 11 and first["skipped"] == 0
        names = {h["name"] for h in first["holidays"]}
        assert "Labor Day" in names and "Thanksgiving Day" in names
        second = client.post("/api/call/holidays/us/2026").json()
        assert second["added"] == 0 and second["skipped"] == 11
        listed = client.get("/api/call/holidays").json()["holidays"]
        assert len(listed) == 11
        assert listed[0] == {"date": "2026-01-01", "name": "New Year's Day"}

    def test_year_bounds(self, client):
        assert client.post("/api/call/holidays/us/0").status_code == 422
        assert client.post("/api/call/holidays/us/10000").status_code == 422

    def test_holiday_shifts_count(self, client, people, type_ids):
        client.post("/api/call/holidays/us/2026")
        _create(client, people, date(2026, 9, 7), "holiday", "Ada", type_ids)
        body = client.get("/api/call/tally", params={
            "start": "2026-09-01", "end": "2026-09-30"}).json()
        ada = next(r for r in body["fellows"] if r["name"] == "Ada")
        assert ada["holiday_shifts"] == 1


# ── Import / export ───────────────────────────────────
class TestImportExport:
    def _import(self, client, text, filename="call.csv"):
        return client.post("/api/call/import",
                           files={"file": (filename, text.encode("utf-8"), "text/csv")})

    def test_round_trip(self, client, people, type_ids):
        _create(client, people, date(2026, 9, 8), "weeknight", "Ada", type_ids)
        exported = client.get("/api/call/export.csv")
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("text/csv")
        assert "attachment" in exported.headers["content-disposition"]
        lines = exported.text.strip().splitlines()
        assert lines[0] == "date,shift_type,fellow"
        assert lines[1] == "2026-09-08,weeknight,Ada"

        # Re-importing the same sheet is refused (already scheduled).
        response = self._import(client, exported.text)
        assert response.status_code == 422
        assert len(client.get("/api/call/shifts").json()["shifts"]) == 1

    def test_import_valid_rows(self, client, people):
        text = ("date,shift_type,fellow\n"
                "2026-09-08,weeknight,Ada\n"
                "2026-09-09,weekend_call,Bo\n")
        response = self._import(client, text)
        assert response.status_code == 200
        assert response.json()["imported"] == 2
        assert len(client.get("/api/call/shifts").json()["shifts"]) == 2

    def test_the_file_uses_the_programs_word(self, client, people, type_ids):
        """A residency exports and is asked for a ``resident`` column; files with
        another program's word, or from before the word was changed, still import."""
        _create(client, people, date(2026, 9, 7), "weeknight", "Ada", type_ids)
        assert client.put("/api/settings/trainee_word",
                          json={"value": "resident"}).status_code == 200
        assert client.get("/api/call/export.csv").text.splitlines()[0] == "date,shift_type,resident"
        for day, word in ((8, "resident"), (9, "fellow"), (10, "Trainee")):
            text = f"date,shift_type,{word}\n2026-09-{day:02d},weeknight,Ada\n"
            assert self._import(client, text).status_code == 200, word
        refused = self._import(client, "date,shift_type,person\n2026-09-11,weeknight,Ada\n")
        assert refused.status_code == 422
        assert refused.json()["detail"] == "row 1: header must be date,shift_type,resident"
        assert self._import(client, "date,shift_type\n2026-09-11,weeknight\n").status_code == 422

    def test_import_is_all_or_nothing(self, client, people):
        text = ("date,shift_type,fellow\n"
                "2026-09-08,weeknight,Ada\n"
                "2026-09-09,weeknight,Ghost\n")
        response = self._import(client, text)
        assert response.status_code == 422
        assert "Ghost" in response.text
        assert client.get("/api/call/shifts").json()["shifts"] == []

    @pytest.mark.parametrize("needed", [1, 2, 6])
    def test_many_people_on_one_shift(self, client, people, type_ids, needed):
        """"People needed" is what auto-fill aims for, never a limit on the chief."""
        client.put(f"/api/call/shift-types/{type_ids['weeknight']}", json={"people_needed": needed})
        text = "date,shift_type,fellow\n" + "".join(
            f"2026-09-08,weeknight,{name}\n" for name in ("Ada", "Bo", "Cy", "Dee"))
        assert self._import(client, text).json() == {"imported": 4, "warnings": []}
        # One more from a second file, and one by hand.
        more = self._import(client, "date,shift_type,fellow\n2026-09-08,weeknight,Ed\n")
        assert more.status_code == 200
        assert _create(client, people, date(2026, 9, 8), "weeknight", "Fay", type_ids).status_code == 201
        listed = client.get("/api/call/shifts").json()["shifts"]
        assert {row["fellow_name"] for row in listed} == {"Ada", "Bo", "Cy", "Dee", "Ed", "Fay"}

        # What reads the schedule copes with more people than needed.
        day = {"start": "2026-09-08", "end": "2026-09-08"}
        coverage = client.get("/api/call/coverage", params=day).json()
        assert coverage["open_total"] == 0
        [cell] = coverage["days"][0]["shift_types"]
        assert (cell["needed"], cell["assigned"]) == (needed, 6)
        filled = client.post("/api/call/autofill", json=day)
        assert filled.status_code == 200
        assert filled.json()["assignments"] == [] and filled.json()["unmet"] == []

    def test_the_same_person_twice_is_named_by_row(self, client, people, type_ids):
        text = ("date,shift_type,fellow\n"
                "2026-09-08,weeknight,Ada\n"
                "2026-09-08,weeknight,Bo\n"
                "2026-09-08,weeknight,Ada\n")
        response = self._import(client, text)
        assert response.status_code == 422
        assert response.json()["detail"] == "row 4: says the same as row 2; delete one of them"
        assert client.get("/api/call/shifts").json()["shifts"] == []

        _create(client, people, date(2026, 9, 8), "weeknight", "Bo", type_ids)
        response = self._import(client, "date,shift_type,fellow\n2026-09-08,weeknight,Bo\n")
        assert response.json()["detail"] == "row 2: 'Bo' already has this shift on that date"
        again = _create(client, people, date(2026, 9, 8), "weeknight", "Bo", type_ids)
        assert again.status_code == 409
        # The same person on another type of shift that day is no repetition.
        assert self._import(
            client, "date,shift_type,fellow\n2026-09-08,holiday,Bo\n").status_code == 200

    @pytest.mark.parametrize("text", [
        "",                                   # empty file
        "day,type,person\n2026-09-08,w,A\n",  # wrong header
        "date,shift_type,fellow\nnot-a-date,weeknight,Ada\n",
        "date,shift_type,fellow\n2026-09-08,weeknight\n",  # too few columns
    ])
    def test_import_parse_errors(self, client, text):
        assert self._import(client, text).status_code == 422

    def test_import_phi_cell_is_refused(self, client, people):
        text = ("date,shift_type,fellow\n"
                "2026-09-08,weeknight,pt Smith Jones\n")
        response = self._import(client, text)
        assert response.status_code == 422
        assert "Smith" not in response.text

    def test_import_rejects_non_csv_and_phi_filename(self, client):
        text = "date,shift_type,fellow\n2026-09-08,weeknight,Ada\n"
        assert self._import(client, text, filename="call.txt").status_code == 415
        assert self._import(client, text,
                            filename="call MRN 12345.csv").status_code == 422

    def test_export_neutralises_formula_cells(self, client, call_db):
        # "=Evil" passes the identifiers tier for fellow names but must be
        # neutralised on export so spreadsheets do not execute it.
        created = client.post("/api/fellows", json={"name": "=Evil"})
        assert created.status_code == 201
        fellow_id = created.json()["id"]
        types = {r["key"]: r["id"] for r in
                 client.get("/api/call/shift-types").json()["shift_types"]}
        assert client.post("/api/call/shifts", json={
            "date": "2026-09-08", "shift_type_id": types["weeknight"],
            "fellow_id": fellow_id}).status_code == 201
        lines = client.get("/api/call/export.csv").text.strip().splitlines()
        assert lines[-1] == "2026-09-08,weeknight,'=Evil"


# ── Access and audit ──────────────────────────────────
class TestAccessAndAudit:
    def test_fellows_read_call_data(self, fellow_client, people, type_ids):
        assert fellow_client.get("/api/call/shift-types").status_code == 200
        assert fellow_client.get("/api/call/shifts").status_code == 200
        assert fellow_client.get("/api/call/tally").status_code == 200
        assert fellow_client.get("/api/call/holidays").status_code == 200
        assert fellow_client.get("/api/call/export.csv").status_code == 200

    def test_fellows_cannot_write(self, fellow_client, people, type_ids):
        assert fellow_client.post("/api/call/shifts", json={
            "date": "2026-09-08", "shift_type_id": type_ids["weeknight"],
            "fellow_id": people["Ada"]}).status_code == 403
        assert fellow_client.post("/api/call/autofill", json={
            "start": "2026-09-08", "end": "2026-09-11"}).status_code == 403
        assert fellow_client.post("/api/call/import", files={
            "file": ("c.csv", b"date,shift_type,fellow\n", "text/csv")}).status_code == 403
        assert fellow_client.post("/api/call/holidays/us/2026").status_code == 403

    def test_writes_are_audited(self, client, people, type_ids):
        created = _create(client, people, date(2026, 9, 8), "weeknight", "Ada",
                          type_ids)
        shift_id = created.json()["id"]
        client.delete(f"/api/call/shifts/{shift_id}")
        client.post("/api/call/shift-types", json={
            "key": "float", "name": "Float", "weight": 1.0})
        client.post("/api/call/holidays/us/2026")
        for entity, action in (("call_shift", "create"), ("call_shift", "delete"),
                               ("shift_type", "create"), ("holiday", "create")):
            entries = client.get("/api/audit", params={
                "entity": entity, "action": action}).json()
            assert entries["total"] >= 1, (entity, action)
            assert entries["entries"][0]["actor_role"] == "chief"