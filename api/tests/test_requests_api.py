"""Phase 5a: time-off and swap-request endpoints, and their call wiring.

The db_session fixture wipes every table between tests; shift types are
re-seeded per test through the ``call_db`` fixture. Dates follow the real
2026 calendar (2026-09-08 is a Tuesday; 2026-09-05/06 are Sat/Sun).
"""

from datetime import date

import pytest

from crud import call as crud_call
from crud import fellows as crud_fellows
from models import CallShift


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


def _create_shift(client, people, day, key, fellow, type_ids):
    return client.post(
        "/api/call/shifts",
        json={"date": day.isoformat(), "shift_type_id": type_ids[key],
              "fellow_id": people[fellow]},
    )


def _create_time_off(client, people, fellow, start, end, **extra):
    body = {"fellow_id": people[fellow], "start_date": start.isoformat(),
            "end_date": end.isoformat(), **extra}
    return client.post("/api/time-off", json=body)


# ── Time off ──────────────────────────────────────────
class TestTimeOff:
    def test_create_list_and_filter(self, client, people):
        response = _create_time_off(client, people, "Ada", date(2026, 9, 7),
                                    date(2026, 9, 9), kind="vacation",
                                    note="Family trip")
        assert response.status_code == 201, response.text
        row = response.json()
        assert row["status"] == "pending" and row["kind"] == "vacation"
        assert row["fellow_name"] == "Ada" and row["decided_at"] is None
        _create_time_off(client, people, "Bo", date(2026, 10, 1), date(2026, 10, 2),
                         kind="sick")

        everything = client.get("/api/time-off").json()["time_off"]
        assert {r["fellow_name"] for r in everything} == {"Ada", "Bo"}
        assert [r["fellow_name"] for r in everything] == ["Ada", "Bo"]  # by start date
        only_ada = client.get("/api/time-off", params={"fellow_id": people["Ada"]})
        assert len(only_ada.json()["time_off"]) == 1
        pending = client.get("/api/time-off", params={"status": "pending"})
        assert len(pending.json()["time_off"]) == 2

    def test_fellow_can_create_and_cancel(self, fellow_client, client, people):
        created = _create_time_off(fellow_client, people, "Ada",
                                   date(2026, 9, 7), date(2026, 9, 8))
        assert created.status_code == 201
        request_id = created.json()["id"]
        cancelled = fellow_client.post(f"/api/time-off/{request_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert cancelled.json()["decided_at"] is not None
        # The chief sees the same state.
        assert client.get("/api/time-off").json()["time_off"][0]["status"] == "cancelled"

    def test_fellow_cannot_decide(self, fellow_client, client, people):
        created = _create_time_off(fellow_client, people, "Ada",
                                   date(2026, 9, 7), date(2026, 9, 8))
        response = fellow_client.post(f"/api/time-off/{created.json()['id']}/decide",
                                      json={"decision": "approved"})
        assert response.status_code == 403

    def test_validation(self, client, people):
        bad = [
            ({"start_date": "2026-09-09", "end_date": "2026-09-07"}, 422),
            ({"start_date": "2026-09-07", "end_date": "2027-09-08"}, 422),  # > 366 days
            ({"start_date": "2026-09-07", "end_date": "2026-09-08", "kind": "party"}, 422),
            ({"start_date": "2026-09-07", "end_date": "2026-09-08",
              "note": "call 555-123-4567"}, 422),  # strict PHI tier
        ]
        for extra, status in bad:
            body = {"fellow_id": people["Ada"], **extra}
            assert client.post("/api/time-off", json=body).status_code == status, extra
        # Exactly 366 days is fine; unknown people are refused.
        long_ok = client.post("/api/time-off", json={
            "fellow_id": people["Ada"], "start_date": "2026-01-01",
            "end_date": "2026-12-31"})
        assert long_ok.status_code == 201
        assert client.post("/api/time-off", json={
            "fellow_id": "nope", "start_date": "2026-09-07",
            "end_date": "2026-09-08"}).status_code == 404

    def test_inactive_fellow_refused(self, client, call_db, people):
        sleeping = crud_fellows.create_fellow(call_db, "Sleeping", active=False)
        response = client.post("/api/time-off", json={
            "fellow_id": str(sleeping.id), "start_date": "2026-09-07",
            "end_date": "2026-09-08"})
        assert response.status_code == 422

    def test_decide_approval_lists_conflicts(self, client, people, type_ids):
        _create_shift(client, people, date(2026, 9, 8), "weeknight", "Ada", type_ids)
        _create_shift(client, people, date(2026, 9, 8), "weekend_call", "Bo", type_ids)
        _create_shift(client, people, date(2026, 9, 10), "weeknight", "Ada", type_ids)
        created = _create_time_off(client, people, "Ada", date(2026, 9, 7),
                                   date(2026, 9, 9))
        decided = client.post(f"/api/time-off/{created.json()['id']}/decide",
                              json={"decision": "approved"})
        assert decided.status_code == 200
        body = decided.json()
        assert body["request"]["status"] == "approved"
        assert body["request"]["decided_at"] is not None
        # Only Ada's shifts inside the window; Bo's and the later one are not.
        assert [(s["fellow_name"], s["date"]) for s in body["conflicts"]] == \
            [("Ada", "2026-09-08")]

    def test_decide_denied_has_no_conflicts(self, client, people, type_ids):
        _create_shift(client, people, date(2026, 9, 8), "weeknight", "Ada", type_ids)
        created = _create_time_off(client, people, "Ada", date(2026, 9, 7),
                                   date(2026, 9, 9))
        decided = client.post(f"/api/time-off/{created.json()['id']}/decide",
                              json={"decision": "denied"})
        assert decided.json()["request"]["status"] == "denied"
        assert decided.json()["conflicts"] == []

    def test_deciding_a_done_request_is_409_and_chief_can_withdraw(self, client, people):
        created = _create_time_off(client, people, "Ada", date(2026, 9, 7),
                                   date(2026, 9, 8))
        request_id = created.json()["id"]
        assert client.post(f"/api/time-off/{request_id}/decide",
                           json={"decision": "approved"}).status_code == 200
        again = client.post(f"/api/time-off/{request_id}/decide",
                            json={"decision": "denied"})
        assert again.status_code == 409
        # The chief may withdraw the approval — once.
        withdrawn = client.post(f"/api/time-off/{request_id}/cancel")
        assert withdrawn.status_code == 200
        assert withdrawn.json()["status"] == "cancelled"
        assert withdrawn.json()["decided_at"] is not None
        assert client.post(f"/api/time-off/{request_id}/cancel").status_code == 409

    def test_fellow_cannot_withdraw_an_approved_request(self, fellow_client, client, people):
        created = _create_time_off(fellow_client, people, "Ada",
                                   date(2026, 9, 7), date(2026, 9, 8))
        request_id = created.json()["id"]
        assert client.post(f"/api/time-off/{request_id}/decide",
                           json={"decision": "approved"}).status_code == 200
        refused = fellow_client.post(f"/api/time-off/{request_id}/cancel")
        assert refused.status_code == 403
        # The approval stands until the chief withdraws it.
        assert client.get("/api/time-off").json()["time_off"][0]["status"] == "approved"

    def test_withdrawn_days_stop_counting_as_unavailable(self, client, people, type_ids):
        """Tally and apply both follow the withdrawal."""
        _create_shift(client, people, date(2026, 9, 8), "weeknight", "Ada", type_ids)
        created = _create_time_off(client, people, "Ada", date(2026, 9, 7),
                                   date(2026, 9, 9))
        request_id = created.json()["id"]
        client.post(f"/api/time-off/{request_id}/decide", json={"decision": "approved"})
        span = {"start": "2026-09-01", "end": "2026-09-30"}

        def ada_warnings():
            body = client.get("/api/call/tally", params=span).json()
            ada = next(r for r in body["fellows"] if r["name"] == "Ada")
            return {w["code"] for w in ada["warnings"]}

        # The shift sits inside the approved days: warned, and apply refuses.
        assert "time_off" in ada_warnings()
        assignment = {"date": "2026-09-09", "shift_type_key": "weeknight",
                      "fellow_id": people["Ada"]}
        assert client.post("/api/call/autofill/apply",
                           json={"assignments": [assignment]}).status_code == 422
        # Withdraw: the warning clears and the day is bookable for Ada again.
        assert client.post(f"/api/time-off/{request_id}/cancel").status_code == 200
        assert "time_off" not in ada_warnings()
        assert client.post("/api/call/autofill/apply",
                           json={"assignments": [assignment]}).status_code == 200

    def test_cancel_unknown_is_404_and_bad_decision_422(self, client, people):
        assert client.post("/api/time-off/nope/decide",
                           json={"decision": "approved"}).status_code == 404
        assert client.post("/api/time-off/nope/cancel").status_code == 404
        created = _create_time_off(client, people, "Ada", date(2026, 9, 7),
                                   date(2026, 9, 8))
        assert client.post(f"/api/time-off/{created.json()['id']}/decide",
                           json={"decision": "maybe"}).status_code == 422

    def test_writes_are_audited(self, client, people):
        created = _create_time_off(client, people, "Ada", date(2026, 9, 7),
                                   date(2026, 9, 8))
        request_id = created.json()["id"]
        client.post(f"/api/time-off/{request_id}/decide", json={"decision": "approved"})
        entries = client.get("/api/audit", params={"entity": "time_off"}).json()["entries"]
        assert {(e["action"], e["entity_id"]) for e in entries} == {
            ("create", request_id), ("update", request_id)}
        assert all(e["actor_role"] == "chief" for e in entries)


# ── Time off feeding the call scheduler ───────────────
class TestTimeOffFeedsScheduling:
    def test_approved_days_warn_in_tally(self, client, people, type_ids):
        _create_shift(client, people, date(2026, 9, 8), "weeknight", "Ada", type_ids)
        created = _create_time_off(client, people, "Ada", date(2026, 9, 8),
                                   date(2026, 9, 8))
        client.post(f"/api/time-off/{created.json()['id']}/decide",
                    json={"decision": "approved"})
        ada = next(f for f in client.get(
            "/api/call/tally", params={"start": "2026-09-07", "end": "2026-09-09"}
        ).json()["fellows"] if f["name"] == "Ada")
        assert {"code": "time_off", "dates": ["2026-09-08"]} in [
            {"code": w["code"], "dates": w["dates"]} for w in ada["warnings"]]

    def test_pending_days_do_not_warn(self, client, people, type_ids):
        _create_shift(client, people, date(2026, 9, 8), "weeknight", "Ada", type_ids)
        _create_time_off(client, people, "Ada", date(2026, 9, 8), date(2026, 9, 8))
        ada = next(f for f in client.get(
            "/api/call/tally", params={"start": "2026-09-07", "end": "2026-09-09"}
        ).json()["fellows"] if f["name"] == "Ada")
        assert all(w["code"] != "time_off" for w in ada["warnings"])

    def test_autofill_avoids_and_apply_refuses(self, client, people):
        created = _create_time_off(client, people, "Ada", date(2026, 9, 8),
                                   date(2026, 9, 8))
        client.post(f"/api/time-off/{created.json()['id']}/decide",
                    json={"decision": "approved"})
        proposal = client.post("/api/call/autofill", json={
            "start": "2026-09-08", "end": "2026-09-08"}).json()
        assert [a["fellow_id"] for a in proposal["assignments"]] == [people["Bo"]]
        refused = client.post("/api/call/autofill/apply", json={"assignments": [{
            "date": "2026-09-08", "shift_type_key": "weeknight",
            "fellow_id": people["Ada"]}]})
        assert refused.status_code == 422
        assert "time off" in refused.json()["detail"]


# ── Swap requests ─────────────────────────────────────
class TestSwaps:
    def test_create_by_chief_and_fellow_and_list(self, fellow_client, client,
                                                 people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = fellow_client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"],
            "note": "Clinic that day"})
        assert created.status_code == 201, created.text
        row = created.json()
        assert row["status"] == "pending"
        assert row["from_fellow_name"] == "Ada" and row["to_fellow_name"] == "Bo"
        assert row["shift_date"] == "2026-09-08" and row["shift_type_key"] == "weeknight"
        listed = client.get("/api/swaps").json()["swaps"]
        assert [s["id"] for s in listed] == [row["id"]]
        assert len(client.get("/api/swaps", params={"shift_id": shift["id"]})
                   .json()["swaps"]) == 1
        assert client.get("/api/swaps", params={"status": "approved"}
                          ).json()["swaps"] == []

    def test_create_validation(self, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        # Unknown shift.
        assert client.post("/api/swaps", json={
            "shift_id": "nope", "to_fellow_id": people["Bo"]}).status_code == 404
        # Unknown / inactive target.
        assert client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": "nope"}).status_code == 404
        # Target already holds the shift.
        same = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Ada"]})
        assert same.status_code == 422
        # One pending swap per shift.
        assert client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]}).status_code == 201
        second = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Cy"]})
        assert second.status_code == 409
        # PHI note refused.
        other = _create_shift(client, people, date(2026, 9, 9), "weeknight",
                              "Bo", type_ids).json()
        phi = client.post("/api/swaps", json={
            "shift_id": other["id"], "to_fellow_id": people["Cy"],
            "note": "pt Smith is fine"})
        assert phi.status_code == 422

    def test_inactive_target_refused(self, client, call_db, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        sleeping = crud_fellows.create_fellow(call_db, "Sleeping", active=False)
        assert client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": str(sleeping.id)}
        ).status_code == 422

    def test_fellow_cannot_decide(self, fellow_client, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = fellow_client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        response = fellow_client.post(f"/api/swaps/{created.json()['id']}/decide",
                                      json={"decision": "approved"})
        assert response.status_code == 403

    def test_approval_reassigns_the_shift(self, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        decided = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "approved"})
        assert decided.status_code == 200
        assert decided.json()["status"] == "approved"
        shifts = client.get("/api/call/shifts", params={
            "start": "2026-09-08", "end": "2026-09-08"}).json()["shifts"]
        assert [(s["fellow_name"], s["shift_type_key"]) for s in shifts] == \
            [("Bo", "weeknight")]

    def test_approval_rejects_a_shift_that_moved_on(self, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        # The chief moves the shift to Cy in the meantime: the pending swap is
        # stale, so the edit cancels and audits it (spec B.6).
        assert client.put(f"/api/call/shifts/{shift['id']}",
                          json={"fellow_id": people["Cy"]}).status_code == 200
        assert client.get("/api/swaps").json()["swaps"][0]["status"] == "cancelled"
        decided = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "approved"})
        assert decided.status_code == 409
        assert "no longer pending" in decided.json()["detail"]

    def test_the_stale_409_still_fires_when_the_row_moved_underneath(
            self, client, call_db, people, type_ids):
        """Every app path cancels now; the decide-time revalidation is the
        last line of defence for a shift that moved outside them."""
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]}).json()
        row = call_db.query(CallShift).filter(CallShift.id == shift["id"]).one()
        row.fellow_id = people["Cy"]
        call_db.commit()
        decided = client.post(f"/api/swaps/{created['id']}/decide",
                              json={"decision": "approved"})
        assert decided.status_code == 409
        assert "someone else" in decided.json()["detail"]

    def test_approval_rejects_an_inactive_target(self, client, call_db, people,
                                                type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        # Bo is deactivated after the request was made.
        crud_fellows.update_fellow(call_db, crud_fellows.get_fellow_by_id(
            call_db, people["Bo"]), active=False)
        decided = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "approved"})
        assert decided.status_code == 409
        assert "active fellow" in decided.json()["detail"]

    def test_approval_rejects_a_target_already_on_that_shift(self, client, people,
                                                             type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        # Bo picks up the same weeknight on the same day by hand.
        _create_shift(client, people, date(2026, 9, 8), "weeknight", "Bo", type_ids)
        decided = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "approved"})
        assert decided.status_code == 409
        assert "already has this shift" in decided.json()["detail"]

    def test_approval_and_time_off_override(self, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        off = _create_time_off(client, people, "Bo", date(2026, 9, 8),
                               date(2026, 9, 8))
        client.post(f"/api/time-off/{off.json()['id']}/decide",
                    json={"decision": "approved"})
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        refused = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "approved"})
        assert refused.status_code == 409
        assert "time off" in refused.json()["detail"]
        overridden = client.post(f"/api/swaps/{created.json()['id']}/decide",
                                 json={"decision": "approved",
                                       "override_time_off": True})
        assert overridden.status_code == 200

    def test_denial_leaves_the_shift_alone(self, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        decided = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "denied"})
        assert decided.json()["status"] == "denied"
        assert decided.json()["decided_at"] is not None
        shifts = client.get("/api/call/shifts").json()["shifts"]
        assert [(s["fellow_name"], s["date"]) for s in shifts] == [("Ada", "2026-09-08")]

    def test_deciding_or_cancelling_a_done_request_is_409(self, client, people,
                                                          type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        request_id = created.json()["id"]
        assert client.post(f"/api/swaps/{request_id}/decide",
                           json={"decision": "denied"}).status_code == 200
        assert client.post(f"/api/swaps/{request_id}/decide",
                           json={"decision": "approved"}).status_code == 409
        assert client.post(f"/api/swaps/{request_id}/cancel").status_code == 409

    def test_cancel_by_fellow(self, fellow_client, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = fellow_client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        cancelled = fellow_client.post(f"/api/swaps/{created.json()['id']}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        # The shift is free for a new request once the old one is gone.
        again = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        assert again.status_code == 201

    def test_unknown_request_is_404(self, client):
        assert client.post("/api/swaps/nope/decide",
                           json={"decision": "approved"}).status_code == 404
        assert client.post("/api/swaps/nope/cancel").status_code == 404

    def test_writes_are_audited(self, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        request_id = created.json()["id"]
        client.post(f"/api/swaps/{request_id}/decide", json={"decision": "approved"})
        entries = client.get("/api/audit",
                             params={"entity": "swap_request"}).json()["entries"]
        assert {(e["action"], e["entity_id"]) for e in entries} == {
            ("create", request_id), ("update", request_id)}
        # The reassignment is audited on the shift too.
        shift_entries = client.get("/api/audit", params={"entity": "call_shift"}
                                   ).json()["entries"]
        assert any(e["entity_id"] == shift["id"] and e["action"] == "update"
                   for e in shift_entries)


# ── Swap preview (chief-only scheduling checks) ──────
class TestSwapPreview:
    def _request_for(self, client, people, type_ids, day, to_fellow="Bo"):
        shift = _create_shift(client, people, day, "weeknight", "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people[to_fellow]})
        return created.json()["id"]

    def test_preview_reports_new_warnings(self, client, people, type_ids):
        # Bo works Mon Sep 7; the swap brings Tue Sep 8 -> back-to-back.
        _create_shift(client, people, date(2026, 9, 7), "weeknight", "Bo", type_ids)
        request_id = self._request_for(client, people, type_ids, date(2026, 9, 8))
        body = client.get(f"/api/swaps/{request_id}/preview").json()
        assert body["request_id"] == request_id
        assert body["fellow_name"] == "Bo" and body["shift_date"] == "2026-09-08"
        assert body["warnings"] == [{
            "code": "back_to_back", "message": "Worked consecutive days",
            "dates": ["2026-09-07", "2026-09-08"]}]
        assert "ACGME" in body["note"] and "not" in body["note"]

    def test_preview_is_quiet_when_nothing_is_new(self, client, people, type_ids):
        # Bo's Sep 1-2 back-to-back already stands; the swap onto an isolated
        # Sep 24 adds nothing.
        _create_shift(client, people, date(2026, 9, 1), "weeknight", "Bo", type_ids)
        _create_shift(client, people, date(2026, 9, 2), "weeknight", "Bo", type_ids)
        request_id = self._request_for(client, people, type_ids, date(2026, 9, 24))
        assert client.get(f"/api/swaps/{request_id}/preview").json()["warnings"] == []

    def test_preview_sees_across_the_jun_30_jul_1_boundary(self, client, people, type_ids):
        _create_shift(client, people, date(2026, 6, 30), "weeknight", "Bo", type_ids)
        request_id = self._request_for(client, people, type_ids, date(2026, 7, 1))
        body = client.get(f"/api/swaps/{request_id}/preview").json()
        assert [w["code"] for w in body["warnings"]] == ["back_to_back"]
        assert body["warnings"][0]["dates"] == ["2026-06-30", "2026-07-01"]

    def test_preview_is_chief_only_and_unknown_is_404(self, fellow_client, client,
                                                       people, type_ids):
        request_id = self._request_for(client, people, type_ids, date(2026, 9, 8))
        url = f"/api/swaps/{request_id}/preview"
        assert fellow_client.get(url).status_code == 403
        assert client.get("/api/swaps/nope/preview").status_code == 404


# ── Deletions never dangle ────────────────────────────
class TestDeletions:
    def test_deleting_a_shift_takes_its_swaps(self, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        assert client.delete(f"/api/call/shifts/{shift['id']}").status_code == 200
        assert client.get("/api/swaps").json()["swaps"] == []
        # The shift row is gone and nothing 500s on read.
        assert client.get("/api/call/shifts").json()["shifts"] == []

    def test_a_person_with_requests_cannot_be_deleted(self, client, people, type_ids):
        _create_time_off(client, people, "Ada", date(2026, 9, 7), date(2026, 9, 9))
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]})
        refused = client.delete(f"/api/fellows/{people['Ada']}")
        assert refused.status_code == 409
        assert "call shifts, swap requests and time off" in refused.json()["detail"]
        # Bo only appears as the receiver of a swap; that counts too.
        assert client.delete(f"/api/fellows/{people['Bo']}").status_code == 409
        assert len(client.get("/api/time-off").json()["time_off"]) == 1
        assert len(client.get("/api/swaps").json()["swaps"]) == 1
        assert len(client.get("/api/call/shifts").json()["shifts"]) == 1


# ── Stale swaps (spec B.6) ────────────────────────────
class TestStaleSwaps:
    """Any path that reassigns or deletes a shift cancels its pending swap."""

    def _shift_with_swap(self, client, people, type_ids, to_fellow="Bo"):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people[to_fellow]}).json()
        return shift, created

    def test_a_note_edit_keeps_the_swap(self, client, people, type_ids):
        shift, created = self._shift_with_swap(client, people, type_ids)
        assert client.put(f"/api/call/shifts/{shift['id']}",
                          json={"note": "still Ada"}).status_code == 200
        assert client.get("/api/swaps").json()["swaps"][0]["status"] == "pending"

    def test_delete_cancels_and_audits_before_the_cascade(self, client, people,
                                                           type_ids):
        shift, created = self._shift_with_swap(client, people, type_ids)
        assert client.delete(f"/api/call/shifts/{shift['id']}").status_code == 200
        assert client.get("/api/swaps").json()["swaps"] == []
        entries = client.get("/api/audit", params={
            "entity": "swap_request", "entity_id": created["id"]}).json()["entries"]
        assert [(e["action"], e["after"]["status"]) for e in entries] == \
            [("update", "cancelled"), ("create", "pending")]

    def test_cover_cancels_the_pending_swap(self, client, people, type_ids):
        shift, created = self._shift_with_swap(client, people, type_ids)
        covered = client.post(f"/api/call/shifts/{shift['id']}/cover",
                              json={"coverer_fellow_id": people["Bo"]})
        assert covered.status_code == 200, covered.text
        assert client.get("/api/swaps").json()["swaps"][0]["status"] == "cancelled"
        # The cancelled swap can no longer be approved, and the now-tied shift
        # takes no new request.
        assert client.post(f"/api/swaps/{created['id']}/decide",
                           json={"decision": "approved"}).status_code == 409
        assert client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Cy"]}).status_code == 409


# ── Give-away requests (spec B.7) ─────────────────────
class TestGiveAway:
    def _give_away(self, creator, client, people, type_ids, day=date(2026, 9, 8)):
        shift = _create_shift(client, people, day, "weeknight", "Ada", type_ids).json()
        created = creator.post("/api/swaps", json={
            "shift_id": shift["id"], "note": "Free that day"})
        return shift, created

    def test_fellow_creates_without_a_receiver(self, fellow_client, client, people,
                                               type_ids):
        shift, created = self._give_away(fellow_client, client, people, type_ids)
        assert created.status_code == 201, created.text
        row = created.json()
        assert row["status"] == "pending" and row["from_fellow_name"] == "Ada"
        assert row["to_fellow_id"] is None and row["to_fellow_name"] is None
        listed = client.get("/api/swaps").json()["swaps"]
        assert [s["id"] for s in listed] == [row["id"]]
        # Still one pending request per shift.
        assert client.post("/api/swaps", json={"shift_id": shift["id"]}).status_code == 409

    def test_chief_approves_with_a_receiver(self, client, people, type_ids):
        shift, created = self._give_away(client, client, people, type_ids)
        decided = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "approved",
                                    "to_fellow_id": people["Bo"]})
        assert decided.status_code == 200, decided.text
        assert decided.json()["status"] == "approved"
        assert decided.json()["to_fellow_name"] == "Bo"
        shifts = client.get("/api/call/shifts", params={
            "start": "2026-09-08", "end": "2026-09-08"}).json()["shifts"]
        assert [(s["fellow_name"], s["shift_type_key"]) for s in shifts] == \
            [("Bo", "weeknight")]

    def test_approving_needs_a_receiver(self, client, people, type_ids):
        shift, created = self._give_away(client, client, people, type_ids)
        refused = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "approved"})
        assert refused.status_code == 422
        assert "receiver" in refused.json()["detail"]

    def test_receiver_validation_matches_a_normal_swap(self, client, call_db, people,
                                                       type_ids):
        shift, created = self._give_away(client, client, people, type_ids)
        url = f"/api/swaps/{created.json()['id']}/decide"
        unknown = client.post(url, json={
            "decision": "approved", "to_fellow_id": "nope"})
        assert unknown.status_code == 404
        sleeping = crud_fellows.create_fellow(call_db, "Sleeping", active=False)
        inactive = client.post(url, json={
            "decision": "approved", "to_fellow_id": str(sleeping.id)})
        assert inactive.status_code == 422
        # Bo picks up the same weeknight by hand in the meantime.
        _create_shift(client, people, date(2026, 9, 8), "weeknight", "Bo", type_ids)
        clash = client.post(url, json={
            "decision": "approved", "to_fellow_id": people["Bo"]})
        assert clash.status_code == 409
        assert "already has this shift" in clash.json()["detail"]

    def test_time_off_override(self, client, people, type_ids):
        shift, created = self._give_away(client, client, people, type_ids)
        off = _create_time_off(client, people, "Bo", date(2026, 9, 8), date(2026, 9, 8))
        client.post(f"/api/time-off/{off.json()['id']}/decide",
                    json={"decision": "approved"})
        url = f"/api/swaps/{created.json()['id']}/decide"
        body = {"decision": "approved", "to_fellow_id": people["Bo"]}
        refused = client.post(url, json=body)
        assert refused.status_code == 409
        assert "time off" in refused.json()["detail"]
        overridden = client.post(url, json={**body, "override_time_off": True})
        assert overridden.status_code == 200

    def test_a_tied_shift_cannot_be_given_away(self, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        assert client.post(f"/api/call/shifts/{shift['id']}/cover",
                           json={"coverer_fellow_id": people["Bo"]}).status_code == 200
        assert client.post("/api/swaps", json={"shift_id": shift["id"]}).status_code == 409

    def test_create_payback_makes_the_giver_owe_the_receiver(self, client, people,
                                                              type_ids):
        shift, created = self._give_away(client, client, people, type_ids)
        decided = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "approved",
                                    "to_fellow_id": people["Bo"],
                                    "create_payback": True})
        assert decided.status_code == 200, decided.text
        row, = client.get("/api/call/paybacks").json()["paybacks"]
        assert (row["debtor_name"], row["creditor_name"], row["status"]) == \
            ("Ada", "Bo", "owed")
        assert (row["covered_date"], row["shift_type_key"]) == \
            ("2026-09-08", "weeknight")
        assert row["cover_shift_id"] == shift["id"] and row["repay_shift_id"] is None
        # The debt ties the shift: it cannot be swapped again while owed.
        assert client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Cy"]}).status_code == 409

    def test_no_payback_by_default(self, client, people, type_ids):
        shift, created = self._give_away(client, client, people, type_ids)
        decided = client.post(f"/api/swaps/{created.json()['id']}/decide",
                              json={"decision": "approved",
                                    "to_fellow_id": people["Bo"]})
        assert decided.status_code == 200
        assert client.get("/api/call/paybacks").json()["paybacks"] == []
        # Untied: the shift still takes a normal request.
        assert client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Cy"]}).status_code == 201

    def test_normal_swaps_never_create_a_payback(self, client, people, type_ids):
        shift = _create_shift(client, people, date(2026, 9, 8), "weeknight",
                              "Ada", type_ids).json()
        created = client.post("/api/swaps", json={
            "shift_id": shift["id"], "to_fellow_id": people["Bo"]}).json()
        refused = client.post(f"/api/swaps/{created['id']}/decide",
                              json={"decision": "approved", "create_payback": True})
        assert refused.status_code == 422
        assert "give-away" in refused.json()["detail"]

    def test_a_giveaway_can_be_cancelled(self, fellow_client, client, people, type_ids):
        shift, created = self._give_away(fellow_client, client, people, type_ids)
        cancelled = fellow_client.post(f"/api/swaps/{created.json()['id']}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert cancelled.json()["to_fellow_id"] is None

    def test_preview_needs_a_receiver_and_warns_like_a_normal_swap(
            self, client, people, type_ids):
        # Bo works Mon Sep 7; previewing Bo for Tue Sep 8 is back-to-back.
        _create_shift(client, people, date(2026, 9, 7), "weeknight", "Bo", type_ids)
        shift, created = self._give_away(client, client, people, type_ids)
        url = f"/api/swaps/{created.json()['id']}/preview"
        assert client.get(url).status_code == 422
        body = client.get(url, params={"to_fellow_id": people["Bo"]}).json()
        assert body["fellow_name"] == "Bo" and body["shift_date"] == "2026-09-08"
        assert [w["code"] for w in body["warnings"]] == ["back_to_back"]