"""Upgrading a database of the first version: nothing is lost, nothing old is touched."""

import sqlite3
from contextlib import closing

import pytest
from sqlalchemy import text

import models
from helpers import migrate

BASELINE = "05331491353b"
KINDS = ["journal_club", "mm", "didactic", "board_review", "meeting", "deadline", "other"]
STAMP = "2026-08-01 10:00:00.000000"


@pytest.fixture
def old(tmp_path):
    """A database at the baseline, with one of everything."""
    path = tmp_path / "app.db"
    migrate(f"sqlite:///{path}", BASELINE)
    with closing(sqlite3.connect(path)) as db:
        db.executemany("insert into fellows (id, name, role, active, created_at) values (?,?,?,?,?)", [
            ("ada", "Ada", "fellow", 1, STAMP), ("bo", "Bo", "fellow", 0, STAMP),
            ("cy", "Cy Young", "attending", 1, STAMP)])
        db.executemany(
            "insert into articles (id, title, abstract, status, created_at, updated_at) values (?,?,?,?,?,?)",
            [(f"a{n}", f"Article {n}", "x", "in_pool", STAMP, STAMP) for n in (1, 2, 3)])
        db.executemany("insert into presentations values (?,?,?,?,?,?)", [
            ("p1", "a1", "Ada", "2026-09-03", STAMP, None),
            ("p2", None, "Bo", "2026-09-17", STAMP, "2026-09-01 08:00:00.000000"),
            ("p3", "a2", "Dr. Gone", "2026-10-01", STAMP, None),
            ("p4", None, "  cy  YOUNG ", "2026-10-15", STAMP, None),
            # The same day as an event: one meeting entered twice ...
            ("p5", "a3", "Ada", "2026-10-29", STAMP, None),
            # ... but not when the event names somebody else,
            ("p6", None, "Ada", "2026-11-12", STAMP, None),
            # or when two people present that day.
            ("p7", None, "Ada", "2026-11-26", STAMP, None),
            ("p8", None, "Bo", "2026-11-26", STAMP, None),
        ])
        event = "insert into events values (?,?,?,?,?,?,?,?,?)"
        db.executemany(event, [
            (f"k-{kind}", "2026-12-0%d" % (n + 1), "12:30:00.000000", f"One {kind}", kind,
             "ada", "Room 4", f"Note {kind}", STAMP) for n, kind in enumerate(KINDS)])
        db.executemany(event, [
            ("e5", "2026-10-29", "12:00:00.000000", "Fall journal club", "journal_club", None,
             "Library", "Bring lunch", STAMP),
            ("e6", "2026-11-12", None, "Guest", "journal_club", "cy", None, None, STAMP),
            ("e7", "2026-11-26", None, "Holiday club", "journal_club", None, None, None, STAMP),
            ("r1", "2026-09-07", "07:00:00.000000", "Radiology rounds", "other", None, "B1", None, STAMP),
            ("r2", "2026-09-14", "07:00:00.000000", "radiology  Rounds", "other", None, "B1", None, STAMP),
            ("m1", "2026-09-08", None, "Lab meeting", "meeting", "bo", None, None, STAMP),
            ("m2", "2026-09-15", None, "Lab meeting", "meeting", None, None, None, STAMP),
            ("d1", "2026-09-09", None, "Abstracts due", "deadline", None, None, None, STAMP),
            ("d2", "2026-09-16", None, "Abstracts due", "deadline", None, None, None, STAMP),
            # The name of a series that exists already.
            ("x1", "2026-09-10", None, "Journal Club", "other", None, None, None, STAMP),
            ("x2", "2026-09-11", None, "Journal Club", "other", None, None, None, STAMP),
        ])
        db.commit()
    return path


def read(path, sql, *args):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(sql, args).fetchall()


def legacy(path):
    """The old tables, byte for byte: definitions, indexes and rows."""
    return {
        name: (read(path, "select type, name, sql from sqlite_master where tbl_name = ? "
                          "order by name", name),
               read(path, f"select rowid, * from {name} order by rowid"))
        for name in sorted(models.LEGACY_TABLES)}


def upgrade(path):
    migrate(f"sqlite:///{path}", "head")


SESSIONS = """
    select s.id, c.name, s.kind, s.date, s.start_time, s.location, s.title, s.note,
           p.fellow_id, p.name, a.article_id, s.created_at, s.updated_at
    from conference_sessions s
    left join conference_series c on c.id = s.series_id
    left join conference_presenters p on p.session_id = s.id
    left join conference_session_articles a on a.session_id = s.id
"""


def sessions(path):
    return {row[0]: row[1:] for row in read(path, SESSIONS)}


def test_the_old_tables_are_identical_afterwards(old):
    before = legacy(old)
    assert len(before["presentations"][1]) == 8 and len(before["events"][1]) == 18
    upgrade(old)
    assert legacy(old) == before
    # A second start changes nothing either.
    after = sessions(old)
    upgrade(old)
    assert (legacy(old), sessions(old)) == (before, after)


def test_every_event_is_a_session_with_all_its_details(old):
    upgrade(old)
    found = sessions(old)
    for id_, day, start, title, kind, presenter, location, note, created in read(
            old, "select * from events"):
        row = found[id_]
        assert (row[2], row[3], row[4], row[5], row[6], row[10]) == (
            day, start, location, title, note, created), id_
        if id_ != "e5":
            assert row[7] == presenter
        assert (row[0] is None) == (row[1] is not None)
        if row[0] is None:
            assert row[1] == kind


def test_every_presentation_is_a_session(old):
    upgrade(old)
    found = sessions(old)
    people = {"Ada": "ada", "Bo": "bo", "  cy  YOUNG ": "cy"}
    for id_, article, name, day, assigned, swapped in read(old, "select * from presentations"):
        row = found["e5" if id_ == "p5" else id_]
        assert (row[0], row[2], row[9]) == ("Journal Club", day, article), id_
        assert (row[7], row[8]) == ((people[name], None) if name in people else (None, name))
        if id_ != "p5":
            assert (row[10], row[11]) == (assigned, swapped)


def test_one_meeting_entered_twice_becomes_one_session(old):
    upgrade(old)
    found = sessions(old)
    assert "p5" not in found
    assert found["e5"][3:10] == (
        "12:00:00.000000", "Library", "Fall journal club", "Bring lunch", "ada", None, "a3")
    # Different presenters, or more than one: all of them stay.
    assert {"p6", "e6", "p7", "p8", "e7"} <= set(found)
    assert len(found) == 8 + 18 - 1


def test_series(old):
    upgrade(old)
    rows = read(old, "select name, template, trainees_can_edit, trainees_can_schedule, "
                     "articles_enabled, recurrence, presenters_per_session, start_time "
                     "from conference_series order by name")
    assert [row[:7] for row in rows] == [
        ("Board Review", "board_review", 0, 0, 0, "none", 1),
        ("Didactics", "didactic", 0, 0, 0, "none", 1),
        ("Journal Club", "journal_club", 1, 0, 1, "none", 1),  # dates are for the chief
        ("Journal Club (2)", "blank", 0, 0, 0, "none", 0),
        ("Lab meeting", "research_meeting", 0, 0, 0, "none", 1),
        ("Morbidity and Mortality", "mm", 0, 0, 0, "none", 1),
        ("Radiology rounds", "blank", 0, 0, 0, "none", 0),
    ]
    assert dict((row[0], row[7]) for row in rows)["Radiology rounds"] == "07:00:00.000000"
    # Single meetings and others, and every deadline, belong to no series.
    alone = {id_ for id_, row in sessions(old).items() if row[0] is None}
    assert alone == {"k-meeting", "k-deadline", "k-other", "d1", "d2"}


def test_an_empty_database_gets_no_series(tmp_path):
    path = tmp_path / "app.db"
    migrate(f"sqlite:///{path}", BASELINE)
    upgrade(path)
    assert read(path, "select count(*) from conference_series") == [(0,)]


def test_presentations_alone_make_the_journal_club(tmp_path):
    path = tmp_path / "app.db"
    migrate(f"sqlite:///{path}", BASELINE)
    with closing(sqlite3.connect(path)) as db:
        db.execute("insert into presentations values ('p', null, 'Ada', '2026-09-03', ?, null)", (STAMP,))
        db.commit()
    upgrade(path)
    assert sessions(path)["p"][0] == "Journal Club"


def test_a_failure_half_way_leaves_the_database_as_it_was(old):
    """And so the next start can try again."""
    with closing(sqlite3.connect(old)) as db:
        # Same id in both tables cannot be copied twice.
        db.execute("insert into presentations values ('d1', null, 'Ada', '2027-01-07', ?, null)", (STAMP,))
        db.commit()
    before = legacy(old)
    with pytest.raises(Exception):
        upgrade(old)
    assert legacy(old) == before
    assert read(old, "select version_num from alembic_version") == [(BASELINE,)]
    assert read(old, "select name from sqlite_master where name like 'conference%'") == []
    with closing(sqlite3.connect(old)) as db:
        db.execute("delete from presentations where id = 'd1'")
        db.commit()
    upgrade(old)
    assert len(sessions(old)) == 25


@pytest.mark.parametrize("statement", [
    "select * from events", "delete from presentations", "update events set title = ''"])
def test_every_test_would_notice_the_app_using_an_old_table(db_session, statement):
    """conftest.py refuses such statements on the app's own connection."""
    with pytest.raises(AssertionError, match="old table"):
        db_session.execute(text(statement))
