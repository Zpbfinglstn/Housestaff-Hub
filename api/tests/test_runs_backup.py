"""Auto-fill run history with undo (spec B.8) and the weekly backup person (B.9).

2026-09-07 is a Monday; the autofill fixtures pin the router clock to it so the
proposal/apply range is stable. Backup weeks are Monday-start and unique.
"""

from datetime import date, timedelta

import pytest

from crud import call as crud_call
from crud import fellows as crud_fellows
from crud import rotations as crud_rotations
from services import clock
from services.rotation_parser import parse_rotation_csv

TODAY = date(2026, 9, 7)  # Monday


@pytest.fixture
def call_db(db_session):
    crud_call.seed_shift_types(db_session)
    return db_session


@pytest.fixture
def people(call_db):
    names = ["Ada", "Bo", "Cy", "Dee", "Ed", "Fay"]
    return {name: str(crud_fellows.create_fellow(call_db, name).id) for name in names}


@pytest.fixture
def type_ids(call_db):
    return {row.key: str(row.id) for row in crud_call.list_shift_types(call_db)}


def _pin_today(monkeypatch):
    monkeypatch.setattr(clock, "today", lambda: date(2026, 9, 7))


def _apply(client, people, start, end, names, monkeypatch):
    """Propose and apply a weekday-only autofill over ``start``..``end``.

    Returns ``(run_id, [shift dicts])`` from the apply response.
    """
    _pin_today(monkeypatch)
    body = client.post("/api/call/autofill", json={
        "start": start, "end": end, "shift_type_keys": ["weeknight"],
        "fellow_ids": [people[n] for n in names],
    })
    assert body.status_code == 200, body.text
    applied = client.post("/api/call/autofill/apply",
                          json={"assignments": body.json()["assignments"]})
    assert applied.status_code == 200, applied.text
    data = applied.json()
    return data["run_id"], data["shifts"]


def _approve_time_off(client, fellow_id, start, end):
    created = client.post("/api/time-off", json={
        "fellow_id": fellow_id, "start_date": start, "end_date": end,
        "kind": "vacation"})
    assert created.status_code == 201, created.text
    decided = client.post(f"/api/time-off/{created.json()['id']}/decide",
                          json={"decision": "approved"})
    assert decided.status_code == 200, decided.text


# ── Auto-fill runs (spec B.8) ────────────────────────
class TestAutofillRuns:
    def test_apply_records_a_run(self, client, people, monkeypatch):
        run_id, shifts = _apply(client, people, "2026-09-08", "2026-09-10",
                                ["Ada", "Bo", "Cy"], monkeypatch)
        assert len(shifts) == 3
        runs = client.get("/api/call/autofill/runs").json()["runs"]
        assert len(runs) == 1
        run = runs[0]
        assert run["id"] == run_id
        assert run["start_date"] == "2026-09-08" and run["end_date"] == "2026-09-10"
        assert run["shift_count"] == 3
        assert run["created_at"] and run["undone_at"] is None
        # A second apply is recorded alongside the first.
        run2_id, _ = _apply(client, people, "2026-09-15", "2026-09-16",
                            ["Dee", "Ed"], monkeypatch)
        listed = client.get("/api/call/autofill/runs").json()["runs"]
        assert {r["id"] for r in listed} == {run_id, run2_id}
        assert len(listed) == 2

    def test_undo_deletes_untouched_shifts(self, client, people, monkeypatch):
        run_id, shifts = _apply(client, people, "2026-09-08", "2026-09-10",
                                ["Ada", "Bo", "Cy"], monkeypatch)
        ids = {s["id"] for s in shifts}
        undone = client.post(f"/api/call/autofill/runs/{run_id}/undo")
        assert undone.status_code == 200
        assert undone.json()["deleted"] == 3
        assert undone.json()["kept"] == []
        # The shifts are gone.
        remaining = {s["id"] for s in client.get("/api/call/shifts").json()["shifts"]}
        assert not (ids & remaining)
        # undone_at is set; a second undo is refused.
        runs = client.get("/api/call/autofill/runs").json()["runs"]
        assert runs[0]["undone_at"] is not None
        assert client.post(f"/api/call/autofill/runs/{run_id}/undo").status_code == 409

    def test_undo_keeps_changed_shifts_with_reasons(self, client, people, monkeypatch):
        # Five weekdays (Tue 08 - Mon 14) -> five weeknight shifts, one each.
        run_id, shifts = _apply(client, people, "2026-09-08", "2026-09-14",
                                ["Ada", "Bo", "Cy", "Dee", "Ed"], monkeypatch)
        assert len(shifts) == 5
        ids = [s["id"] for s in shifts]
        other = [people[n] for n in ("Ada", "Bo", "Cy", "Dee", "Ed", "Fay")]

        # ids[0]: reassigned to a fellow who does not hold it.
        holder = next(s["fellow_id"] for s in shifts if s["id"] == ids[0])
        client.put(f"/api/call/shifts/{ids[0]}",
                   json={"fellow_id": next(f for f in other if f != holder)})
        # ids[1]: moved to a free date.
        client.put(f"/api/call/shifts/{ids[1]}", json={"date": "2026-10-01"})
        # ids[2]: covered (payback owed) -> tied.
        client.post(f"/api/call/shifts/{ids[2]}/cover",
                    json={"coverer_fellow_id": people["Fay"], "payback_owed": True})
        # ids[3]: deleted by hand.
        client.delete(f"/api/call/shifts/{ids[3]}")
        # ids[4]: untouched -> deleted by undo.

        body = client.post(f"/api/call/autofill/runs/{run_id}/undo").json()
        assert body["deleted"] == 1
        assert {k["shift_id"]: k["reason"] for k in body["kept"]} == {
            ids[0]: "reassigned",
            ids[1]: "moved",
            ids[2]: "part of a cover or payback",
            ids[3]: "already deleted",
        }

    def test_undo_cancels_pending_swaps_of_deleted_shifts(self, client, people,
                                                          monkeypatch):
        run_id, shifts = _apply(client, people, "2026-09-08", "2026-09-09",
                                ["Ada", "Bo"], monkeypatch)
        swap = client.post("/api/swaps", json={"shift_id": shifts[0]["id"]})
        assert swap.status_code == 201
        swap_id = swap.json()["id"]
        assert client.post(f"/api/call/autofill/runs/{run_id}/undo").status_code == 200
        # The deleted shift's swap is cancelled before the cascade removes it.
        assert client.get("/api/swaps").json()["swaps"] == []
        entries = client.get("/api/audit", params={
            "entity": "swap_request", "entity_id": swap_id}).json()["entries"]
        assert [(e["action"], e["after"]["status"]) for e in entries] == \
            [("update", "cancelled"), ("create", "pending")]

    def test_undo_unknown_run_is_404(self, client):
        assert client.post("/api/call/autofill/runs/nope/undo").status_code == 404

    def test_runs_readable_by_all_writes_chief_only(
            self, client, fellow_client, people, type_ids):
        client.post("/api/call/shifts", json={
            "date": "2026-09-08", "shift_type_id": type_ids["weeknight"],
            "fellow_id": people["Ada"]})
        # A manual shift creates no run; the run list is open to everyone.
        assert client.get("/api/call/autofill/runs").json()["runs"] == []
        assert fellow_client.get("/api/call/autofill/runs").status_code == 200
        assert fellow_client.post("/api/call/autofill/runs/x/undo").status_code == 403

    def test_run_writes_are_audited(self, client, people, monkeypatch):
        run_id, _ = _apply(client, people, "2026-09-08", "2026-09-09",
                           ["Ada", "Bo"], monkeypatch)
        client.post(f"/api/call/autofill/runs/{run_id}/undo")
        creates = client.get("/api/audit", params={
            "entity": "autofill_run", "action": "create"}).json()
        updates = client.get("/api/audit", params={
            "entity": "autofill_run", "action": "update"}).json()
        assert creates["total"] >= 1 and updates["total"] >= 1
        assert creates["entries"][0]["actor_role"] == "chief"


# ── Weekly backup person (spec B.9) ──────────────────
class TestBackupWeeks:
    def test_backup_is_off_by_default(self, client, people):
        rows = {r["key"]: r for r in client.get("/api/settings").json()["settings"]}
        assert rows["backup_enabled"]["value"] == "false"
        # Dashboard and feed omit the backup person while it is off.
        assert client.get("/api/dashboard",
                          params={"today": "2026-09-08"}).json()["backup"] is None
        token = client.post("/api/feed/token").json()["token"]
        assert "Backup" not in client.get(f"/api/feed/{token}.ics").text

    def test_chief_sets_and_clears_a_week(self, client, people):
        created = client.post("/api/call/backup-weeks", json={
            "week_start": "2026-09-07", "fellow_id": people["Ada"]})
        assert created.status_code == 201
        body = created.json()
        assert body["week_start"] == "2026-09-07" and body["week_end"] == "2026-09-13"
        assert body["fellow_name"] == "Ada"
        # A duplicate week is refused.
        assert client.post("/api/call/backup-weeks", json={
            "week_start": "2026-09-07", "fellow_id": people["Bo"]}).status_code == 409
        # Clear it, then it is gone.
        assert client.delete(f"/api/call/backup-weeks/{body['id']}").status_code == 200
        assert client.delete(f"/api/call/backup-weeks/{body['id']}").status_code == 404

    def test_week_start_must_be_a_monday(self, client, people):
        for day in ("2026-09-08", "2026-09-13"):  # Tue, Sun
            assert client.post("/api/call/backup-weeks", json={
                "week_start": day, "fellow_id": people["Ada"]}).status_code == 422

    def test_unknown_fellow_is_404(self, client):
        assert client.post("/api/call/backup-weeks", json={
            "week_start": "2026-09-07", "fellow_id": "missing"}).status_code == 404

    def test_fill_is_even_and_deterministic(self, client, people):
        weeks = ["2026-09-07", "2026-09-14", "2026-09-21", "2026-09-28"]
        filled = client.post("/api/call/backup-weeks/fill", json={
            "start": weeks[0], "end": weeks[-1]}).json()["filled"]
        assert [w["week_start"] for w in filled] == weeks
        # Fewest-first with name-order ties across the six fellows.
        assert [w["fellow_name"] for w in filled] == ["Ada", "Bo", "Cy", "Dee"]
        # Filling the same range again overwrites nothing.
        again = client.post("/api/call/backup-weeks/fill", json={
            "start": weeks[0], "end": weeks[-1]}).json()
        assert again["filled"] == [] and again["unfilled"] == []

    def test_fill_never_overwrites_an_assigned_week(self, client, people):
        client.post("/api/call/backup-weeks", json={
            "week_start": "2026-09-14", "fellow_id": people["Fay"]})
        filled = client.post("/api/call/backup-weeks/fill", json={
            "start": "2026-09-07", "end": "2026-09-21"}).json()["filled"]
        assert [w["week_start"] for w in filled] == ["2026-09-07", "2026-09-21"]
        weeks = {w["week_start"]: w["fellow_name"] for w in
                 client.get("/api/call/backup-weeks").json()["weeks"]}
        assert weeks["2026-09-14"] == "Fay"

    def test_fill_skips_approved_time_off(self, client, people):
        _approve_time_off(client, people["Ada"], "2026-09-14", "2026-09-20")
        filled = client.post("/api/call/backup-weeks/fill", json={
            "start": "2026-09-07", "end": "2026-09-18"}).json()["filled"]
        assert [w["week_start"] for w in filled] == ["2026-09-07", "2026-09-14"]
        assert filled[1]["fellow_name"] != "Ada"

    def test_fill_skips_exempt_rotation(self, client, people, call_db):
        text = "\n".join([
            "\u0100,Mon Sept 14,Tues Sept 15,Wed Sept 16,Thurs Sept 17,Fri Sept 18",
            "Ada (Away),x,x,x,x,x",
            "Bo (Wards),Read,Read,Read,Read,Read",
        ])
        crud_rotations.replace_schedule(
            call_db, parse_rotation_csv(text, today=TODAY))
        client.put("/api/call/rules", json={
            "exempt_rotations": [{"name": "Away", "exempt_weekdays": True}]})
        body = client.post("/api/call/backup-weeks/fill", json={
            "start": "2026-09-14", "end": "2026-09-14"}).json()
        assert body["filled"][0]["fellow_name"] != "Ada"
        assert body["unfilled"] == []

    def test_fill_reports_unfilled_weeks(self, client, people):
        # Every active fellow is out that week, so it cannot be filled.
        for name in ("Ada", "Bo", "Cy", "Dee", "Ed", "Fay"):
            _approve_time_off(client, people[name], "2026-09-07", "2026-09-13")
        body = client.post("/api/call/backup-weeks/fill", json={
            "start": "2026-09-07", "end": "2026-09-13"}).json()
        assert body["filled"] == []
        assert body["unfilled"] == ["2026-09-07"]

    def test_backup_is_not_a_call_point(self, client, people):
        before = client.get("/api/call/tally",
                            params={"start": "2026-09-07", "end": "2026-09-13"}).json()
        client.post("/api/call/backup-weeks", json={
            "week_start": "2026-09-07", "fellow_id": people["Ada"]})
        after = client.get("/api/call/tally",
                           params={"start": "2026-09-07", "end": "2026-09-13"}).json()
        assert before == after

    def test_readable_by_all_writes_chief_only(self, client, fellow_client, people):
        client.post("/api/call/backup-weeks", json={
            "week_start": "2026-09-07", "fellow_id": people["Ada"]})
        assert fellow_client.get("/api/call/backup-weeks").status_code == 200
        assert fellow_client.post("/api/call/backup-weeks", json={
            "week_start": "2026-09-14", "fellow_id": people["Bo"]}).status_code == 403
        assert fellow_client.delete("/api/call/backup-weeks/x").status_code == 403
        assert fellow_client.post("/api/call/backup-weeks/fill", json={
            "start": "2026-09-07", "end": "2026-09-13"}).status_code == 403

    def test_dashboard_and_feed_show_backup_only_when_enabled(self, client, people):
        monday = clock.today() - timedelta(days=clock.today().weekday())
        client.post("/api/call/backup-weeks", json={
            "week_start": monday.isoformat(), "fellow_id": people["Ada"]})
        client.put("/api/settings/backup_enabled", json={"value": True})
        midweek = (monday + timedelta(days=1)).isoformat()
        dash = client.get("/api/dashboard", params={"today": midweek}).json()
        assert dash["backup"] and dash["backup"]["fellow_name"] == "Ada"
        token = client.post("/api/feed/token").json()["token"]
        assert "Backup" in client.get(f"/api/feed/{token}.ics").text
        # Turning it off hides the backup person again.
        client.put("/api/settings/backup_enabled", json={"value": False})
        assert client.get("/api/dashboard",
                          params={"today": midweek}).json()["backup"] is None

    def test_backup_writes_are_audited(self, client, people):
        created = client.post("/api/call/backup-weeks", json={
            "week_start": "2026-09-07", "fellow_id": people["Ada"]})
        client.delete(f"/api/call/backup-weeks/{created.json()['id']}")
        for action in ("create", "delete"):
            entries = client.get("/api/audit", params={
                "entity": "backup_week", "action": action}).json()
            assert entries["total"] >= 1, action