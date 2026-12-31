"""Findings of the second independent review (security-review.md, "Round 2").

Realistic multi-step sequences whose numbers are worked out by hand. Weights:
weeknight 1, weekend call 2. The clock of the payback router is pinned to Mon
2026-09-14, so "upcoming" never depends on the day of the run.
"""

import random
import threading
from collections import Counter
from datetime import date, timedelta

import pytest

from conftest import _make_client
from crud import call as crud_call
from crud import fellows as crud_fellows
from crud import rotations as crud_rotations
from services import clock

NAMES = ("Ada", "Bo", "Cy")
YEAR = {"start": "2026-07-01", "end": "2027-06-30"}


@pytest.fixture(autouse=True)
def _pinned(monkeypatch):
    monkeypatch.setattr(clock, "today", lambda: date(2026, 9, 14))


@pytest.fixture
def people(db_session):
    crud_call.seed_shift_types(db_session)
    return {name: str(crud_fellows.create_fellow(db_session, name).id) for name in NAMES}


class Chief:
    """What the chief does, in one line each; every status is checked."""

    def __init__(self, client, people, types):
        self.client, self.people, self.types = client, people, types

    def call(self, method, path, status=200, **body):
        response = self.client.request(method, path, json=body or None)
        assert response.status_code == status, response.text
        return response.json()

    def shift(self, day, name, key="weeknight"):
        return self.call("POST", "/api/call/shifts", 201, date=day,
                         shift_type_id=self.types[key], fellow_id=self.people[name])["id"]

    def cover(self, shift, name, status=200, **more):
        return self.call("POST", f"/api/call/shifts/{shift}/cover", status,
                         coverer_fellow_id=self.people[name], **more).get("payback")

    def payback(self, debt, action, status=200, **body):
        return self.call("POST", f"/api/call/paybacks/{debt['id']}/{action}", status, **body)

    def give_away(self, shift, name, **more):
        swap = self.call("POST", "/api/swaps", 201, shift_id=shift)
        self.call("POST", f"/api/swaps/{swap['id']}/decide", decision="approved",
                  to_fellow_id=self.people[name], **more)

    def leave(self, name):
        self.call("PUT", f"/api/fellows/{self.people[name]}", active=False)

    def ledger(self):
        return self.client.get("/api/call/paybacks").json()["paybacks"]

    def points(self):
        """``{name: (counted, worked)}`` for the academic year."""
        rows = self.client.get("/api/call/tally", params=YEAR).json()["fellows"]
        return {r["name"]: (r["weighted_points"], r["worked_points"]) for r in rows}

    def debts(self):
        """Open debts as ``{(debtor, creditor): shifts}``."""
        return dict(Counter((p["debtor_name"], p["creditor_name"])
                            for p in self.ledger() if p["status"] == "owed"))

    def holder(self, shift):
        """``(who works it, whom it counts for)``."""
        row, = (s for s in self.client.get("/api/call/shifts").json()["shifts"]
                if s["id"] == shift)
        return row["fellow_name"], row["credit_fellow_name"]


@pytest.fixture
def chief(client, people, db_session):
    return Chief(client, people,
                 {row.key: str(row.id) for row in crud_call.list_shift_types(db_session)})


# ── Give-away with a payback ──────────────────────────
class TestGiveAwayWithPayback:
    def test_it_is_repaid_once_not_twice(self, chief):
        """Two weeknights each. Bo takes Ada's first and is owed one back.

        Were the points to move as well, Bo would stand at 3 and Ada at 1: the
        next auto-fill would hand Ada Bo's lead, and the payback once more.
        """
        ids = {day: chief.shift(day, name) for day, name in (
            ("2026-09-15", "Ada"), ("2026-09-17", "Bo"), ("2026-09-21", "Cy"),
            ("2026-10-06", "Ada"), ("2026-10-08", "Bo"), ("2026-10-13", "Cy"))}
        chief.give_away(ids["2026-09-15"], "Bo", create_payback=True)
        assert chief.holder(ids["2026-09-15"]) == ("Bo", "Ada")
        assert chief.points() == {"Ada": (2.0, 1.0), "Bo": (2.0, 3.0), "Cy": (2.0, 2.0)}
        debt, = chief.ledger()
        chief.payback(debt, "apply", shift_id=ids["2026-10-08"])
        assert chief.points() == {name: (2.0, 2.0) for name in NAMES}
        assert chief.debts() == {}

    def test_undone_it_is_a_plain_shift_again(self, chief):
        shift = chief.shift("2026-09-15", "Ada")
        chief.give_away(shift, "Bo", create_payback=True)
        chief.payback(chief.ledger()[0], "undo-cover")
        assert chief.holder(shift) == ("Ada", None)
        assert chief.points()["Ada"] == (1.0, 1.0) and chief.points()["Bo"] == (0.0, 0.0)

    def test_without_a_payback_the_points_move(self, chief):
        shift = chief.shift("2026-09-15", "Ada")
        chief.give_away(shift, "Bo")
        assert chief.holder(shift) == ("Bo", None)
        assert chief.points()["Bo"] == (1.0, 1.0) and chief.points()["Ada"] == (0.0, 0.0)


# ── Undo in odd orders ────────────────────────────────
class TestUndoOrder:
    def test_a_shift_covered_in_a_circle_is_undone_last_first(self, chief):
        """Bo covers Ada, Cy covers Bo, Bo steps in again. Bo works the shift, as
        he did after the first cover, but the first cover is not the last change."""
        shift = chief.shift("2026-09-16", "Ada")
        first, second, third = (chief.cover(shift, name) for name in ("Bo", "Cy", "Bo"))
        assert chief.debts() == {("Ada", "Bo"): 1, ("Bo", "Cy"): 1, ("Cy", "Bo"): 1}
        chief.payback(first, "undo-cover", 409)
        for debt in (third, second, first):
            chief.payback(debt, "undo-cover")
        assert chief.holder(shift) == ("Ada", None) and chief.ledger() == []

    def test_a_repaying_shift_covered_in_a_circle(self, chief):
        """Ada repays Bo, Bo covers that shift, Ada takes it over again."""
        debt = chief.cover(chief.shift("2026-09-08", "Ada"), "Bo")
        repay = chief.shift("2026-09-22", "Bo")
        chief.payback(debt, "apply", shift_id=repay)
        second, third = chief.cover(repay, "Bo"), chief.cover(repay, "Ada")
        assert chief.holder(repay) == ("Ada", "Bo")
        chief.payback(debt, "undo", 409)
        chief.payback(third, "undo-cover")
        chief.payback(second, "undo-cover")
        chief.payback(debt, "undo")
        assert chief.holder(repay) == ("Bo", None) and chief.debts() == {("Ada", "Bo"): 1}

    def test_a_chain_nets_out_in_any_order_of_repayment(self, chief):
        """Two each. Ada's shift goes to Bo, then Cy. Bo repays Cy before Ada
        repays Bo; everybody has then worked and counted two."""
        ids = {day: chief.shift(day, name) for day, name in (
            ("2026-09-15", "Ada"), ("2026-09-17", "Bo"), ("2026-09-21", "Cy"),
            ("2026-10-06", "Ada"), ("2026-10-08", "Bo"), ("2026-10-13", "Cy"))}
        ada_owes, bo_owes = (chief.cover(ids["2026-09-15"], name) for name in ("Bo", "Cy"))
        assert chief.points() == {"Ada": (2.0, 1.0), "Bo": (2.0, 2.0), "Cy": (2.0, 3.0)}
        chief.payback(bo_owes, "apply", shift_id=ids["2026-10-13"])
        chief.payback(ada_owes, "apply", shift_id=ids["2026-10-08"])
        assert chief.points() == {name: (2.0, 2.0) for name in NAMES}


@pytest.mark.parametrize("seed", range(6))
def test_any_sequence_keeps_the_books_balanced(chief, seed):
    """Whatever the chief clicks: worked minus counted is what a fellow is owed
    minus what they owe, plus debts closed without a shift. All weeknights, so a
    debt is a point. Taking everything back restores the first day."""
    rng = random.Random(seed)
    shifts = [chief.shift((date(2026, 9, 21) + timedelta(days=7 * week + k)).isoformat(), name)
              for week in range(4) for k, name in enumerate(NAMES)]
    client, done = chief.client, Counter()

    def check():
        gap = Counter()
        for row in chief.ledger():
            if row["repay_shift_id"] is None:
                gap[row["creditor_name"]] += 1
                gap[row["debtor_name"]] -= 1
        points = chief.points()
        assert {n: worked - counted for n, (counted, worked) in points.items()} == {
            n: gap[n] for n in NAMES}
        assert sum(c for c, _ in points.values()) == sum(w for _, w in points.values())

    for _ in range(90):
        ledger = chief.ledger()
        action = rng.choice(["cover", "cover", "apply", "apply", "repaid", "forgive", "undo",
                             "undo-cover", "delete"])
        if action == "cover":
            answer = client.post(f"/api/call/shifts/{rng.choice(shifts)}/cover", json={
                "coverer_fellow_id": chief.people[rng.choice(NAMES)]})
        elif action == "delete":
            covered = {row["cover_shift_id"] for row in ledger}
            repaying = [row["repay_shift_id"] for row in ledger
                        if row["repay_shift_id"] and row["repay_shift_id"] not in covered]
            if not repaying or len(shifts) < 10:
                continue
            shifts.remove(repaying[0])
            answer = client.delete(f"/api/call/shifts/{repaying[0]}")
        elif not ledger:
            continue
        else:
            wanted = [r for r in ledger if (r["status"] == "owed") == (action != "undo")]
            newest = max(ledger, key=lambda r: r["created_at"])
            debt, body = rng.choice([*(wanted or ledger), newest]), None
            if action == "apply":  # an offered shift, or now and then any other
                offered = [o["shift"]["id"] for o in client.get(
                    f"/api/call/paybacks/{debt['id']}/options").json().get("options", [])]
                body = {"shift_id": rng.choice(offered + shifts[:1])}
            answer = client.post(f"/api/call/paybacks/{debt['id']}/{action}", json=body)
        assert answer.status_code in (200, 409, 422), answer.text
        done[action, answer.status_code] += 1
        check()
    assert all(done[action, 200] for action in ("cover", "apply", "undo", "undo-cover")), done

    while ledger := chief.ledger():  # there is always something that can be undone
        assert any(client.post(f"/api/call/paybacks/{row['id']}/{action}").status_code == 200
                   for row in ledger for action in ("undo-cover", "undo")
                   if (row["status"] == "owed") == (action == "undo-cover")
                   and (row["cover_shift_id"] or action == "undo"))
    assert all(counted == worked for counted, worked in chief.points().values())


# ── Deletions ─────────────────────────────────────────
class TestDeletions:
    def test_a_repayment_that_is_deleted_is_owed_again(self, chief, client):
        """Ada was to repay Bo on Sep 22. That shift is deleted: nothing was repaid."""
        debt = chief.cover(chief.shift("2026-09-08", "Ada"), "Bo")
        repay = chief.shift("2026-09-22", "Bo")
        chief.payback(debt, "apply", shift_id=repay)
        chief.call("DELETE", f"/api/call/shifts/{repay}")
        assert chief.debts() == {("Ada", "Bo"): 1}
        row, = chief.ledger()
        assert (row["status"], row["settled_at"], row["repay_shift_id"]) == ("owed", None, None)
        log = client.get("/api/audit", params={"entity": "payback"}).json()["entries"]
        assert log[0]["after"]["status"] == "owed"
        chief.payback(debt, "apply", shift_id=chief.shift("2026-09-29", "Bo"))

    def test_a_person_in_the_ledger_is_deactivated_not_deleted(self, chief):
        """Deleting Bo would erase what Ada owes, what Cy is owed, and the shift."""
        shift = chief.shift("2026-09-16", "Ada")
        chief.cover(shift, "Bo")
        second = chief.cover(shift, "Cy")
        for name in NAMES:
            refused = chief.call("DELETE", f"/api/fellows/{chief.people[name]}", 409)
            assert "inactive" in refused["detail"]
        assert len(chief.ledger()) == 2 and chief.holder(shift) == ("Cy", "Ada")
        chief.payback(second, "undo-cover")
        chief.call("DELETE", f"/api/fellows/{chief.people['Cy']}")

    def test_a_person_with_shifts_is_not_deleted(self, chief):
        shift = chief.shift("2026-09-16", "Ada")
        chief.call("DELETE", f"/api/fellows/{chief.people['Ada']}", 409)
        chief.call("DELETE", f"/api/call/shifts/{shift}")
        chief.call("DELETE", f"/api/fellows/{chief.people['Ada']}")


# ── People who leave ──────────────────────────────────
class TestPeopleWhoLeave:
    def test_a_cover_nobody_will_repay_counts_for_the_coverer(self, chief):
        """Bo and Cy have one each, Bo also covered Ada. Ada leaves for good: Bo
        worked 2 and gets nothing back, so 2 must count, whether or not the debt
        is then forgiven."""
        debt = chief.cover(chief.shift("2026-09-08", "Ada"), "Bo")
        chief.shift("2026-09-10", "Bo")
        chief.shift("2026-09-15", "Cy")
        assert chief.points() == {"Ada": (1.0, 0.0), "Bo": (1.0, 2.0), "Cy": (1.0, 1.0)}
        chief.leave("Ada")
        assert chief.points() == {"Bo": (2.0, 2.0), "Cy": (1.0, 1.0)}
        chief.payback(debt, "forgive")
        assert chief.points() == {"Bo": (2.0, 2.0), "Cy": (1.0, 1.0)}

    def test_forgiven_between_active_fellows_stays_with_the_debtor(self, chief):
        chief.payback(chief.cover(chief.shift("2026-09-08", "Ada"), "Bo"), "forgive")
        assert chief.points()["Ada"] == (1.0, 0.0)

    def test_down_a_chain_it_counts_for_the_last_one_unpaid(self, chief):
        """Cy worked Ada's shift for Bo. Ada leaves; Bo still repays Cy, so the
        shift is Bo's: he works one for Cy, Cy worked one for him."""
        shift = chief.shift("2026-09-08", "Ada")
        chief.cover(shift, "Bo")
        bo_owes = chief.cover(shift, "Cy")
        repay = chief.shift("2026-09-22", "Cy")
        chief.leave("Ada")
        chief.payback(bo_owes, "apply", shift_id=repay)
        assert chief.points() == {"Bo": (1.0, 1.0), "Cy": (1.0, 1.0)}

    def test_a_repaid_cover_is_not_counted_twice(self, chief):
        """Bo covered Ada, Ada worked one for Bo and left. Bo worked one in all."""
        debt = chief.cover(chief.shift("2026-09-08", "Ada"), "Bo")
        chief.payback(debt, "apply", shift_id=chief.shift("2026-09-22", "Bo"))
        chief.leave("Ada")
        assert chief.points()["Bo"] == (1.0, 1.0)

    def test_a_retired_shift_type_keeps_its_debts_and_points(self, chief):
        debt = chief.cover(chief.shift("2026-09-12", "Ada", "weekend_call"), "Bo")
        later = chief.shift("2026-10-10", "Bo", "weekend_call")
        chief.call("PUT", f"/api/call/shift-types/{chief.types['weekend_call']}", active=False)
        assert chief.points() == {"Ada": (2.0, 0.0), "Bo": (2.0, 4.0), "Cy": (0.0, 0.0)}
        chief.payback(debt, "apply", shift_id=later)
        assert chief.points()["Ada"] == (2.0, 2.0)


# ── Stale swaps ───────────────────────────────────────
@pytest.mark.parametrize("change", ["date", "shift_type_id"])
def test_a_swap_is_stale_once_the_shift_is_another_shift(chief, client, change):
    """Bo agreed to Tue Sep 15, not to whatever the chief makes of it."""
    shift = chief.shift("2026-09-15", "Ada")
    swap = chief.call("POST", "/api/swaps", 201, shift_id=shift, to_fellow_id=chief.people["Bo"])
    value = {"date": "2026-09-24", "shift_type_id": chief.types["holiday"]}[change]
    chief.call("PUT", f"/api/call/shifts/{shift}", **{change: value})
    assert client.get("/api/swaps").json()["swaps"][0]["status"] == "cancelled"
    chief.call("POST", f"/api/swaps/{swap['id']}/decide", 409, decision="approved")


# ── Double clicks and two chiefs at once ──────────────
class TestAtTheSameTime:
    """Both requests have passed every check before either one writes."""

    @pytest.fixture
    def together(self, monkeypatch, client):
        def _together(module, function, *requests):
            barrier, real = threading.Barrier(len(requests)), getattr(module, function)

            def wait_then_write(*args, **kwargs):
                try:
                    barrier.wait(timeout=5)
                except threading.BrokenBarrierError:
                    pass  # the others were refused earlier, which is fine too
                return real(*args, **kwargs)

            monkeypatch.setattr(module, function, wait_then_write)
            answers = [None] * len(requests)

            def send(index, path, body):
                answers[index] = _make_client("chief").post(path, json=body).status_code

            threads = [threading.Thread(target=send, args=(i, *request))
                       for i, request in enumerate(requests)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            monkeypatch.setattr(module, function, real)
            return sorted(answers)

        return _together

    def test_a_cover_is_recorded_once(self, chief, together):
        from crud import paybacks

        shift = chief.shift("2026-09-16", "Ada")
        click = (f"/api/call/shifts/{shift}/cover", {"coverer_fellow_id": chief.people["Bo"]})
        assert together(paybacks, "record_cover", click, click) == [200, 409]
        assert chief.debts() == {("Ada", "Bo"): 1}

    def test_two_coverers_leave_one_debt(self, chief, together):
        from crud import paybacks

        shift = chief.shift("2026-09-16", "Ada")
        assert together(paybacks, "record_cover", *(
            (f"/api/call/shifts/{shift}/cover", {"coverer_fellow_id": chief.people[name]})
            for name in ("Bo", "Cy"))) == [200, 409]
        debt, = chief.ledger()
        assert chief.holder(shift) == (debt["creditor_name"], "Ada")

    def test_a_debt_is_repaid_with_one_shift(self, chief, together):
        from crud import paybacks

        debt = chief.cover(chief.shift("2026-09-08", "Ada"), "Bo")
        shifts = [chief.shift(day, "Bo") for day in ("2026-09-22", "2026-09-29")]
        assert together(paybacks, "settle", *(
            (f"/api/call/paybacks/{debt['id']}/apply", {"shift_id": shift})
            for shift in shifts)) == [200, 409]
        assert sorted(chief.holder(shift)[0] for shift in shifts) == ["Ada", "Bo"]

    def test_one_shift_does_not_repay_two_debts(self, chief, together):
        from crud import paybacks

        debts = [chief.cover(chief.shift(day, "Ada"), "Bo") for day in ("2026-09-08", "2026-09-10")]
        repay = chief.shift("2026-09-22", "Bo")
        assert together(paybacks, "settle", *(
            (f"/api/call/paybacks/{debt['id']}/apply", {"shift_id": repay})
            for debt in debts)) == [200, 409]
        assert chief.debts() == {("Ada", "Bo"): 1}

    def test_a_shift_has_one_pending_swap(self, chief, client, together):
        from crud import requests

        body = {"shift_id": chief.shift("2026-09-16", "Ada")}
        assert together(requests, "create_swap_request",
                        ("/api/swaps", body), ("/api/swaps", body)) == [201, 409]
        assert len(client.get("/api/swaps").json()["swaps"]) == 1

    def test_a_swap_and_a_cover(self, chief, client, together, monkeypatch):
        """The cover wins or the swap does; never a debt for a shift given away."""
        from crud import paybacks

        shift = chief.shift("2026-09-16", "Ada")
        swap = chief.call("POST", "/api/swaps", 201, shift_id=shift)
        gate, real = threading.Barrier(2), paybacks.record_cover

        def cover_later(*args, **kwargs):
            gate.wait(timeout=5)
            gate.wait(timeout=5)
            return real(*args, **kwargs)

        monkeypatch.setattr(paybacks, "record_cover", cover_later)
        status = []
        thread = threading.Thread(target=lambda: status.append(_make_client("chief").post(
            f"/api/call/shifts/{shift}/cover",
            json={"coverer_fellow_id": chief.people["Bo"]}).status_code))
        thread.start()
        gate.wait(timeout=5)
        chief.call("POST", f"/api/swaps/{swap['id']}/decide", decision="approved",
                   to_fellow_id=chief.people["Cy"])
        gate.wait(timeout=5)
        thread.join()
        assert status == [409]
        assert chief.holder(shift) == ("Cy", None) and chief.ledger() == []

    def test_a_run_is_undone_once(self, chief, client, together):
        plan = client.post("/api/call/autofill", json={
            "start": "2026-10-05", "end": "2026-10-09"}).json()["assignments"]
        run = chief.call("POST", "/api/call/autofill/apply", assignments=plan)["run_id"]
        path = f"/api/call/autofill/runs/{run}/undo"
        assert together(crud_call, "undo_run", (path, None), (path, None)) == [200, 409]
        assert client.get("/api/call/shifts").json()["shifts"] == []

    def test_a_proposal_is_applied_once(self, chief, client, together):
        plan = client.post("/api/call/autofill", json={
            "start": "2026-10-05", "end": "2026-10-09"}).json()["assignments"]
        click = ("/api/call/autofill/apply", {"assignments": plan})
        assert together(crud_call, "create_run", click, click) == [200, 409]
        assert len(client.get("/api/call/shifts").json()["shifts"]) == 5
        assert len(client.get("/api/call/autofill/runs").json()["runs"]) == 1

    def test_the_cap_on_wishes_holds(self, chief, client, together):
        from crud import call_rules

        chief.call("PUT", "/api/call/rules", preference_day_cap=3)
        assert together(call_rules, "preference_days", *(
            ("/api/call/preferences", {"fellow_id": chief.people["Ada"], "start_date": day,
                                       "end_date": day[:-1] + str(int(day[-1]) + 1)})
            for day in ("2026-10-01", "2026-10-05"))) == [201, 409]
        assert len(client.get("/api/call/preferences").json()["preferences"]) == 1


# ── Eight months of filling, recounted independently ──
def _schedule(db, blocks):
    """Store weekday rotation entries: ``{name: [(first, last, rotation)]}``."""
    entries = []
    for name, spans in blocks.items():
        for first, last, rotation in spans:
            for k in range((last - first).days + 1):
                day = first + timedelta(days=k)
                if day.weekday() < 5:
                    entries.append({"date": day.isoformat(), "fellow_name": name,
                                    "rotation": rotation, "am": "x", "pm": "x"})
    dates = sorted(e["date"] for e in entries)
    crud_rotations.replace_schedule(db, {
        "month_label": "Year", "start_date": dates[0], "end_date": dates[-1],
        "fellows": sorted(blocks), "entries": entries})


def test_exempt_months_are_neither_caught_up_nor_paid_by_one_person(chief, client, db_session):
    """Six fellows, July to February, one month per fill. Ada is exempt from
    weekday call in August and September, Dee in December. The recount below
    shares no code with the app.
    """
    for name in ("Dee", "Ed", "Fay"):
        chief.people[name] = str(crud_fellows.create_fellow(db_session, name).id)
    first, last = date(2026, 7, 1), date(2027, 2, 28)
    away = {"Dr A": (date(2026, 8, 3), date(2026, 9, 30)),   # Ada, by alias
            "Dee": (date(2026, 12, 1), date(2026, 12, 31))}
    blocks = {}
    for name in ("Dr A", "Bo", "Cy", "Dee", "Ed", "Fay"):
        start, end = away.get(name, (last, first))
        blocks[name] = ([(first, last, "Wards")] if name not in away else [
            (first, start - timedelta(days=1), "Wards"), (start, end, "Quiet Month"),
            (end + timedelta(days=1), last, "Wards")])
    _schedule(db_session, blocks)
    chief.call("PUT", "/api/call/rules", exempt_rotations=[{"name": "quiet month"}],
               rotation_aliases=[{"name": "dr a", "fellow_id": chief.people["Ada"]}])
    for year in (2026, 2027):
        chief.call("POST", f"/api/call/holidays/us/{year}")

    def month(number):
        year, index = 2026 + (number > 12), (number - 1) % 12 + 1
        start = date(year, index, 1)
        return start, (start + timedelta(days=31)).replace(day=1) - timedelta(days=1)

    shares = {}
    for number in range(7, 15):
        start, end = month(number)
        plan = client.post("/api/call/autofill", json={
            "start": start.isoformat(), "end": end.isoformat(), "weekend_as_block": True}).json()
        assert plan["unmet"] == []
        shares[number] = {b["name"]: b["range_points"] for b in plan["balance"]}
        chief.call("POST", "/api/call/autofill/apply", assignments=[
            {k: a[k] for k in ("date", "shift_type_key", "fellow_id")}
            for a in plan["assignments"]])

    # Recount from the raw shift list.
    weight = {"weeknight": 1.0, "weekend_call": 2.0, "weekend_rounds": 1.5, "holiday": 3.0}
    everyone = sorted(chief.people)
    holidays = {h["date"] for h in client.get("/api/call/holidays").json()["holidays"]}
    real_name = {"Ada": "Dr A"}
    counted, due = Counter(), Counter()
    for shift in client.get("/api/call/shifts").json()["shifts"]:
        day = date.fromisoformat(shift["date"])
        value = weight[shift["shift_type_key"]]
        counted[shift["fellow_name"]] += value
        on = [n for n in everyone if not (
            real_name.get(n, n) in away
            and away[real_name.get(n, n)][0] <= day <= away[real_name.get(n, n)][1]
            and day.weekday() < 5 and shift["date"] not in holidays)]
        assert shift["fellow_name"] in on
        for name in on:
            due[name] += value / len(on)
    rows = {r["name"]: r for r in client.get("/api/call/tally", params=YEAR).json()["fellows"]}
    for name in everyone:
        assert rows[name]["weighted_points"] == counted[name]
        assert rows[name]["expected_points"] == pytest.approx(due[name], abs=0.01)
        assert abs(rows[name]["delta_from_expected"]) <= 2.0, (name, rows[name])
    assert sum(counted.values()) == pytest.approx(sum(due.values()))
    # Never caught up: from October on Ada carries what the others carry.
    later = {n: sum(shares[m][n] for m in (10, 11, 13, 14)) for n in everyone}
    others = [later[n] for n in everyone if n not in ("Ada", "Dee")]
    assert abs(later["Ada"] - sum(others) / len(others)) <= 3.0, later
    # Nor does one of the others pay for her.
    exempted = [rows[n]["weighted_points"] for n in everyone if n not in ("Ada", "Dee")]
    assert max(exempted) - min(exempted) <= 3.0


# ── What the screens read ─────────────────────────────
def test_the_equity_page_compares_with_the_fair_share():
    """``delta_from_mean`` shows an exempt fellow as behind (api-v2.md)."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[2] / "frontend" / "src"
    page = (source / "pages" / "EquityPage.jsx").read_text()
    summary = (source / "components" / "equity" / "BalanceSummary.jsx").read_text()
    assert "f.delta_from_expected" in page and "f.delta_from_mean" not in page
    assert "delta_from_expected" in summary
