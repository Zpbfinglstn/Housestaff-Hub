"""Draft months (spec C.10): nothing dated in one reaches a fellow or the feed.

The main test compares everything a fellow can request before and after the
chief fills a draft month. The answers must be the same, byte for byte. Every
route a fellow can reach has to be listed here, so a new one fails until it is
classified.

February (published) and March (draft) of 2095: ahead of today, which the feed
starts from, and inside one academic year. 1 March is a Tuesday, so one Monday
week lies in both months.
"""

import re
from datetime import date, timedelta

import pytest

from crud import call as crud_call
from crud import call_months as crud_months
from crud import fellows as crud_fellows
from helpers import all_routes, concrete_path
from main import app
from models import CallMonth, CallShift, Holiday
from services import access_policy, drafts
from services.audit import current_actor_role

YEAR = 2095
OPEN, HIDDEN = (YEAR, 2), (YEAR, 3)
OPEN_FIRST, OPEN_LAST = crud_months.month_bounds(*OPEN)
HIDDEN_FIRST, HIDDEN_LAST = crud_months.month_bounds(*HIDDEN)
YEAR_START, YEAR_END = date(YEAR - 1, 7, 1), date(YEAR, 6, 30)


def next_weekday(day: date, weekday: int) -> date:
    return day + timedelta(days=(weekday - day.weekday()) % 7)


OPEN_MONDAY = next_weekday(OPEN_FIRST, 0)
OPEN_SATURDAY = next_weekday(OPEN_FIRST, 5)
HIDDEN_MONDAY = next_weekday(HIDDEN_FIRST, 0)
HIDDEN_SATURDAY = next_weekday(HIDDEN_FIRST, 5)
STRADDLING_MONDAY = HIDDEN_FIRST - timedelta(days=1)
assert STRADDLING_MONDAY.weekday() == 0


@pytest.fixture
def people(db_session):
    crud_call.seed_shift_types(db_session)
    return {name: str(crud_fellows.create_fellow(db_session, name).id)
            for name in ("Ada", "Bo", "Cy", "Dee")}


@pytest.fixture
def api(client, people, db_session):
    """What the chief does, in one line each."""
    types = {row.key: str(row.id) for row in crud_call.list_shift_types(db_session)}

    class Api:
        def call(self, method, path, status=200, **json):
            response = client.request(method, path, json=json)
            assert response.status_code == status, response.text
            return response.json()

        def shift(self, day, name, key="weeknight"):
            return self.call("POST", "/api/call/shifts", 201, date=day.isoformat(),
                             shift_type_id=types[key], fellow_id=people[name])

        def month(self, which, status):
            response = client.put(f"/api/call/months/{which[0]}/{which[1]}", json={"status": status})
            assert response.status_code == 200, response.text
            return response.json()

        def backup(self, monday, name):
            return self.call("POST", "/api/call/backup-weeks", 201,
                             week_start=monday.isoformat(), fellow_id=people[name])

        def fill(self, start, end, status=200, **options):
            proposal = self.call("POST", "/api/call/autofill", start=start.isoformat(),
                                 end=end.isoformat(), shift_type_keys=["weeknight"])
            return self.call("POST", "/api/call/autofill/apply", status,
                             assignments=proposal["assignments"], **options)

        def undo(self, run_id):
            return self.call("POST", f"/api/call/autofill/runs/{run_id}/undo")

    return Api()


def shifts_of(client, **params):
    response = client.get("/api/call/shifts", params=params)
    assert response.status_code == 200
    return response.json()["shifts"]


# ── Every route a fellow can reach ────────────────────
_YEAR = {"start": YEAR_START.isoformat(), "end": YEAR_END.isoformat()}
_OPEN = {"start": OPEN_FIRST.isoformat(), "end": OPEN_LAST.isoformat()}
_HIDDEN = {"start": HIDDEN_FIRST.isoformat(), "end": HIDDEN_LAST.isoformat()}
_DAYS = [OPEN_SATURDAY, OPEN_LAST, STRADDLING_MONDAY, HIDDEN_FIRST, HIDDEN_MONDAY,
         HIDDEN_SATURDAY]

# Routes that show call data, with the requests to compare. ``FELLOW`` stands
# for a fellow's id and ``TOKEN`` for the feed token.
CALL_READS = {
    "/api/call/shifts": [{}, _YEAR, _OPEN, _HIDDEN, {**_YEAR, "shift_type_key": "weeknight"},
                         {"fellow_id": "FELLOW"}],
    "/api/call/tally": [_YEAR, _OPEN, _HIDDEN, {"start": _OPEN["start"]}, {"end": _HIDDEN["end"]}],
    "/api/call/coverage": [_YEAR, _OPEN, _HIDDEN],
    "/api/call/export.csv": [{}, _HIDDEN],
    "/api/call/holiday-history": [{"through": YEAR - 1}, {"through": YEAR, "years": 10}],
    "/api/call/backup-weeks": [{}, _OPEN, _HIDDEN],
    "/api/call/autofill/runs": [{}],
    "/api/call/paybacks": [{}, {"status": "owed"}, {"status": "repaid"}, {"fellow_id": "FELLOW"}],
    "/api/swaps": [{}, {"status": "pending"}, {"status": "denied"}],
    "/api/dashboard": [{"today": day.isoformat(), "fellow_id": "FELLOW"} for day in _DAYS],
    "/api/feed/{token}.ics": [{}],
}
# Entered by fellows or independent of who takes call: visible in every month.
OTHER_READS = {
    "/api/time-off", "/api/call/preferences", "/api/call/holidays", "/api/call/rules",
    "/api/call/rules/schedule-names", "/api/call/shift-types", "/api/call/groups",
    "/api/call/pools", "/api/rotations", "/api/rotations/sample.csv",
    "/api/events", "/api/events/presenter-tally", "/api/announcements", "/api/resources",
    "/api/fellows", "/api/schedule", "/api/schedule/upcoming", "/api/projects",
    "/api/projects/{project_id}", "/api/projects/{project_id}/tasks", "/api/articles",
    "/api/articles/from-doi", "/api/articles/check", "/api/articles/{article_id}",
    "/api/articles/{article_id}/summaries",
    "/api/labels", "/api/labels/suggestions", "/api/labels/starter-sets", "/api/files/{name}", "/api/search",
    "/api/auth/verify", "/api/auth/setup", "/api/auth/methods", "/api/feed/status", "/health",
    "/api/conferences/templates", "/api/conferences/series", "/api/conferences/series/{series_id}",
    "/api/conferences/sessions", "/api/conferences/sessions/{session_id}", "/api/conferences/tally",
    "/api/documents", "/api/documents/files/{file_id}/download", "/api/documents/files/{file_id}/preview",
}
CHIEF_READS = {
    "/api/call/months", "/api/call/paybacks/{payback_id}/options",
    "/api/swaps/{request_id}/preview", "/api/settings", "/api/settings/{key}", "/api/audit",
    "/api/accounts", "/api/settings/ai", "/api/settings/storage",
    "/api/settings/backup", "/api/settings/backup/{ticket}",
    "/api/conferences/series/{series_id}/push-backs",
}
# The writes open to fellows that take or could reveal call data.
CALL_WRITES = {
    ("POST", "/api/swaps"), ("POST", "/api/swaps/{request_id}/cancel"),
    ("POST", "/api/time-off"), ("POST", "/api/time-off/{request_id}/cancel"),
    ("POST", "/api/call/preferences"), ("DELETE", "/api/call/preferences/{preference_id}"),
}
OTHER_WRITE_PREFIXES = ("/api/articles", "/api/projects", "/api/schedule", "/api/conferences",
                        "/api/auth/password", "/api/documents/files")


def test_every_route_is_classified():
    reads = {path for method, path in all_routes(app) if method == "GET"}
    assert reads == set(CALL_READS) | OTHER_READS | CHIEF_READS
    writes = {route for route in access_policy.FELLOW_WRITE_ROUTES
              if not route[1].startswith(OTHER_WRITE_PREFIXES)}
    assert writes == CALL_WRITES


def test_chief_reads_are_refused(fellow_client):
    for path in CHIEF_READS:
        assert fellow_client.get(concrete_path(path)).status_code == 403, path


@pytest.fixture
def view(client, fellow_client, anon_client, people):
    """Everything a fellow and the feed can read, as ``{(path, params): body}``."""
    token = client.post("/api/feed/token").json()["token"]

    def read(paths=None):
        seen = {}
        for path in paths or [*CALL_READS, *sorted(OTHER_READS)]:
            for number, params in enumerate(CALL_READS.get(path, [{}])):
                params = {k: people["Ada"] if v == "FELLOW" else v for k, v in params.items()}
                if path == "/api/feed/{token}.ics":
                    # The chief's own cookie must not bring drafts into the feed.
                    bodies = [who.get(f"/api/feed/{token}.ics") for who in (anon_client, client)]
                    assert bodies[0].status_code == 200
                    texts = [re.sub(r"DTSTAMP:\S+", "", body.text) for body in bodies]
                    assert texts[0] == texts[1]
                    seen[path, number] = texts[0]
                    continue
                response = fellow_client.get(concrete_path(path), params=params)
                if path in CALL_READS:
                    assert response.status_code == 200, (path, response.text)
                seen[path, number] = (response.status_code, response.text,
                                      response.headers.get("content-disposition"))
        return seen

    return read


@pytest.fixture
def published(client, api, people, db_session):
    """An ordinary published February, and an empty March that is a draft."""
    db_session.add_all([Holiday(date=OPEN_MONDAY, name="Midwinter Day"),
                        Holiday(date=HIDDEN_MONDAY, name="Early Spring Day")])
    db_session.commit()
    client.put("/api/settings/backup_enabled", json={"value": True})
    api.shift(OPEN_LAST, "Ada")
    api.shift(OPEN_SATURDAY, "Bo", "weekend_call")
    api.shift(OPEN_MONDAY, "Cy", "holiday")
    covered = api.shift(OPEN_MONDAY + timedelta(days=2), "Dee")
    api.call("POST", f"/api/call/shifts/{covered['id']}/cover", coverer_fellow_id=people["Bo"])
    offered = api.shift(OPEN_MONDAY + timedelta(days=3), "Ada")
    api.call("POST", "/api/swaps", 201, shift_id=offered["id"])
    api.backup(OPEN_MONDAY, "Cy")
    api.fill(OPEN_MONDAY + timedelta(days=7), OPEN_MONDAY + timedelta(days=9))
    api.month(HIDDEN, "draft")


@pytest.fixture
def fill_draft(api, people, client):
    """Put one of everything into March, some of it touching February."""

    def fill():
        ids = {}
        first = api.shift(HIDDEN_FIRST, "Ada")  # the day after a published shift of Ada
        ids["shift"] = first["id"]
        api.shift(HIDDEN_SATURDAY, "Ada", "weekend_call")
        api.shift(HIDDEN_SATURDAY + timedelta(days=1), "Bo", "weekend_call")
        api.shift(HIDDEN_MONDAY, "Dee", "holiday")
        ids["swap"] = api.call("POST", "/api/swaps", 201, shift_id=first["id"],
                               to_fellow_id=people["Cy"])["id"]
        denied = api.shift(HIDDEN_LAST, "Cy")
        swap = api.call("POST", "/api/swaps", 201, shift_id=denied["id"])
        api.call("POST", f"/api/swaps/{swap['id']}/decide", decision="denied")
        covered = api.shift(HIDDEN_LAST - timedelta(days=1), "Ada")
        api.call("POST", f"/api/call/shifts/{covered['id']}/cover",
                 coverer_fellow_id=people["Cy"])
        settled = api.shift(HIDDEN_LAST - timedelta(days=2), "Bo")
        cover = api.call("POST", f"/api/call/shifts/{settled['id']}/cover",
                         coverer_fellow_id=people["Dee"])
        api.call("POST", f"/api/call/paybacks/{cover['payback']['id']}/repaid")
        # The debt from February (Dee owes Bo) is repaid in March.
        debt = client.get("/api/call/paybacks", params={"fellow_id": people["Dee"],
                                                        "status": "owed"}).json()["paybacks"][0]
        assert debt["covered_date"] < HIDDEN_FIRST.isoformat()
        repay = api.shift(HIDDEN_LAST - timedelta(days=3), "Bo")
        api.call("POST", f"/api/call/paybacks/{debt['id']}/apply", shift_id=repay["id"])
        ids["repay"] = repay["id"]
        api.backup(STRADDLING_MONDAY, "Dee")
        api.backup(HIDDEN_MONDAY, "Ada")
        ids["run"] = api.fill(HIDDEN_MONDAY + timedelta(days=1),
                              HIDDEN_MONDAY + timedelta(days=3))["run_id"]
        return ids

    return fill


class TestNothingReachesFellows:
    def test_filling_a_draft_changes_no_answer(self, published, fill_draft, view, client):
        before = view()
        ids = fill_draft()
        after = view()
        assert [key for key in before if before[key] != after[key]] == []
        seen = "".join(str(body) for body in after.values())
        assert not any(value in seen for value in ids.values())
        # The chief does see it, marked.
        shifts = shifts_of(client)
        assert {s["draft"] for s in shifts if s["date"] >= HIDDEN_FIRST.isoformat()} == {True}
        assert {s["draft"] for s in shifts if s["date"] < HIDDEN_FIRST.isoformat()} == {False}

    @pytest.mark.parametrize("path", CALL_READS)
    def test_the_comparison_would_notice_a_leak(self, path, published, fill_draft, view,
                                                monkeypatch):
        """Without the filter every one of these routes does give March away."""
        monkeypatch.setattr(drafts, "viewer_sees_drafts", lambda: True)
        before = view([path])
        fill_draft()
        after = view([path])
        assert [key for key in before if before[key] != after[key]], path

    def test_publishing_shows_everything(self, published, fill_draft, api, view, fellow_client):
        fill_draft()
        hidden = view()
        assert shifts_of(fellow_client, **_HIDDEN) == []
        assert api.month(HIDDEN, "published")["status"] == "published"
        shown = view()
        for path in CALL_READS:
            assert any(hidden[key] != shown[key] for key in hidden if key[0] == path), path
        assert len(shifts_of(fellow_client, **_HIDDEN)) == 11
        # And back again.
        api.month(HIDDEN, "draft")
        assert view() == hidden

    def test_a_draft_id_looks_like_a_made_up_one(self, published, fill_draft, fellow_client, people):
        ids = fill_draft()

        def answers(method, path, **json):
            response = fellow_client.request(method, path, json=json)
            return response.status_code, response.json()

        for extra in ({}, {"to_fellow_id": people["Ada"]}, {"to_fellow_id": people["Bo"]},
                      {"to_fellow_id": "nobody"}):
            real = answers("POST", "/api/swaps", shift_id=ids["shift"], **extra)
            assert real == answers("POST", "/api/swaps", shift_id="made-up", **extra)
            assert real == (404, {"detail": "Shift not found"})
        assert answers("POST", f"/api/swaps/{ids['swap']}/cancel") \
            == answers("POST", "/api/swaps/made-up/cancel") \
            == (404, {"detail": "Swap request not found"})
        for shift_id in (ids["shift"], "made-up"):
            assert fellow_client.get("/api/swaps", params={"shift_id": shift_id}).json() \
                == {"swaps": []}
            assert answers("PUT", f"/api/call/shifts/{shift_id}", note="x")[0] == 403

    def test_requests_for_draft_dates_reveal_nothing(self, published, fill_draft, fellow_client,
                                                     people):
        """Fellows ask for days off in a draft month before and after it is filled."""

        def ask():
            body = {"fellow_id": people["Ada"], "start_date": _HIDDEN["start"],
                    "end_date": (HIDDEN_FIRST + timedelta(days=4)).isoformat()}
            found = []
            for path in ("/api/time-off", "/api/call/preferences"):
                made = fellow_client.post(path, json=body)
                assert made.status_code == 201
                url = f"{path}/{made.json()['id']}"
                ended = (fellow_client.post(f"{url}/cancel") if path == "/api/time-off"
                         else fellow_client.delete(url))
                assert ended.status_code == 200
                for answer in (made.json(), ended.json()):
                    found.append({k: v for k, v in answer.items()
                                  if k not in ("id", "created_at", "decided_at")})
            return found

        before = ask()
        fill_draft()
        assert ask() == before

    def test_tally_says_that_it_counts_published_months_only(self, published, fill_draft, client,
                                                             fellow_client):
        fill_draft()
        mine = fellow_client.get("/api/call/tally", params=_YEAR).json()
        assert mine["published_only"] is True and mine["draft_months"] == []
        assert mine["note"].endswith("Counts published months only.")
        full = client.get("/api/call/tally", params=_YEAR).json()
        assert full["published_only"] is False
        assert full["draft_months"] == [{"year": HIDDEN[0], "month": HIDDEN[1]}]
        assert "published months" not in full["note"]

        def total(body):
            return sum(row["weighted_points"] for row in body["fellows"])

        open_only = client.get("/api/call/tally", params=_OPEN).json()
        assert total(mine) == total(open_only) < total(full)
        # Ada worked the last of February and, in the draft, the first of March.
        warned = {row["name"]: {w["code"] for w in row["warnings"]} for row in full["fellows"]}
        assert "back_to_back" in warned["Ada"]
        shown = fellow_client.get("/api/call/tally", params=_OPEN).json()["fellows"]
        assert HIDDEN_FIRST.isoformat() not in str(shown)


# ── The filter itself ─────────────────────────────────
class TestFilter:
    @pytest.mark.parametrize("role,count", [
        ("chief", 1), ("system", 1), ("fellow", 0), ("anonymous", 0), ("someone new", 0)])
    def test_only_the_chief_and_the_system_see_drafts(self, api, db_session, role, count):
        api.shift(HIDDEN_FIRST, "Ada")
        api.month(HIDDEN, "draft")
        db_session.expire_all()
        token = current_actor_role.set(role)
        try:
            assert db_session.query(CallShift).count() == count
            assert len(db_session.query(CallShift.date).all()) == count
            assert len(crud_call.shift_facts(db_session)) == count
            assert db_session.query(CallMonth).count() == count
        finally:
            current_actor_role.reset(token)

    def test_a_week_is_hidden_when_any_of_its_days_is(self, api, fellow_client):
        weeks = [HIDDEN_FIRST - timedelta(days=HIDDEN_FIRST.weekday() + 7 * k) for k in (2, 1, 0)]
        weeks.append(next_weekday(HIDDEN_LAST + timedelta(days=1), 0))
        for monday in weeks:
            api.backup(monday, "Ada")
        api.month(HIDDEN, "draft")
        shown = {w["week_start"] for w in
                 fellow_client.get("/api/call/backup-weeks").json()["weeks"]}
        assert shown == {
            monday.isoformat() for monday in weeks
            if monday + timedelta(days=6) < HIDDEN_FIRST or monday > HIDDEN_LAST}
        assert 0 < len(shown) < len(weeks)

    def test_a_run_over_several_months_is_hidden_while_one_is_a_draft(self, api, fellow_client):
        run_id = api.fill(OPEN_LAST - timedelta(days=3), HIDDEN_LAST + timedelta(days=3))["run_id"]

        def runs():
            return [r["id"] for r in fellow_client.get("/api/call/autofill/runs").json()["runs"]]

        assert runs() == [run_id]
        api.month(HIDDEN, "draft")
        assert runs() == []

    def test_a_debt_repaid_in_a_draft_month_is_still_owed(self, api, client, fellow_client,
                                                          people):
        covered = api.shift(OPEN_MONDAY, "Ada")
        debt = api.call("POST", f"/api/call/shifts/{covered['id']}/cover",
                        coverer_fellow_id=people["Bo"])["payback"]
        api.month(HIDDEN, "draft")

        def seen():
            return [fellow_client.get("/api/call/paybacks", params=params).text
                    for params in ({}, {"status": "owed"}, {"status": "repaid"},
                                   {"fellow_id": people["Ada"]})]

        owed = seen()
        repay = api.shift(HIDDEN_MONDAY, "Bo")
        done = api.call("POST", f"/api/call/paybacks/{debt['id']}/apply", shift_id=repay["id"])
        assert done["payback"]["draft"] is True and done["shift"]["draft"] is True
        assert done["payback"]["repay_draft"] is True
        # Word for word what a fellow read before: owed, and nothing about a repayment.
        assert seen() == owed
        body = fellow_client.get("/api/call/paybacks").json()
        row, = body["paybacks"]
        assert (row["status"], row["repay_shift_id"], row["repay_date"], row["settled_at"],
                row["draft"], row["repay_draft"]) == ("owed", None, None, None, False, False)
        assert {b["name"]: (b["owes_total"], b["is_owed_total"]) for b in body["balances"]} == {
            "Ada": (1, 0), "Bo": (0, 1), "Cy": (0, 0), "Dee": (0, 0)}
        # The chief sees it settled.
        mine = client.get("/api/call/paybacks").json()
        assert [(p["status"], p["repay_date"]) for p in mine["paybacks"]] == [
            ("repaid", HIDDEN_MONDAY.isoformat())]
        assert sum(b["owes_total"] for b in mine["balances"]) == 0
        # The covered shift itself is published and keeps its credit.
        assert [s["credit_fellow_name"] for s in shifts_of(fellow_client)] == ["Ada"]

        api.month(HIDDEN, "published")
        row, = fellow_client.get("/api/call/paybacks").json()["paybacks"]
        assert (row["status"], row["repay_shift_id"], row["repay_date"]) == (
            "repaid", repay["id"], HIDDEN_MONDAY.isoformat())

    def test_a_debt_covered_in_a_draft_month_is_hidden(self, api, client, fellow_client, people):
        """Also when it is repaid in a month that fellows can see."""
        covered = api.shift(HIDDEN_MONDAY, "Ada")
        debt = api.call("POST", f"/api/call/shifts/{covered['id']}/cover",
                        coverer_fellow_id=people["Bo"])["payback"]
        api.month(HIDDEN, "draft")
        assert fellow_client.get("/api/call/paybacks").json()["paybacks"] == []
        repay = api.shift(OPEN_MONDAY, "Bo")
        api.call("POST", f"/api/call/paybacks/{debt['id']}/apply", shift_id=repay["id"])
        body = fellow_client.get("/api/call/paybacks").json()
        assert body["paybacks"] == []
        assert sum(b["owes_total"] for b in body["balances"]) == 0


# ── Reasons ───────────────────────────────────────────
class TestReasons:
    DAY = OPEN_MONDAY + timedelta(days=1)

    def _reason(self, who, day=DAY):
        return shifts_of(who, start=day.isoformat(), end=day.isoformat())[0]["reason"]

    def test_hidden_while_it_counts_a_draft_month(self, api, client, fellow_client):
        api.month(HIDDEN, "draft")
        api.shift(HIDDEN_SATURDAY, "Ada", "weekend_call")
        api.fill(self.DAY, self.DAY)
        reason = self._reason(client)
        assert "team average 0.5" in reason  # 2 draft points over four fellows
        assert self._reason(fellow_client) is None
        api.month(HIDDEN, "published")
        assert self._reason(fellow_client) == reason
        api.month(HIDDEN, "draft")
        assert self._reason(fellow_client) is None

    def test_shown_when_drafts_came_later_or_play_no_part(self, api, client, fellow_client):
        api.shift(OPEN_FIRST, "Ada")
        api.fill(self.DAY, self.DAY)
        api.month(HIDDEN, "draft")
        api.shift(HIDDEN_FIRST, "Ada")
        assert self._reason(fellow_client) == self._reason(client) is not None

    def test_one_fill_over_two_months_with_one_published(self, api, client, fellow_client):
        """"After it" counts the whole fill, March included."""
        api.fill(OPEN_LAST - timedelta(days=6), HIDDEN_FIRST + timedelta(days=6),
                 keep_as_draft=True)
        api.month(OPEN, "published")
        shown = shifts_of(fellow_client)
        assert shown and {s["reason"] for s in shown} == {None}
        assert all(s["reason"] for s in shifts_of(client))
        api.month(HIDDEN, "published")
        assert all(s["reason"] for s in shifts_of(fellow_client))

    def test_a_holiday_reason_also_rests_on_the_year_before(self, api, client, fellow_client,
                                                            db_session):
        db_session.add(Holiday(date=self.DAY, name="Midwinter Day"))
        db_session.commit()
        api.call("POST", "/api/call/autofill/apply", assignments=[{
            "date": self.DAY.isoformat(), "shift_type_key": "holiday",
            "fellow_id": client.get("/api/fellows").json()["fellows"][0]["id"]}])
        assert self._reason(fellow_client)
        api.month((YEAR - 1, 2), "draft")
        assert self._reason(fellow_client) is None

    def test_a_reason_without_its_span_is_not_shown(self, api, fellow_client, db_session):
        api.shift(self.DAY, "Ada")
        db_session.query(CallShift).one().reason = "Before this fill: 9 points."
        db_session.commit()
        assert self._reason(fellow_client) is None

    def test_reading_never_erases_it(self, api, client, fellow_client, people):
        api.month(HIDDEN, "draft")
        api.shift(HIDDEN_SATURDAY, "Ada", "weekend_call")
        shift = api.fill(self.DAY, self.DAY)["shifts"][0]
        assert fellow_client.post("/api/swaps", json={"shift_id": shift["id"]}).status_code == 201
        assert self._reason(client) == shift["reason"]


# ── Months and keep_as_draft ──────────────────────────
class TestMonths:
    def test_no_row_means_published(self, client, people):
        months = client.get("/api/call/months", params=_YEAR).json()["months"]
        assert [(m["year"], m["month"]) for m in months] == [
            (YEAR - 1, m) for m in range(7, 13)] + [(YEAR, m) for m in range(1, 7)]
        assert {m["status"] for m in months} == {"published"}

    def test_counts_and_status(self, client, api):
        api.shift(HIDDEN_FIRST, "Ada")
        api.backup(HIDDEN_FIRST - timedelta(days=HIDDEN_FIRST.weekday()), "Bo")
        assert api.month(HIDDEN, "draft") == {
            "year": HIDDEN[0], "month": HIDDEN[1], "status": "draft",
            "shift_count": 1, "backup_week_count": 1}
        listed = client.get("/api/call/months", params=_HIDDEN).json()["months"]
        assert [m["status"] for m in listed] == ["draft"]

    def test_default_is_one_academic_year(self, client, people):
        assert len(client.get("/api/call/months").json()["months"]) == 12

    @pytest.mark.parametrize("path,body", [
        (f"{YEAR}/13", {"status": "draft"}), (f"{YEAR}/0", {"status": "draft"}),
        ("1999/5", {"status": "draft"}), (f"{YEAR}/3", {"status": "hidden"}), (f"{YEAR}/3", {})])
    def test_bad_input(self, client, path, body):
        assert client.put(f"/api/call/months/{path}", json=body).status_code == 422

    def test_reversed_range(self, client):
        assert client.get("/api/call/months", params={
            "start": _HIDDEN["end"], "end": _HIDDEN["start"]}).status_code == 422

    def test_chief_only(self, fellow_client):
        assert fellow_client.get("/api/call/months").status_code == 403
        response = fellow_client.put(f"/api/call/months/{YEAR}/3", json={"status": "published"})
        assert response.status_code == 403

    def test_changes_are_audited_once(self, client, api):
        for status in ("published", "draft", "draft", "published"):
            api.month(HIDDEN, status)
        entries = client.get("/api/audit", params={"entity": "call_month"}).json()["entries"]
        assert [(e["entity_id"], e["before"]["status"], e["after"]["status"])
                for e in reversed(entries)] == [
            (f"{YEAR}-03", "published", "draft"), (f"{YEAR}-03", "draft", "published")]


class TestKeepAsDraft:
    START, END = HIDDEN_MONDAY, HIDDEN_MONDAY + timedelta(days=2)

    def test_fills_an_empty_month_unseen(self, api, client, fellow_client):
        done = api.fill(self.START, self.END, keep_as_draft=True)
        assert done["draft_months"] == [{"year": HIDDEN[0], "month": HIDDEN[1]}]
        assert [s["draft"] for s in done["shifts"]] == [True] * 3
        assert len(shifts_of(client)) == 3 and shifts_of(fellow_client) == []
        audited = client.get("/api/audit", params={"entity": "call_month"}).json()["entries"]
        assert [e["after"]["status"] for e in audited] == ["draft"]

    def test_never_hides_a_month_with_visible_shifts(self, api, client, fellow_client):
        api.shift(HIDDEN_FIRST, "Ada")
        refused = api.fill(OPEN_LAST, self.END, 409, keep_as_draft=True)
        assert f"March {YEAR}" in refused["detail"] and "February" not in refused["detail"]
        # Nothing was written, and February did not become a draft either.
        assert len(shifts_of(fellow_client)) == len(shifts_of(client)) == 1
        assert client.get("/api/call/autofill/runs").json()["runs"] == []
        assert client.get("/api/audit", params={"entity": "call_month"}).json()["total"] == 0

    def test_a_month_that_is_a_draft_already_may_have_shifts(self, api, fellow_client):
        api.shift(HIDDEN_FIRST, "Ada")
        api.month(HIDDEN, "draft")
        assert api.fill(self.START, self.END, keep_as_draft=True)["created"] == 3
        assert shifts_of(fellow_client) == []

    def test_off_publishes_nothing_that_is_a_draft(self, api, fellow_client):
        api.month(HIDDEN, "draft")
        done = api.fill(OPEN_LAST, self.END)
        assert done["draft_months"] == [{"year": HIDDEN[0], "month": HIDDEN[1]}]
        assert {s["date"] for s in shifts_of(fellow_client)} <= {OPEN_LAST.isoformat()}

    def test_off_by_default(self, api, fellow_client):
        assert api.fill(self.START, self.END)["draft_months"] == []
        assert len(shifts_of(fellow_client)) == 3

    def test_preview_lists_the_months(self, api):
        api.shift(OPEN_FIRST, "Ada")
        api.month(HIDDEN, "draft")
        body = api.call("POST", "/api/call/autofill", start=OPEN_LAST.isoformat(),
                        end=self.END.isoformat())
        assert [(m["month"], m["status"], m["shift_count"]) for m in body["months"]] == [
            (2, "published", 1), (3, "draft", 0)]

    def test_undo_of_a_draft_run(self, api, client, fellow_client):
        done = api.fill(self.START, self.END, keep_as_draft=True)
        runs = client.get("/api/call/autofill/runs").json()["runs"]
        assert [r["draft"] for r in runs] == [True]
        assert api.undo(done["run_id"]) == {"deleted": 3, "kept": []}
        assert shifts_of(client) == []
        assert fellow_client.get("/api/call/autofill/runs").json()["runs"] == []
        # The month stays a draft: a second attempt is hidden as well.
        assert api.fill(self.START, self.END)["draft_months"]
        assert shifts_of(fellow_client) == []

    def test_fairness_counts_drafts_for_the_chief(self, api, client):
        """A fill after a draft one must not give the same people the shifts again."""
        first = api.fill(self.START, self.END, keep_as_draft=True)
        busy = {s["fellow_id"] for s in first["shifts"]}
        assert len(busy) == 3
        later = self.START + timedelta(days=21)
        body = api.call("POST", "/api/call/autofill", start=later.isoformat(),
                        end=later.isoformat(), shift_type_keys=["weeknight"])
        assert body["assignments"][0]["fellow_id"] not in busy
        assert sum(row["history_points"] for row in body["balance"]) == 3

    def test_export_name_warns_the_chief(self, api, client, fellow_client):
        api.fill(self.START, self.END, keep_as_draft=True)
        names = [who.get("/api/call/export.csv").headers["content-disposition"]
                 for who in (client, fellow_client)]
        assert names == ["attachment; filename=call-shifts-with-drafts.csv",
                         "attachment; filename=call-shifts.csv"]
