from typing import List, Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from crud import accounts as crud_accounts
from crud import conferences as crud_conferences
from crud.conferences import Refused
from database import Base
from models import Account, Fellow
from services import clock, people
from services.audit import _serialize, record_change
from services.call_logic import name_key


def list_fellows(db: Session, role: Optional[str] = None) -> List[Fellow]:
    """List people (all roles by default, or a single role)."""
    query = db.query(Fellow)
    if role is not None:
        query = query.filter(Fellow.role == role)
    return query.order_by(Fellow.role, Fellow.name).all()


def list_people_by_role(db: Session, role: Optional[str] = None) -> List[Fellow]:
    """Alias used by the people pickers; ``role=None`` returns everyone.

    Ordered by role, then name so the board's author dropdown groups by role.
    """
    return list_fellows(db, role)


def get_fellow_by_id(db: Session, fellow_id: str) -> Fellow | None:
    return db.query(Fellow).filter(Fellow.id == fellow_id).first()


def get_fellow_by_name(db: Session, name: str) -> Fellow | None:
    return db.query(Fellow).filter(Fellow.name == name).first()


def _facts(person: Fellow) -> dict:
    """For the change log: the level as everybody sees it, not how it is stored."""
    facts = _serialize(person)
    del facts["training_year_as_of"]
    facts["training_year"] = people.training_level(person, clock.today())
    return facts


def _add(db: Session, name: str, role: str, training_year: Optional[int],
         active: bool = True) -> Fellow:
    person = Fellow(name=name, role=role, active=active)
    people.set_level(person, training_year, clock.today())
    db.add(person)
    db.flush()
    return person


def create_fellow(
    db: Session,
    name: str,
    role: str = "fellow",
    active: bool = True,
    training_year: Optional[int] = None,
) -> Fellow:
    if get_fellow_by_name(db, name):
        raise ValueError(f"'{name}' is already on the people list")
    fellow = _add(db, name, role, training_year, active)
    crud_conferences.adopt_names(db, [fellow])
    db.commit()
    db.refresh(fellow)
    record_change(db, "fellow", "create", after=_facts(fellow))
    return fellow


def create_many(db: Session, wanted: list[dict]) -> tuple[list[Fellow], list[str]]:
    """New people, and the names left out because somebody already has them."""
    known = {name_key(name) for (name,) in db.query(Fellow.name)}
    created, already_there = [], []
    for item in wanted:
        name = " ".join(item["name"].split())
        if name_key(name) in known:
            already_there.append(item["name"])
            continue
        known.add(name_key(name))
        created.append(_add(db, name, item["role"], item["training_year"]))
    crud_conferences.adopt_names(db, created)
    db.commit()
    if created:
        record_change(db, "fellow", "create", after={
            "count": len(created),
            "people": [{"id": person.id, "name": person.name, "role": person.role,
                        "training_year": person.training_year} for person in created]})
    return created, already_there


# Sentinels so an explicit ``null`` in a PUT body can clear a field while an
# omitted one leaves it alone (None alone cannot tell the two apart).
_UNSET = object()


def update_fellow(
    db: Session,
    fellow: Fellow,
    name: Optional[str] = None,
    role: Optional[str] = None,
    active: Optional[bool] = None,
    training_year=_UNSET,
) -> Fellow:
    """Making somebody inactive also ends their own login, at once."""
    before, ended = _facts(fellow), None
    if name is not None and name != fellow.name:
        existing = db.query(Fellow).filter(Fellow.name == name, Fellow.id != fellow.id).first()
        if existing:
            raise ValueError(f"'{name}' is already on the people list")
        if db.query(Account.id).filter(Account.fellow_id == fellow.id).first():
            crud_accounts.refuse_same_name(crud_accounts.names_in_use(db), name, fellow.id)
        fellow.name = name
    if role is not None and role != fellow.role:
        fellow.role = role
    if active is not None:
        fellow.active = active
        if not active:
            ended = crud_accounts.end_access(db, fellow)
    if training_year is not _UNSET:
        people.set_level(fellow, training_year, clock.today())
    db.commit()
    db.refresh(fellow)
    record_change(db, "fellow", "update", entity_id=fellow.id, before=before, after=_facts(fellow))
    crud_accounts.log_end(db, ended)
    return fellow


def use_start_month(db: Session, month: int) -> None:
    """Another start of the academic year. Nobody's level today changes by that.
    Not committed."""
    today = clock.today()
    levels = [(person, people.training_level(person, today)) for person in db.query(Fellow)
              if person.training_year is not None]
    people.use_start_month(month)
    for person, level in levels:
        if level is not None:
            person.training_year, person.training_year_as_of = level, today


# ── Deleting ──────────────────────────────────────────
_KINDS = {
    "autofill_runs": "auto-fill", "backup_weeks": "weekly backup", "call_preferences": "rather-not dates",
    "call_shifts": "call shifts", "conference_presenters": "conferences", "paybacks": "paybacks",
    "project_contributors": "projects", "rotation_aliases": "the call rules",
    "swap_requests": "swap requests", "time_off": "time off",
    "trainee_group_members": "trainee groups",
}


def references(db: Session, fellow_id: str) -> list[str]:
    """Where a person appears, in words. Follows every foreign key, so a new table
    counts without being listed here. A login is not a reason to keep somebody."""
    found = []
    for table in Base.metadata.sorted_tables:
        columns = [column for column in table.columns
                   if any(key.column.table.name == "fellows" for key in column.foreign_keys)]
        if columns and table.name != "accounts" and db.execute(
                select(1).select_from(table).where(or_(*(c == fellow_id for c in columns))).limit(1)
        ).first():
            found.append(_KINDS.get(table.name, table.name.replace("_", " ")))
    return sorted(found)


def delete_fellow(db: Session, fellow: Fellow) -> None:
    """Only while nothing refers to the person; otherwise 409, make them inactive.

    An own login goes with them, and with it its sessions.
    """
    # Take the write lock first: nothing can be added for them after the check.
    db.query(Fellow).filter(Fellow.id == fellow.id).update(
        {"active": Fellow.active}, synchronize_session=False)
    found = references(db, fellow.id)
    if found:
        db.rollback()
        listed = " and ".join(filter(None, [", ".join(found[:-1]), found[-1]]))
        raise Refused(409, f"{fellow.name} is still part of: {listed}. Make this person inactive "
                           "instead, so that the history stays complete")
    before = _facts(fellow)
    db.delete(fellow)
    db.commit()
    record_change(db, "fellow", "delete", entity_id=before["id"], before=before)
