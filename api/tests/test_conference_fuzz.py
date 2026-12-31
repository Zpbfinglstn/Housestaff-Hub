"""Long random series of changes: nothing a person entered may ever get lost.

Every filled-in session carries a unique topic. Whatever the chief does to the
rule, the dates or the order, each topic must be there exactly once afterwards,
and a date the chief deleted or cancelled must not quietly come back.
"""

import random
from datetime import timedelta

import pytest

from crud import conferences as crud
from test_conferences import TODAY, _today, chief, people  # noqa: F401 - fixtures


@pytest.mark.parametrize("seed", range(12))
def test_nothing_filled_in_is_ever_lost(chief, people, db_session, seed):  # noqa: F811
    rng = random.Random(seed)
    series = chief.series(start_date=(TODAY - timedelta(days=30)).isoformat())
    url = f"/series/{series['id']}"
    topics, undoable = set(), []

    def sessions():
        return chief.sessions(series, end="2027-06-30")

    def some(rows):
        return rng.choice(rows[:20])

    def call(method, path, **body):
        """Refusals are fine; anything else than an answer is not."""
        response = chief.client.request(method, "/api/conferences" + path, json=body)
        assert response.status_code in (200, 201, 409, 422), response.text
        return response.json() if response.status_code < 300 else None

    def day(first=0, last=200):
        return (TODAY + timedelta(days=rng.randint(first, last))).isoformat()

    for step in range(45):
        rows = sessions()
        scheduled = [row for row in rows if row["status"] == "scheduled"]
        action = rng.choice(["fill", "fill", "fill", "move", "cancel", "restore", "delete", "add",
                             "rule", "rule", "here", "push", "push", "undo", "top up"])
        gone = None
        if action == "fill" and scheduled:
            row = some(scheduled)
            if row["title"] is None:
                topics.add(f"T{step}")
                assert call("PUT", f"/sessions/{row['id']}", title=f"T{step}",
                            presenters=[{"fellow_id": rng.choice(list(people.values()))}])
        elif action == "move" and rows:
            call("PUT", f"/sessions/{some(rows)['id']}", date=day())
        elif action == "cancel" and scheduled:
            call("PUT", f"/sessions/{some(scheduled)['id']}", status="cancelled")
        elif action == "restore" and rows:
            call("PUT", f"/sessions/{some(rows)['id']}", status="scheduled")
        elif action == "delete" and rows:
            row = some(rows)
            call("DELETE", f"/sessions/{row['id']}")
            topics.discard(row["title"])
            gone = row["rule_date"]
        elif action == "add":
            call("POST", "/sessions", series_id=series["id"], dates=[day() for _ in range(3)])
        elif action == "rule":
            call("PUT", url, **rng.choice([
                {"weekday": rng.randint(0, 6)}, {"interval_weeks": rng.randint(1, 12)},
                {"recurrence": "monthly", "month_week": rng.choice([1, 2, 3, 4, -1])},
                {"recurrence": "weekly", "start_date": day(0, 20)}, {"recurrence": "none"},
                {"end_date": day(60, 300)}, {"end_date": None}, {"start_time": "07:30"},
                {"weekday": rng.randint(0, 6), "apply_from": day(0, 60)}]))
        elif action == "here" and scheduled:
            call("POST", f"/sessions/{some(scheduled)['id']}/from-here", date=day())
        elif action == "push" and scheduled:
            row = some(scheduled)
            body = rng.choice([{}, {"new_date": day()}, {"extra_date": "2027-06-20"}])
            plan = call("POST", f"/sessions/{row['id']}/push-back/preview", **body)
            if plan and not plan["needs_date"]:
                done = call("POST", f"/sessions/{row['id']}/push-back", plan_id=plan["plan_id"], **body)
                assert [s["date"] for s in done["sessions"]] == [m["to_date"] for m in plan["moves"]]
                if done["push"]:
                    undoable.append(done["push"]["id"])
        elif action == "undo" and undoable:
            call("POST", f"/push-backs/{undoable.pop()}/undo")
        elif action == "top up":
            db_session.expire_all()
            crud.top_up(db_session, TODAY + timedelta(days=rng.randint(0, 150)))

        everything = chief.sessions(series)
        found = sorted(row["title"] for row in everything if row["title"])
        assert found == sorted(topics), (step, action)
        rule_dates = [row["rule_date"] for row in everything if row["rule_date"]]
        assert len(rule_dates) == len(set(rule_dates))
        if gone:
            assert gone not in rule_dates
