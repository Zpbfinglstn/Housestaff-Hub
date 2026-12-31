import json
from datetime import date, timedelta

from sqlalchemy.orm import Session

from models import RotationSchedule
from services.call_logic import academic_year


def _earlier_entries(replaced: list[RotationSchedule], start: date) -> list[dict]:
    """Entries of the replaced schedules from before the week of ``start``.

    The new file is right about its own weeks and later ones; it says nothing
    about the weeks before it. Kept back to the start of the academic year
    before ``start``, which is as far as any rule looks.
    """
    first = academic_year(academic_year(start)[0] - timedelta(days=1))[0].isoformat()
    monday = (start - timedelta(days=start.weekday())).isoformat()
    return [
        entry
        for row in replaced
        for entry in json.loads(row.earlier_entries_json) + load_payload(row)["entries"]
        if first <= entry["date"] < monday
    ]


def replace_schedule(
    db: Session,
    payload: dict,
    source_filename: str | None = None,
) -> RotationSchedule:
    """Replace the stored schedule with a freshly parsed one.

    ``payload`` is the structure produced by ``services.rotation_parser.parse_rotation_csv``.
    Because only one schedule exists at a time, any existing rows are deleted first.
    The audit log keeps the full previous ``schedule_json`` as ``before`` so a
    mistaken replacement can be re-uploaded from the log.
    """
    from services.audit import record_change

    existing = db.query(RotationSchedule).all()
    before_rows = [
        {
            "id": row.id,
            "month_label": row.month_label,
            "source_filename": row.source_filename,
            "schedule_json": row.schedule_json,
        }
        for row in existing
    ]

    start_date = date.fromisoformat(payload["start_date"])
    end_date = date.fromisoformat(payload["end_date"])
    earlier = _earlier_entries(existing, start_date)

    for row in existing:
        db.delete(row)
    db.flush()

    schedule = RotationSchedule(
        month_label=payload["month_label"],
        year=start_date.year,
        start_date=start_date,
        end_date=end_date,
        schedule_json=json.dumps(payload),
        earlier_entries_json=json.dumps(earlier),
        source_filename=source_filename,
    )
    db.add(schedule)
    db.commit()
    db.refresh(schedule)

    record_change(
        db,
        "rotation",
        "replace" if before_rows else "create",
        entity_id=schedule.id,
        before=before_rows or None,
        after={
            "id": schedule.id,
            "month_label": schedule.month_label,
            "source_filename": schedule.source_filename,
            "schedule_json": schedule.schedule_json,
        },
    )
    return schedule


def get_current_schedule(db: Session) -> RotationSchedule | None:
    """Return the most recently uploaded schedule, if any."""
    return (
        db.query(RotationSchedule)
        .order_by(RotationSchedule.uploaded_at.desc())
        .first()
    )


def load_payload(schedule: RotationSchedule) -> dict:
    """Decode the stored JSON document back into a dict."""
    return json.loads(schedule.schedule_json)


def all_entries(db: Session) -> list[dict]:
    """Entries of the current schedule and of the weeks before it."""
    schedule = get_current_schedule(db)
    if schedule is None:
        return []
    return json.loads(schedule.earlier_entries_json) + load_payload(schedule)["entries"]
