"""Training levels that go up every year, adding many people, and deleting."""

import sqlite3
from contextlib import closing
from datetime import date

import pytest
from sqlalchemy import Column, ForeignKey, String, Table

from crud import fellows as crud_fellows
from database import Base, SessionLocal
from helpers import migrate
from models import AuditLog, Fellow
from services import clock, people
from services.startup import run_startup

STAMP = "2026-08-01 10:00:00.000000"


@pytest.fixture
def on(monkeypatch):
    """Set the program's date."""
    def move(day):
        monkeypatch.setattr(clock, "today", lambda: date.fromisoformat(day))

    move("2026-12-29")
    return move


def add(client, name="Ada", level=1, **more):
    response = client.post("/api/fellows", json={"name": name, "training_year": level, **more})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def person(client, name="Ada"):
    return next(p for p in client.get("/api/fellows").json()["fellows"] if p["name"] == name)


def setting(client, key, value, status=200):
    response = client.put(f"/api/settings/{key}", json={"value": value})
    assert response.status_code == status, response.text


# ── Levels ────────────────────────────────────────────
class TestLevels:
    def test_up_one_every_first_of_july(self, client, on):
        add(client)
        for day, level in [("2027-06-30", 1), ("2027-07-01", 2), ("2028-06-30", 2), ("2029-07-01", 4)]:
            on(day)
            assert person(client)["training_year"] == level, day

    def test_nobody_without_a_level_gets_one(self, client, on):
        add(client, level=None)
        on("2030-01-01")
        assert person(client)["training_year"] is None

    def test_a_correction_counts_from_the_day_it_is_made(self, client, on):
        """Ada repeats her first year; Bo starts off cycle."""
        ada, bo = add(client), add(client, "Bo", 2)
        on("2027-07-02")
        client.put(f"/api/fellows/{ada}", json={"training_year": 1})
        client.put(f"/api/fellows/{bo}", json={"training_year": 2})
        on("2028-06-30")
        assert (person(client)["training_year"], person(client, "Bo")["training_year"]) == (1, 2)
        on("2028-07-01")
        assert (person(client)["training_year"], person(client, "Bo")["training_year"]) == (2, 3)

    def test_saving_the_form_again_changes_nothing(self, client, on, db_session):
        ada = add(client)
        on("2027-09-01")
        client.put(f"/api/fellows/{ada}", json={"name": "Ada", "active": True, "training_year": 2})
        row = db_session.get(Fellow, ada)
        assert (row.training_year, row.training_year_as_of) == (1, date(2026, 12, 29))

    def test_the_change_log_shows_the_level_people_saw(self, client, on):
        ada = add(client)
        on("2027-07-02")
        client.put(f"/api/fellows/{ada}", json={"training_year": 1})
        entry = client.get("/api/audit?entity=fellow&action=update").json()["entries"][0]
        assert (entry["before"]["training_year"], entry["after"]["training_year"]) == (2, 1)
        assert "training_year_as_of" not in entry["after"]

    def test_the_past(self, client, on, db_session):
        ada = db_session.get(Fellow, add(client, level=2))
        days = [date(2026, 7, 1), date(2026, 6, 30), date(2025, 6, 30)]
        assert [people.training_level(ada, day) for day in days] == [2, 1, None]

    def test_another_start_month(self, client, on, db_session):
        add(client, level=2)
        setting(client, "academic_year_start_month", 1)
        assert person(client)["training_year"] == 2  # not two levels up at once
        on("2027-01-01")
        assert person(client)["training_year"] == 3
        # The setting is back after a restart.
        people.use_start_month(7)
        run_startup()
        assert person(client)["training_year"] == 3

    @pytest.mark.parametrize("month", range(1, 13))
    def test_changing_the_month_never_changes_todays_level(self, client, on, month):
        for level in (1, 5):
            add(client, f"P{level}", level)
        on("2028-08-15")
        before = client.get("/api/fellows").json()
        setting(client, "academic_year_start_month", str(month))
        assert client.get("/api/fellows").json() == before

    @pytest.mark.parametrize("key,value", [
        ("academic_year_start_month", 0), ("academic_year_start_month", 13),
        ("academic_year_start_month", ""), ("academic_year_start_month", None),
        ("academic_year_start_month", "July"), ("academic_year_start_month", [7]),
        ("final_training_level", 11), ("final_training_level", "MRN 00482913"),
        ("final_training_level", True), ("shared_fellow_login", "maybe")])
    def test_refused_settings(self, client, key, value):
        response = client.put(f"/api/settings/{key}", json={"value": value})
        assert response.status_code == 422 and "482913" not in response.text


class TestFinishing:
    def test_flagged_and_never_removed(self, client, on):
        ada = add(client, level=3)
        add(client, "Prof", 9, role="attending")
        assert person(client)["finishing"] is False
        setting(client, "final_training_level", 3)
        assert person(client)["finishing"] is False  # still in the last year
        on("2027-07-01")
        found = person(client)
        assert (found["finishing"], found["active"], found["training_year"]) == (True, True, 4)
        assert person(client, "Prof")["finishing"] is False
        # The chief decides: stays another year, or has left.
        client.put(f"/api/fellows/{ada}", json={"training_year": 3})
        assert person(client)["finishing"] is False
        on("2028-07-01")
        assert person(client)["finishing"] is True
        client.put(f"/api/fellows/{ada}", json={"active": False})
        assert person(client)["finishing"] is False

    def test_no_final_level_no_flag(self, client, on):
        add(client, level=10)
        on("2040-07-01")
        assert person(client)["finishing"] is False
        setting(client, "final_training_level", 3)
        assert person(client)["finishing"] is True
        setting(client, "final_training_level", None)
        assert person(client)["finishing"] is False


# ── Adding ────────────────────────────────────────────
class TestBulk:
    def test_a_class_at_once(self, client, on):
        add(client, "Ada")
        body = {"people": [{"name": "Bo  Lee", "training_year": 1}, {"name": " ada "},
                           {"name": "bo lee"}, {"name": "Prof", "role": "attending"}]}
        response = client.post("/api/fellows/bulk", json=body)
        assert response.status_code == 201, response.text
        made = response.json()
        assert [(p["name"], p["role"], p["training_year"]) for p in made["created"]] == [
            ("Bo Lee", "fellow", 1), ("Prof", "attending", None)]
        assert made["already_there"] == [" ada ", "bo lee"]
        log = client.get("/api/audit?entity=fellow").json()["entries"]
        assert log[0]["after"]["count"] == 2 and len(log) == 2

    @pytest.mark.parametrize("bad", [
        {"name": "MRN 00482913"}, {"name": "  "}, {"name": "x", "training_year": 11},
        {"name": "x", "role": "boss"}, {}])
    def test_one_bad_row_adds_nobody(self, client, bad):
        response = client.post("/api/fellows/bulk", json={"people": [{"name": "Good"}, bad]})
        assert response.status_code == 422 and "482913" not in response.text
        assert client.get("/api/fellows").json()["fellows"] == []

    def test_limits_and_role(self, client, fellow_client):
        rows = [{"name": f"P{n}"} for n in range(201)]
        assert client.post("/api/fellows/bulk", json={"people": rows}).status_code == 422
        assert client.post("/api/fellows/bulk", json={"people": []}).status_code == 422
        assert client.post("/api/fellows/bulk", json={"people": rows[:200]}).status_code == 201
        assert fellow_client.post("/api/fellows/bulk", json={"people": rows[:1]}).status_code == 403


# ── Deleting ──────────────────────────────────────────
class TestDelete:
    def test_somebody_added_by_mistake(self, client):
        ada = add(client)
        assert client.delete(f"/api/fellows/{ada}").status_code == 200
        assert client.get("/api/fellows").json()["fellows"] == []
        entry = client.get("/api/audit?entity=fellow&action=delete").json()["entries"][0]
        assert (entry["entity_id"], entry["before"]["name"]) == (ada, "Ada")

    def test_projects_count(self, client):
        ada = add(client)
        client.post("/api/projects", json={"title": "x", "fellow_ids": [ada]})
        refused = client.delete(f"/api/fellows/{ada}")
        assert refused.status_code == 409
        assert refused.json()["detail"].startswith("Ada is still part of: projects. Make")
        assert person(client)["active"] is True  # the check itself changes nothing

    def test_every_table_that_points_at_people_is_checked(self, client, db_session):
        """A table added later counts without anybody thinking of it."""
        ada = add(client)
        table = Table("later_things", Base.metadata, Column("id", String(36), primary_key=True),
                      Column("who_id", String(36), ForeignKey("fellows.id")))
        try:
            table.create(db_session.get_bind())
            db_session.execute(table.insert().values(id="x", who_id=ada))
            db_session.commit()
            assert crud_fellows.references(db_session, ada) == ["later things"]
            assert client.delete(f"/api/fellows/{ada}").status_code == 409
        finally:
            db_session.rollback()
            table.drop(db_session.get_bind())
            Base.metadata.remove(table)


# ── The migration ─────────────────────────────────────
def test_the_upgrade_only_adds(tmp_path):
    path = tmp_path / "app.db"
    url = f"sqlite:///{path}"
    migrate(url, "7c1e5a90d2f4")
    with closing(sqlite3.connect(path)) as db:
        db.executemany(
            "insert into fellows (id, name, role, active, training_year, created_at) values (?,?,?,?,?,?)",
            [("ada", "Ada", "fellow", 1, 2, STAMP), ("bo", "Bo", "fellow", 0, None, STAMP)])
        db.execute("insert into audit_log (id, entity, action, actor_role, created_at) "
                   "values ('e', 'fellow', 'create', 'chief', ?)", (STAMP,))
        db.execute("insert into auth_credentials values ('chief', 'hash', 7, ?)", (STAMP,))
        db.commit()

        def content():
            tables = [row[0] for row in db.execute(
                "select name from sqlite_master where type = 'table' and name != 'alembic_version'")]
            found = {}
            for name in tables:
                columns = [row[1] for row in db.execute(f"pragma table_info({name})")]
                rows = [dict(zip(columns, row)) for row in db.execute(f"select * from {name}")]
                found[name] = (columns, rows)
            return found

        before = content()
    migrate(url, "c4d8f21b6e07")
    with closing(sqlite3.connect(path)) as db:
        after = content()
    assert set(after) - set(before) == {"accounts"}
    for name, (columns, rows) in before.items():
        assert after[name][0][:len(columns)] == columns, name
        assert [{key: row[key] for key in columns} for row in after[name][1]] == rows, name
    as_of = {row["id"]: row["training_year_as_of"] for row in after["fellows"][1]}
    assert as_of["ada"] is not None and as_of["bo"] is None
    assert after["audit_log"][1][0]["actor_name"] is None


def test_new_levels_do_not_break_the_log(db_session):
    """Everything logged about a person can be stored as JSON."""
    crud_fellows.create_fellow(db_session, "Ada", training_year=3)
    with SessionLocal() as db:
        assert db.query(AuditLog).filter(AuditLog.entity == "fellow").count() == 1
