"""Covers and paybacks: who works, whom it counts for, and what is owed.

Weights: weeknight 1, weekend call 2, weekend rounds 1.5. The router's clock is
pinned to Mon 2026-09-14, so "upcoming" never depends on the day of the run.
"""

from datetime import date

import pytest

from crud import call as crud_call
from crud import fellows as crud_fellows
from services import clock

NAMES = ("Ada", "Bo", "Cy")


@pytest.fixture(autouse=True)
def _pinned(monkeypatch):
    monkeypatch.setattr(clock, "today", lambda: date(2026, 9, 14))


@pytest.fixture
def people(db_session):
    crud_call.seed_shift_types(db_session)
    return {name: str(crud_fellows.create_fellow(db_session, name).id) for name in NAMES}


@pytest.fixture
def add(client, people, db_session):
    types = {row.key: str(row.id) for row in crud_call.list_shift_types(db_session)}

    def _add(day, key, name):
        response = client.post("/api/call/shifts", json={
            "date": day, "shift_type_id": types[key], "fellow_id": people[name]})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    return _add


@pytest.fixture
def cover(client, people):
    def _cover(shift_id, name, status=200, **more):
        response = client.post(f"/api/call/shifts/{shift_id}/cover",
                               json={"coverer_fellow_id": people[name], **more})
        assert response.status_code == status, response.text
        return response.json()

    return _cover


def _post(client, payback, action, status=200, **body):
    response = client.post(f"/api/call/paybacks/{payback['id']}/{action}", json=body or None)
    assert response.status_code == status, response.text
    return response.json()


def _points(client):
    """``{name: (counted, worked, delta)}`` for the academic year."""
    rows = client.get("/api/call/tally", params={"start": "2026-07-01"}).json()["fellows"]
    return {r["name"]: (r["weighted_points"], r["worked_points"], r["delta_from_mean"])
            for r in rows}


def _balances(client):
    rows = client.get("/api/call/paybacks").json()["balances"]
    return {r["name"]: (r["owes"], r["is_owed"]) for r in rows}


# ── Cover ─────────────────────────────────────────────
class TestCover:
    def test_the_shift_moves_and_still_counts_for_the_absent_fellow(self, client, add, cover):
        """One weekend call each, 2 points. Bo works Ada's: 2 / 2 / 2 as before."""
        first = add("2026-09-12", "weekend_call", "Ada")
        add("2026-10-10", "weekend_call", "Bo")
        add("2026-10-24", "weekend_call", "Cy")
        body = cover(first, "Bo", reason="sick", note="Called at 6")
        assert (body["shift"]["fellow_name"], body["shift"]["credit_fellow_name"]) == ("Bo", "Ada")
        owed = body["payback"]
        assert (owed["debtor_name"], owed["creditor_name"], owed["status"]) == ("Ada", "Bo", "owed")
        assert (owed["covered_date"], owed["shift_type_key"]) == ("2026-09-12", "weekend_call")
        assert (owed["reason"], owed["note"]) == ("sick", "Called at 6")
        assert _points(client) == {"Ada": (2.0, 0.0, 0.0), "Bo": (2.0, 4.0, 0.0),
                                   "Cy": (2.0, 2.0, 0.0)}
        assert _balances(client) == {"Ada": ({"weekend_call": 1}, {}),
                                     "Bo": ({}, {"weekend_call": 1}), "Cy": ({}, {})}

    def test_autofill_gives_no_extra_compensation(self, client, people, add, cover):
        """The same fill with and without the cover: identical targets and points.

        One weekend call each in July is level. Counting the worker would put Bo
        4 points ahead of Ada, and the fill would repay Bo a second time.
        """
        shifts = [add(day, "weekend_call", name) for day, name in (
            ("2026-07-11", "Ada"), ("2026-07-18", "Bo"), ("2026-07-25", "Cy"))]
        request = {"start": "2026-10-05", "end": "2026-10-23", "shift_type_keys": ["weeknight"]}
        before = client.post("/api/call/autofill", json=request).json()
        cover(shifts[0], "Bo")
        after = client.post("/api/call/autofill", json=request).json()
        assert after["balance"] == before["balance"]
        assert after["assignments"] == before["assignments"]
        # Oct 12 is not in the holiday table here: 15 weeknights, 5 each.
        assert [(b["history_points"], b["range_points"]) for b in after["balance"]] == [
            (2.0, 5.0)] * 3

    def test_cover_then_payback_nets_to_even(self, client, add, cover):
        """Ada, Bo and Cy have two weekend calls each: 4 points each.

        Bo covers Ada's first (worked: Ada 2, Bo 6). Ada then works Bo's
        second: worked 4 / 4 / 4 again, counted 4 / 4 / 4 all along.
        """
        plan = [("2026-09-12", "Ada"), ("2026-09-19", "Bo"), ("2026-09-26", "Cy"),
                ("2026-10-10", "Ada"), ("2026-10-24", "Bo"), ("2026-11-07", "Cy")]
        ids = {day: add(day, "weekend_call", name) for day, name in plan}
        payback = cover(ids["2026-09-12"], "Bo")["payback"]
        assert _points(client) == {"Ada": (4.0, 2.0, 0.0), "Bo": (4.0, 6.0, 0.0),
                                   "Cy": (4.0, 4.0, 0.0)}
        body = _post(client, payback, "apply", shift_id=ids["2026-10-24"])
        assert body["payback"]["status"] == "repaid" and body["payback"]["settled_at"]
        assert body["payback"]["repay_shift_id"] == ids["2026-10-24"]
        assert (body["shift"]["fellow_name"], body["shift"]["credit_fellow_name"]) == ("Ada", "Bo")
        assert _points(client) == {name: (4.0, 4.0, 0.0) for name in NAMES}
        assert _balances(client) == {name: ({}, {}) for name in NAMES}

    def test_without_a_payback_it_simply_counts_for_the_coverer(self, client, add, cover):
        body = cover(add("2026-09-16", "weeknight", "Ada"), "Bo", payback_owed=False)
        assert body["payback"] is None and body["shift"]["credit_fellow_id"] is None
        assert _points(client)["Bo"][:2] == (1.0, 1.0) and _points(client)["Ada"][:2] == (0.0, 0.0)
        assert client.get("/api/call/paybacks").json()["paybacks"] == []

    def test_a_cover_that_is_covered_again(self, client, add, cover):
        """Bo covers Ada, then Cy covers Bo: Ada owes Bo, Bo owes Cy, and the
        shift still counts for Ada."""
        shift = add("2026-09-16", "weeknight", "Ada")
        first = cover(shift, "Bo")["payback"]
        cover(shift, "Cy", status=409, payback_owed=False)
        second = cover(shift, "Cy")
        assert second["shift"]["credit_fellow_name"] == "Ada"
        assert _balances(client) == {
            "Ada": ({"weeknight": 1}, {}), "Bo": ({"weeknight": 1}, {"weeknight": 1}),
            "Cy": ({}, {"weeknight": 1})}
        # Undone in the order it happened, last first.
        _post(client, first, "undo-cover", status=409)
        body = _post(client, second["payback"], "undo-cover")
        assert (body["shift"]["fellow_name"], body["shift"]["credit_fellow_name"]) == ("Bo", "Ada")
        body = _post(client, first, "undo-cover")
        assert (body["shift"]["fellow_name"], body["shift"]["credit_fellow_name"]) == ("Ada", None)
        assert client.get("/api/call/paybacks").json()["paybacks"] == []

    def test_refused_covers_change_nothing(self, client, people, add, cover, db_session):
        shift = add("2026-09-16", "weeknight", "Ada")
        cover(shift, "Ada", status=422)
        cover("missing", "Bo", status=404)
        cover(shift, "Bo", status=422, reason="lazy")
        cover(shift, "Bo", status=422, note="MRN 12345")
        add("2026-09-16", "weeknight", "Cy")
        cover(shift, "Cy", status=409)  # already on that shift
        off = client.post("/api/time-off", json={
            "fellow_id": people["Bo"], "start_date": "2026-09-16", "end_date": "2026-09-16"}).json()
        client.post(f"/api/time-off/{off['id']}/decide", json={"decision": "approved"})
        assert "override_time_off" in cover(shift, "Bo", status=409)["detail"]
        assert client.get("/api/call/paybacks").json()["paybacks"] == []
        assert cover(shift, "Bo", override_time_off=True)["shift"]["fellow_name"] == "Bo"

    def test_warnings_for_the_coverer(self, add, cover):
        add("2026-09-15", "weeknight", "Bo")
        body = cover(add("2026-09-16", "weeknight", "Ada"), "Bo")
        assert [w["code"] for w in body["warnings"]] == ["back_to_back"]


# ── Payback ───────────────────────────────────────────
class TestPayback:
    @pytest.fixture
    def debt(self, add, cover):
        """Ada owes Bo a weekend call."""
        return cover(add("2026-09-12", "weekend_call", "Ada"), "Bo", reason="sick")["payback"]

    def test_same_shift_type_unless_overridden(self, client, add, debt):
        """Rounds on the same weekend are the same class but not the same type."""
        rounds = add("2026-10-10", "weekend_rounds", "Bo")
        call = add("2026-10-24", "weekend_call", "Bo")

        def options(**params):
            path = f"/api/call/paybacks/{debt['id']}/options"
            return [(o["shift"]["id"], o["same_type"])
                    for o in client.get(path, params=params).json()["options"]]

        assert options() == [(call, True)]
        assert options(all_types=True) == [(rounds, False), (call, True)]
        refused = _post(client, debt, "apply", status=409, shift_id=rounds)
        assert "override_shift_type" in refused["detail"]
        done = _post(client, debt, "apply", shift_id=rounds, override_shift_type=True)
        assert done["payback"]["status"] == "repaid"
        # Bo keeps the credit of the rounds: 1.5 + 2 of the untouched call.
        assert _points(client)["Bo"][0] == 3.5

    def test_options_show_what_the_debtor_would_run_into(self, client, people, add, debt):
        add("2026-10-23", "weeknight", "Ada")
        call = add("2026-10-24", "weekend_call", "Bo")
        off = client.post("/api/time-off", json={
            "fellow_id": people["Ada"], "start_date": "2026-10-24", "end_date": "2026-10-24"}).json()
        client.post(f"/api/time-off/{off['id']}/decide", json={"decision": "approved"})
        option, = client.get(f"/api/call/paybacks/{debt['id']}/options").json()["options"]
        assert option["debtor_time_off"] is True
        assert [w["code"] for w in option["warnings"]] == ["back_to_back"]
        _post(client, debt, "apply", status=409, shift_id=call)
        _post(client, debt, "apply", shift_id=call, override_time_off=True)

    def test_which_shifts_are_refused(self, client, add, cover, debt):
        _post(client, debt, "apply", status=404, shift_id="missing")
        _post(client, debt, "apply", status=409, shift_id=debt["cover_shift_id"])  # the cover
        _post(client, debt, "apply", status=409, shift_id=add("2026-10-03", "weekend_call", "Cy"))
        _post(client, debt, "apply", status=422, shift_id=add("2026-09-05", "weekend_call", "Bo"))
        assert client.get("/api/call/paybacks").json()["paybacks"][0]["status"] == "owed"

    @pytest.mark.parametrize("action,status", [("repaid", "repaid"), ("forgive", "forgiven")])
    def test_settled_without_a_shift_and_undone(self, client, debt, action, status):
        before = _points(client)
        assert _post(client, debt, action)["payback"]["status"] == status
        assert _points(client) == before  # settling never moves points
        assert _balances(client)["Ada"] == ({}, {})
        for again in ("repaid", "forgive", "undo-cover"):
            _post(client, debt, again, status=409)
        _post(client, debt, "apply", status=409, shift_id="any")
        reopened = _post(client, debt, "undo")["payback"]
        assert (reopened["status"], reopened["settled_at"]) == ("owed", None)
        _post(client, debt, "undo", status=409)

    def test_undoing_a_payback_returns_the_shift(self, client, add, debt):
        shift = add("2026-10-24", "weekend_call", "Bo")
        before = _points(client)
        _post(client, debt, "apply", shift_id=shift)
        body = _post(client, debt, "undo")
        assert (body["shift"]["fellow_name"], body["shift"]["credit_fellow_id"]) == ("Bo", None)
        assert body["payback"]["repay_shift_id"] is None
        assert _points(client) == before and _balances(client)["Ada"] == ({"weekend_call": 1}, {})

    def test_undo_is_refused_once_the_shift_moved_on(self, client, add, cover, debt):
        shift = add("2026-10-24", "weekend_call", "Bo")
        _post(client, debt, "apply", shift_id=shift)
        later = cover(shift, "Cy")  # Ada calls out of the payback; Cy steps in
        assert later["shift"]["credit_fellow_name"] == "Bo"
        assert "Undo the later change first" in _post(client, debt, "undo", status=409)["detail"]
        _post(client, later["payback"], "undo-cover")
        assert _post(client, debt, "undo")["shift"]["fellow_name"] == "Bo"

    def test_balances_are_per_shift_type_and_survive_a_rename(self, client, add, cover, debt):
        cover(add("2026-09-16", "weeknight", "Ada"), "Bo")
        cover(add("2026-09-22", "weeknight", "Ada"), "Cy")
        cover(add("2026-09-30", "weeknight", "Bo"), "Ada")
        type_id = debt["shift_type_id"]
        client.put(f"/api/call/shift-types/{type_id}", json={"key": "big_call"})
        assert _balances(client) == {
            "Ada": ({"big_call": 1, "weeknight": 2}, {"weeknight": 1}),
            "Bo": ({"weeknight": 1}, {"big_call": 1, "weeknight": 1}),
            "Cy": ({}, {"weeknight": 1})}
        row = client.get("/api/call/paybacks").json()["balances"][0]
        assert (row["owes_total"], row["is_owed_total"]) == (3, 1)


# ── Guards ────────────────────────────────────────────
class TestTiedShifts:
    def test_edits_and_swaps_go_through_the_ledger(self, client, people, add, cover):
        """Moving a cover by hand would leave credit and debt with the wrong people."""
        shift = add("2026-09-16", "weeknight", "Ada")
        swap = client.post("/api/swaps", json={
            "shift_id": shift, "to_fellow_id": people["Cy"]}).json()
        cover(shift, "Bo")
        path = f"/api/call/shifts/{shift}"
        for change in ({"fellow_id": people["Cy"]}, {"date": "2026-09-17"}):
            assert client.put(path, json=change).status_code == 409
        assert client.put(path, json={"note": "ok", "fellow_id": people["Bo"]}).status_code == 200
        assert client.post(f"/api/swaps/{swap['id']}/decide",
                           json={"decision": "approved"}).status_code == 409
        client.post(f"/api/swaps/{swap['id']}/cancel")
        assert client.post("/api/swaps", json={
            "shift_id": shift, "to_fellow_id": people["Cy"]}).status_code == 409

    def test_a_debt_survives_deletion_of_its_shifts(self, client, add, cover):
        payback = cover(add("2026-09-16", "weeknight", "Ada"), "Bo")["payback"]
        assert client.delete(f"/api/call/shifts/{payback['cover_shift_id']}").status_code == 200
        row, = client.get("/api/call/paybacks").json()["paybacks"]
        assert row["cover_shift_id"] is None and row["status"] == "owed"
        assert (row["covered_date"], row["shift_type_name"]) == ("2026-09-16", "Weeknight")
        _post(client, payback, "undo-cover", status=409)
        repay = add("2026-10-07", "weeknight", "Bo")
        _post(client, payback, "apply", shift_id=repay)
        client.delete(f"/api/call/shifts/{repay}")  # so nothing was repaid
        row, = client.get("/api/call/paybacks").json()["paybacks"]
        assert row["status"] == "owed"


# ── Stale swaps over the ledger (spec B.6) ────────────
class TestStaleSwapsOverTheLedger:
    def test_applying_a_payback_cancels_a_pending_swap_on_the_repay_shift(
            self, client, people, add, cover):
        """The debtor takes the shift over, so a pending swap on it is stale."""
        payback = cover(add("2026-09-12", "weekend_call", "Ada"), "Bo")["payback"]
        repay = add("2026-09-20", "weekend_call", "Bo")
        swap = client.post("/api/swaps", json={
            "shift_id": repay, "to_fellow_id": people["Cy"]}).json()
        assert client.post(f"/api/call/paybacks/{payback['id']}/apply",
                           json={"shift_id": repay}).status_code == 200
        assert client.get("/api/swaps").json()["swaps"][0]["status"] == "cancelled"

    def test_the_undo_paths_cancel_pending_swaps_too(self, client, people, add, cover,
                                                     db_session):
        """Cover and apply cancel through the API; the undos are driven here
        directly, because a tied shift takes no new request by hand."""
        from crud import paybacks as crud_paybacks
        from crud import requests as crud_requests

        covered = add("2026-09-12", "weekend_call", "Ada")
        payback = cover(covered, "Bo")["payback"]
        crud_requests.create_swap_request(
            db_session, shift_id=covered, from_fellow_id=people["Bo"],
            to_fellow_id=people["Cy"])
        crud_paybacks.undo_cover(db_session, crud_paybacks.get_payback(
            db_session, payback["id"]))
        assert client.get("/api/swaps").json()["swaps"][0]["status"] == "cancelled"

        second = cover(add("2026-09-16", "weekend_call", "Ada"), "Bo")["payback"]
        repay = add("2026-09-20", "weekend_call", "Bo")
        assert client.post(f"/api/call/paybacks/{second['id']}/apply",
                           json={"shift_id": repay}).status_code == 200
        crud_requests.create_swap_request(
            db_session, shift_id=repay, from_fellow_id=people["Ada"],
            to_fellow_id=people["Cy"])
        crud_paybacks.reopen(db_session, crud_paybacks.get_payback(
            db_session, second["id"]))
        assert [s["status"] for s in client.get("/api/swaps").json()["swaps"]] == \
            ["cancelled", "cancelled"]


class TestAccess:
    def test_reason_and_note_are_for_the_chief(self, client, fellow_client, add, cover):
        payback = cover(add("2026-09-16", "weeknight", "Ada"), "Bo",
                        reason="sick", note="Private detail")["payback"]
        seen = fellow_client.get("/api/call/paybacks")
        row, = seen.json()["paybacks"]
        assert (row["reason"], row["note"]) == (None, None)
        assert row["debtor_name"] == "Ada" and seen.json()["balances"][0]["owes_total"] == 1
        for path in ("/api/call/paybacks", "/api/call/shifts", "/api/call/tally", "/api/dashboard",
                     "/api/call/export.csv", "/api/fellows"):
            text = fellow_client.get(path).text
            assert "Private detail" not in text and "sick" not in text, path
        assert client.get("/api/call/paybacks").json()["paybacks"][0]["reason"] == "sick"
        assert fellow_client.get(
            f"/api/call/paybacks/{payback['id']}/options").status_code == 403

    def test_filters(self, client, people, add, cover):
        cover(add("2026-09-16", "weeknight", "Ada"), "Bo")
        settled = cover(add("2026-09-22", "weeknight", "Cy"), "Bo")["payback"]
        _post(client, settled, "forgive")

        def count(**params):
            return len(client.get("/api/call/paybacks", params=params).json()["paybacks"])

        assert (count(), count(status="owed"), count(fellow_id=people["Cy"])) == (2, 1, 1)
        assert client.get("/api/call/paybacks", params={"status": "x"}).status_code == 422
        # Balances ignore the filter: they are always all open debts.
        assert client.get("/api/call/paybacks", params={"status": "forgiven"}
                          ).json()["balances"][0]["owes_total"] == 1

    def test_every_step_is_audited(self, client, add, cover):
        payback = cover(add("2026-09-16", "weeknight", "Ada"), "Bo")["payback"]
        _post(client, payback, "forgive")
        _post(client, payback, "undo")
        _post(client, payback, "undo-cover")

        def actions(entity):
            rows = client.get("/api/audit", params={"entity": entity}).json()["entries"]
            return [r["action"] for r in rows][::-1]

        assert actions("payback") == ["create", "update", "update", "delete"]
        assert actions("call_shift") == ["create", "update", "update"]
