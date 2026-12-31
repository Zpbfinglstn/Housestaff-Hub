"""Groups, limited shift types and large programs over the API.

Today is Monday, Sep 7 2026. Ada and Bo are interns (level 1), Cy and Dee are at
level 2, Ed at 3 and Fay has no level. On July 1 2027 everybody goes up one.
"""

import sqlite3
import time
from contextlib import closing
from datetime import date, timedelta

import pytest

import residency
from crud import call as crud_call
from crud import fellows as crud_fellows
from helpers import migrate
from models import CallPreference, TimeOff
from services import clock

TODAY = date(2026, 9, 7)
MONDAY = "2026-09-14"


@pytest.fixture
def ids(db_session, monkeypatch):
    monkeypatch.setattr(clock, "today", lambda: TODAY)
    crud_call.seed_shift_types(db_session)
    return {name: str(crud_fellows.create_fellow(db_session, name, training_year=level).id)
            for name, level in (("Ada", 1), ("Bo", 1), ("Cy", 2), ("Dee", 2), ("Ed", 3),
                                ("Fay", None))}


@pytest.fixture
def api(client, ids):
    class Api:
        def call(self, method, path, status=200, *, as_=client, **options):
            response = as_.request(method, f"/api{path}", **options)
            assert response.status_code == status, response.text
            return response.json()

        def type(self, key):
            return next(t for t in self.call("GET", "/call/shift-types")["shift_types"]
                        if t["key"] == key)

        def limit(self, key, status=200, **body):
            return self.call("PUT", f"/call/shift-types/{self.type(key)['id']}", status, json=body)

        def group(self, name, *members, status=201, **body):
            return self.call("POST", "/call/groups", status, json={
                "name": name, "members": [{"fellow_id": ids[m]} for m in members], **body})

        def shift(self, day, key, name, status=201):
            return self.call("POST", "/call/shifts", status, json={
                "date": day, "shift_type_id": self.type(key)["id"], "fellow_id": ids[name]})

    return Api()


def codes(warnings):
    return [w["code"] for w in warnings]


# ── Groups ────────────────────────────────────────────
class TestGroups:
    def test_life_of_a_group(self, api, ids):
        group = api.group("  ICU   team ", "Cy", "Ed", color="#112233")
        assert (group["name"], group["color"]) == ("ICU team", "#112233")
        assert group["fellow_ids"] == [ids["Cy"], ids["Ed"]] and group["shift_type_keys"] == []
        path = f"/call/groups/{group['id']}"
        renamed = api.call("PUT", path, json={"name": "MICU"})
        assert renamed["name"] == "MICU" and renamed["fellow_ids"] == group["fellow_ids"]
        assert api.call("PUT", path, json={"members": []})["fellow_ids"] == []
        assert [g["name"] for g in api.call("GET", "/call/groups")["groups"]] == ["MICU"]
        api.call("DELETE", path)
        api.call("DELETE", path, 404)
        entries = api.call("GET", "/audit", params={"entity": "trainee_group"})["entries"]
        assert [e["action"] for e in entries] == ["delete", "update", "update", "create"]
        assert entries[2]["before"]["name"] == "ICU team"

    def test_a_group_by_level_moves_on_by_itself(self, api, ids, monkeypatch):
        assert api.group("Interns", "Fay", levels=[1])["fellow_ids"] == [
            ids["Ada"], ids["Bo"], ids["Fay"]]
        monkeypatch.setattr(clock, "today", lambda: date(2027, 7, 1))
        assert api.call("GET", "/call/groups")["groups"][0]["fellow_ids"] == [ids["Fay"]]

    def test_dates_of_a_membership(self, api, ids):
        stints = [{"fellow_id": ids["Ada"], "end_date": "2026-09-06"},
                  {"fellow_id": ids["Bo"], "start_date": "2026-09-07"},
                  {"fellow_id": ids["Ada"], "start_date": "2026-10-01"}]
        group = api.group("Team", members=stints)
        assert group["fellow_ids"] == [ids["Bo"]] and len(group["members"]) == 3

    def test_what_is_refused(self, api, ids, db_session):
        api.group("Interns")
        api.group("INTERNS ", status=409)
        api.group("Pager 555-123-4567", status=422)  # patient information
        api.group("   ", status=422)
        api.group("x", status=404, members=[{"fellow_id": "nobody"}])
        api.group("x", status=422, levels=[0])
        api.group("x", status=422, members=[
            {"fellow_id": ids["Ada"], "start_date": "2026-09-02", "end_date": "2026-09-01"}])
        api.group("x", status=422, members=[
            {"fellow_id": ids["Ada"], "end_date": "2026-09-10"},
            {"fellow_id": ids["Ada"], "start_date": "2026-09-10"}])
        boss = str(crud_fellows.create_fellow(db_session, "Boss", role="attending").id)
        api.group("x", status=422, members=[{"fellow_id": boss}])
        group = api.call("GET", "/call/groups")["groups"][0]
        for field in ("name", "levels", "members"):
            api.call("PUT", f"/call/groups/{group['id']}", 422, json={field: None})

    def test_a_group_that_decides_who_takes_call_stays(self, api):
        """Without it nobody could take the shift, or everybody could."""
        group = api.group("Team", "Ada")
        api.limit("weeknight", eligible_group_ids=[group["id"]])
        api.limit("weeknight", eligible_group_ids=[], eligible_from="2026-12-01")
        refused = api.call("DELETE", f"/call/groups/{group['id']}", 409)
        assert "Weeknight" in refused["detail"]
        assert api.call("GET", "/call/groups")["groups"][0]["shift_type_keys"] == ["weeknight"]

    def test_only_the_chief_writes(self, api, fellow_client):
        group = api.group("Team", "Ada")
        assert api.call("GET", "/call/groups", as_=fellow_client)["groups"]
        api.call("GET", "/call/pools", as_=fellow_client)
        for method, path in (("POST", "/call/groups"), ("PUT", f"/call/groups/{group['id']}"),
                             ("DELETE", f"/call/groups/{group['id']}")):
            api.call(method, path, 403, as_=fellow_client, json={"name": "Mine"})

    def test_a_person_in_a_group_is_not_deleted(self, api, ids):
        api.group("Team", "Fay")
        assert "trainee groups" in api.call("DELETE", f"/fellows/{ids['Fay']}", 409)["detail"]


# ── Limits of a shift type ────────────────────────────
class TestLimits:
    def test_nothing_is_limited_at_first(self, api):
        found = api.type("weeknight")
        assert (found["people_needed"], found["eligible_levels"], found["eligible_group_ids"],
                found["rules"]) == (1, [], [], [])
        for bad in ({"people_needed": 0}, {"people_needed": 51}, {"people_needed": None},
                    {"eligible_levels": [11]}, {"eligible_levels": None}):
            api.limit("weeknight", 422, **bad)
        api.limit("weeknight", 404, eligible_group_ids=["missing"])
        assert api.type("weeknight") == found

    def test_a_type_nobody_has_worked_is_limited_from_the_beginning(self, api):
        made = api.call("POST", "/call/shift-types", 201, json={
            "key": "icu", "name": "ICU", "weight": 2, "people_needed": 2, "eligible_levels": [3, 2]})
        assert made["people_needed"] == 2
        assert made["rules"] == [{"starts_on": None, "levels": [2, 3], "group_ids": []}]
        assert api.limit("weeknight", eligible_levels=[1])["rules"][0]["starts_on"] is None

    def test_a_change_during_the_year_starts_today(self, api):
        """July and August were shared by everybody and stay that way."""
        api.shift("2026-08-03", "weeknight", "Ed")
        limited = api.limit("weeknight", eligible_levels=[1])
        assert limited["eligible_levels"] == [1]
        assert limited["rules"] == [{"starts_on": "2026-09-07", "levels": [1], "group_ids": []}]
        rows = {r["name"]: r for r in api.call("GET", "/call/tally")["fellows"]}
        assert {r["expected_points"] for r in rows.values()} == {0.17}  # 1 / 6
        assert rows["Ed"]["warnings"] == []
        # Said explicitly, it also counts for the past.
        api.limit("weeknight", eligible_from=None)
        body = api.call("GET", "/call/tally")
        rows = {r["name"]: r for r in body["fellows"]}
        assert body["pooled"] and rows["Ada"]["expected_points"] == 0.5
        assert rows["Ed"]["expected_points"] == 0 and codes(rows["Ed"]["warnings"]) == ["not_eligible"]

    def test_rules_follow_each_other(self, api):
        api.shift("2026-08-03", "weeknight", "Ed")
        api.limit("weeknight", eligible_levels=[1])
        api.limit("weeknight", eligible_levels=[1, 2], eligible_from="2027-01-01")
        assert [(r["starts_on"], r["levels"]) for r in api.type("weeknight")["rules"]] == [
            ("2026-09-07", [1]), ("2027-01-01", [1, 2])]
        assert api.type("weeknight")["eligible_levels"] == [1]
        # Sending today's rule along with something else changes no rule.
        same = api.limit("weeknight", weight=1.5, eligible_levels=[1], eligible_group_ids=[])
        assert same["weight"] == 1.5 and len(same["rules"]) == 2
        # A rule replaces what would start later.
        assert len(api.limit("weeknight", eligible_levels=[], eligible_from="2026-12-01")["rules"]) == 2
        assert api.limit("weeknight", eligible_levels=[], eligible_from=None)["rules"] == []

    def test_limits_are_in_the_change_log(self, api):
        api.limit("weeknight", eligible_levels=[1], people_needed=2)
        entry = api.call("GET", "/audit", params={"entity": "shift_type"})["entries"][0]
        assert "rules" not in entry["before"] and entry["before"]["people_needed"] == 1
        assert entry["after"]["people_needed"] == 2
        assert entry["after"]["rules"] == [{"starts_on": None, "levels": [1], "group_ids": []}]

    def test_pools_on_a_date(self, api, ids):
        for key in ("weekend_call", "weekend_rounds", "holiday"):
            api.limit(key, active=False)
        api.limit("weeknight", eligible_levels=[1], people_needed=3)
        body = api.call("GET", "/call/pools")
        pool, = body["shift_types"]
        assert body["date"] == "2026-09-07" and pool["limited"] and pool["too_few"]
        assert pool["fellow_ids"] == [ids["Ada"], ids["Bo"]]
        assert body["without_shift_type"] == [ids[n] for n in ("Cy", "Dee", "Ed", "Fay")]
        assert {p["name"]: p["level"] for p in body["people"]} == {
            "Ada": 1, "Bo": 1, "Cy": 2, "Dee": 2, "Ed": 3, "Fay": None}
        # On July 1 the interns have moved on, and nobody is left.
        body = api.call("GET", "/call/pools", params={"date": "2027-07-01"})
        assert body["shift_types"][0]["fellow_ids"] == []


# ── Handing out shifts ────────────────────────────────
class TestOverrides:
    @pytest.fixture(autouse=True)
    def _interns_only(self, api):
        api.limit("weeknight", eligible_levels=[1])

    def test_by_hand_it_is_a_warning(self, api, ids):
        assert api.shift(MONDAY, "weeknight", "Ada")["warnings"] == []
        saved = api.shift("2026-09-15", "weeknight", "Ed")
        assert codes(saved["warnings"]) == ["not_eligible"]
        moved = api.call("PUT", f"/call/shifts/{saved['id']}", json={"fellow_id": ids["Bo"]})
        assert moved["warnings"] == []
        assert codes(api.call("PUT", f"/call/shifts/{saved['id']}",
                              json={"date": "2027-07-01"})["warnings"]) == ["not_eligible"]

    def test_swaps(self, api, ids, fellow_client):
        shift = api.shift(MONDAY, "weeknight", "Ada")
        body = {"shift_id": shift["id"], "to_fellow_id": ids["Ed"]}
        assert "may not take" in api.call("POST", "/swaps", 422, as_=fellow_client, json=body)["detail"]
        swap = api.call("POST", "/swaps", 201, json=body)  # a chief may ask
        preview = api.call("GET", f"/swaps/{swap['id']}/preview")
        assert codes(preview["warnings"]) == ["not_eligible"]
        path, approve = f"/swaps/{swap['id']}/decide", {"decision": "approved"}
        assert "override_eligibility" in api.call("POST", path, 409, json=approve)["detail"]
        done = api.call("POST", path, json={**approve, "override_eligibility": True})
        assert done["status"] == "approved"

    def test_give_aways(self, api, ids, fellow_client):
        shift = api.shift(MONDAY, "weeknight", "Ada")
        swap = api.call("POST", "/swaps", 201, as_=fellow_client, json={"shift_id": shift["id"]})
        path = f"/swaps/{swap['id']}/decide"
        api.call("POST", path, 409, json={"decision": "approved", "to_fellow_id": ids["Cy"]})
        api.call("POST", path, json={"decision": "approved", "to_fellow_id": ids["Bo"]})

    def test_covers_and_paybacks(self, api, ids):
        api.limit("weeknight", eligible_levels=[])
        for day, who in ((MONDAY, "Ada"), ("2026-09-22", "Bo"), ("2027-07-06", "Bo")):
            api.shift(day, "weeknight", who)
        api.limit("weeknight", eligible_levels=[1], eligible_from=None)
        shift = api.call("GET", "/call/shifts")["shifts"][0]
        path = f"/call/shifts/{shift['id']}/cover"
        api.call("POST", path, 409, json={"coverer_fellow_id": ids["Ed"]})
        forced = api.call("POST", path, json={
            "coverer_fellow_id": ids["Ed"], "override_eligibility": True})
        assert codes(forced["warnings"]) == ["not_eligible"]
        api.call("POST", f"/call/paybacks/{forced['payback']['id']}/undo-cover")

        debt = api.call("POST", path, json={"coverer_fellow_id": ids["Bo"]})["payback"]
        options = api.call("GET", f"/call/paybacks/{debt['id']}/options")["options"]
        # Ada is an intern in September and no longer one in July.
        assert [(o["shift"]["date"], o["debtor_eligible"]) for o in options] == [
            ("2026-09-22", True), ("2027-07-06", False)]
        repay = {"shift_id": options[1]["shift"]["id"]}
        api.call("POST", f"/call/paybacks/{debt['id']}/apply", 409, json=repay)
        api.call("POST", f"/call/paybacks/{debt['id']}/apply",
                 json={**repay, "override_eligibility": True})

    def test_import_and_export(self, api, client):
        text = f"date,shift_type,fellow\n{MONDAY},weeknight,Ada\n2026-09-15,weeknight,Ed\n"

        def upload(status, **params):
            return api.call("POST", "/call/import", status, params=params,
                            files={"file": ("call.csv", text, "text/csv")})

        refused = upload(422)["detail"]
        assert refused == "row 3: level or group of 'Ed' may not take 'weeknight' on that date"
        assert api.call("GET", "/call/shifts")["shifts"] == []
        done = upload(200, override_eligibility=True)
        assert done["imported"] == 2 and len(done["warnings"]) == 1
        # The export gives back what was imported, all of it or one level's.
        assert client.get("/api/call/export.csv").text.split() == text.split()
        assert client.get("/api/call/export.csv", params={"level": 3}).text.split() == [
            "date,shift_type,fellow", "2026-09-15,weeknight,Ed"]

    def test_apply_refuses_what_autofill_would_not_do(self, api, ids):
        api.limit("weeknight", people_needed=2)
        def apply(status, *names):
            return api.call("POST", "/call/autofill/apply", status, json={"assignments": [
                {"date": MONDAY, "shift_type_key": "weeknight", "fellow_id": ids[n]} for n in names]})
        assert "row 2: that person's level or group" in apply(422, "Ada", "Ed")["detail"]
        assert "row 2: that person is on this shift already" in apply(422, "Ada", "Ada")["detail"]
        assert apply(200, "Ada", "Bo")["created"] == 2
        assert "row 1: that shift is already filled" in apply(422, "Ada")["detail"]


# ── Auto-fill and the screens ─────────────────────────
class TestScreens:
    SPAN = {"start": MONDAY, "end": "2026-09-25"}

    def test_two_services_and_the_filters(self, api, ids):
        """Interns do two nights a day, the ICU team one: 20 / 2 and 10 / 2."""
        team = api.group("ICU team", "Cy", "Dee")
        api.call("POST", "/call/shift-types", 201, json={
            "key": "icu", "name": "ICU", "weight": 1, "days": "weekday",
            "eligible_group_ids": [team["id"]]})
        api.limit("weeknight", eligible_levels=[1], people_needed=2)
        for key in ("weekend_call", "weekend_rounds"):
            api.limit(key, active=False)
        filled = api.call("POST", "/call/autofill", json=self.SPAN)
        assert {b["name"]: b["range_points"] for b in filled["balance"]} == {
            "Ada": 10, "Bo": 10, "Cy": 5, "Dee": 5, "Ed": 0, "Fay": 0}
        assert filled["unmet"] == []
        slim = [{k: a[k] for k in ("date", "shift_type_key", "fellow_id")}
                for a in filled["assignments"]]
        api.call("POST", "/call/autofill/apply", json={"assignments": slim})

        whole = api.call("GET", "/call/tally", params=self.SPAN)
        assert whole["pooled"] and whole["as_of"] == MONDAY
        assert [r["expected_points"] for r in whole["fellows"]] == [10, 10, 5, 5, 0, 0]
        icu, = whole["by_group"]
        assert (icu["name"], icu["people"], icu["mean_points"], icu["mean_expected"]) == (
            "ICU team", 2, 5, 5)
        assert [(x["level"], x["people"]) for x in whole["by_level"]] == [
            (1, 2), (2, 2), (3, 1), (None, 1)]
        # A filter lists fewer people and changes nothing about them.
        for params, names in (({"group_id": team["id"]}, ["Cy", "Dee"]), ({"level": 1}, ["Ada", "Bo"]),
                              ({"level": 1, "group_id": team["id"]}, [])):
            part = api.call("GET", "/call/tally", params={**self.SPAN, **params})
            assert [r["name"] for r in part["fellows"]] == names
            assert part["fellows"] == [r for r in whole["fellows"] if r["name"] in names]
            assert (part["summary"] or {"people": 0})["people"] == len(names)
        api.call("GET", "/call/tally", 404, params={"group_id": "missing"})

        def shifts(**params):
            return len(api.call("GET", "/call/shifts", params=params)["shifts"])
        assert (shifts(), shifts(level=1), shifts(group_id=team["id"]),
                shifts(shift_type_key=["icu", "holiday"]), shifts(fellow_id=ids["Ada"])) == (
            30, 20, 10, 10, 10)

    def test_coverage(self, api):
        api.limit("weeknight", people_needed=2)
        api.shift(MONDAY, "weeknight", "Ada")
        api.shift(MONDAY, "holiday", "Bo")  # not a holiday, but it was given out
        body = api.call("GET", "/call/coverage", params={"start": MONDAY, "end": "2026-09-19"})
        assert body["days"][0]["shift_types"] == [
            {"shift_type_key": "holiday", "needed": 0, "assigned": 1, "open": 0},
            {"shift_type_key": "weeknight", "needed": 2, "assigned": 1, "open": 1}]
        assert [c["shift_type_key"] for c in body["days"][5]["shift_types"]] == [
            "weekend_call", "weekend_rounds"]
        assert body["open_total"] == 1 + 4 * 2 + 2
        api.call("GET", "/call/coverage", 422, params={"start": MONDAY, "end": "2026-09-01"})
        api.call("GET", "/call/coverage", 422, params={"start": MONDAY, "end": "2028-09-01"})

    def test_a_small_program_sees_nothing_of_it(self, api):
        """No groups, no limits: everybody is compared with the mean, as before."""
        api.shift(MONDAY, "weeknight", "Ada")
        body = api.call("GET", "/call/tally", params=self.SPAN)
        assert not body["pooled"] and body["by_group"] == []
        assert all(r["delta_from_mean"] == r["delta_from_expected"] for r in body["fellows"])
        proposal = api.call("POST", "/call/autofill", json=self.SPAN)["assignments"][0]
        assert "(team average 0.17)" in proposal["reason"] and "fair share" not in proposal["reason"]


# ── A hundred trainees ────────────────────────────────
def test_a_year_for_a_hundred_trainees(client, db_session, monkeypatch):
    """Eight shift types, four services, overlapping teams, time off and wishes.

    Run with ``-s`` for the table. The limits are the ones agreed on: 30 s for
    the fill, 2 s for the tally.
    """
    monkeypatch.setattr(clock, "today", lambda: date(2026, 7, 1))
    people = residency.build(client, db_session)
    first, last = date(2026, 7, 1), date(2027, 6, 30)
    for year in (2026, 2027):
        client.post(f"/api/call/holidays/us/{year}")
    off = set()
    for number, fid in enumerate(people):
        for week in range(3):  # three weeks off each, spread over the year
            begin = first + timedelta(days=(number * 7 + week * 119) % 357)
            db_session.add(TimeOff(fellow_id=fid, start_date=begin, status="approved",
                                   end_date=begin + timedelta(days=6)))
            off |= {(fid, (begin + timedelta(days=k)).isoformat()) for k in range(7)}
            begin = first + timedelta(days=(number * 5 + week * 90) % 360)
            db_session.add(CallPreference(fellow_id=fid, start_date=begin,
                                          end_date=begin + timedelta(days=3)))
    db_session.commit()
    span = {"start": first.isoformat(), "end": last.isoformat()}

    began = time.monotonic()
    response = client.post("/api/call/autofill", json={**span, "weekend_as_block": True})
    fill_time = time.monotonic() - began
    assert response.status_code == 200, response.text
    filled = response.json()
    # 250 weekdays, 104 weekend days and 11 holidays, all of them on a weekday.
    assert len(filled["assignments"]) == 250 * 5 + 104 * 5 + 11 * 4 + 365 * 3
    assert filled["unmet"] == [] and len(filled["relaxed"]) <= 5

    number_of = {fid: number for number, fid in enumerate(people)}
    needs = {key: (levels, group) for key, _, _, _, levels, group in residency.TYPES}
    teams = {"ICU team": residency.ICU, "Cardiology team": residency.CARDS}
    seen = set()
    for a in filled["assignments"]:
        number, (levels, group) = number_of[a["fellow_id"]], needs[a["shift_type_key"]]
        assert (a["fellow_id"], a["date"]) not in off
        assert not levels or residency.LEVELS[number] in levels
        assert group is None or number in teams[group]
        seen.add((a["date"], a["shift_type_key"], a["fellow_id"]))
    assert len(seen) == len(filled["assignments"])

    slim = [{k: a[k] for k in ("date", "shift_type_key", "fellow_id")}
            for a in filled["assignments"]]
    assert client.post("/api/call/autofill/apply", json={"assignments": slim}).status_code == 200
    began = time.monotonic()
    tally = client.get("/api/call/tally", params=span).json()
    tally_time = time.monotonic() - began
    assert tally == filled["projected_tally"]

    table = {}
    for row in tally["fellows"]:
        table.setdefault(residency.team(number_of[row["fellow_id"]]), []).append(row)

    def between(rows, field):
        values = [row[field] for row in rows]
        return f"{min(values):g}-{max(values):g}"

    print(f"\n{len(slim)} shifts, 100 people: fill {fill_time:.1f} s, tally {tally_time:.2f} s")
    print(f"{'':20}people  fair points  points     weekends  holidays")
    for name, rows in sorted(table.items()):
        print(f"{name:20}{len(rows):6}  {rows[0]['expected_points']:11}  "
              f"{between(rows, 'weighted_points'):9}  {between(rows, 'weekends_worked'):8}  "
              f"{between(rows, 'holiday_shifts')}")
        assert max(row["weighted_points"] for row in rows) - min(
            row["weighted_points"] for row in rows) <= 2
        assert max(row["weekends_worked"] for row in rows) - min(
            row["weekends_worked"] for row in rows) <= 2
    assert all(abs(row["delta_from_expected"]) <= 2 for row in tally["fellows"])
    assert all(row["holiday_shifts"] <= 2 for row in tally["fellows"])
    assert fill_time < 30 and tally_time < 2


# ── The migration ─────────────────────────────────────
def test_the_upgrade_only_adds(tmp_path):
    path = tmp_path / "app.db"
    url, stamp = f"sqlite:///{path}", "2026-01-01 00:00:00.000000"
    migrate(url, "c4d8f21b6e07")
    with closing(sqlite3.connect(path)) as db:
        db.execute("insert into fellows (id, name, role, active, created_at) "
                   "values ('ada', 'Ada', 'fellow', 1, ?)", (stamp,))
        db.execute("insert into shift_types (id, key, name, weight, days, active, created_at) "
                   "values ('t', 'night', 'Night', 1.5, 'any', 1, ?)", (stamp,))
        db.execute("insert into call_shifts (id, date, shift_type_id, fellow_id, version) "
                   "values ('s', '2026-01-01', 't', 'ada', 1)")
        db.commit()

        def content():
            tables = [name for (name,) in db.execute(
                "select name from sqlite_master where type = 'table' and name != 'alembic_version'")]
            return {name: ([row[1] for row in db.execute(f"pragma table_info({name})")],
                           db.execute(f"select * from {name}").fetchall()) for name in tables}

        before = content()
        migrate(url, "head")
        after = content()
    assert set(after) - set(before) == {
        "trainee_groups", "trainee_group_members", "shift_type_rules",
        "ai_settings", "article_summaries",  # the revisions after it
        "document_folders", "document_files"}
    assert after["shift_types"][0][-1] == "people_needed"
    assert after["shift_types"][1] == [(*before["shift_types"][1][0], 1)]
    for name in set(before) - {"shift_types"}:
        assert after[name] == before[name], name
