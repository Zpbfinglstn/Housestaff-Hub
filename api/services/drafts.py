"""Draft months: the one place that keeps an unpublished call schedule private.

The chief may keep a month as a draft (``call_months``; no row means
published). Everything dated in it is for the chief alone. That is enforced
here, on the database session, not in the routers: unless the caller is the
chief, every ORM SELECT leaves out the rows below. A draft shift therefore does
not exist for a fellow or for the calendar feed. Lists skip it, sums do not
count it, and its id gives the same 404 as a made-up one.

Each model gets a read-only ``draft`` attribute, computed in SQL together with
the row. It drives the filter and is the marker the chief sees.

- shift: its date is in a draft month
- swap or give-away: its shift is
- payback: the covered date or the covered shift is (hidden), or only the
  repaying shift (see below)
- backup week: any of its seven days is
- auto-fill run: its range touches a draft month

A stored ``CallShift.reason`` quotes points and averages from other months, so
a published shift can give away a draft one. It is blanked on loading while any
month it counted (``reason_from`` to ``reason_to``) is a draft.

A payback is the one row that is altered instead of left out. If only the
repaying shift is in a draft month, the debt itself is public, so a fellow keeps
seeing it as still owed, without the repaying shift or the settlement date.
Filter by status with ``payback_status()``, not with the column.

Adding a table with call dates? Give it a ``draft`` below. Reads that go around
the ORM (``text()``, ``Model.__table__``) are not filtered: do not use them for
call data. ``services/access_policy.py`` imports this module, so no request is
served without it.
"""

from sqlalchemy import Date, and_, case, event, exists, extract, func, or_, select
from sqlalchemy.orm import Session, column_property, with_loader_criteria
from sqlalchemy.orm.attributes import set_committed_value

from models import AutofillRun, BackupWeek, CallMonth, CallShift, Payback, SwapRequest
from services.audit import current_actor_role

DRAFT, PUBLISHED = "draft", "published"

# "system" is code outside a request: startup and the manage commands. Fellows
# and the public feed ("anonymous", whatever cookie comes with it) are not here.
_SEES_DRAFTS = frozenset({"chief", "system"})


def viewer_sees_drafts() -> bool:
    return current_actor_role.get() in _SEES_DRAFTS


# ── What counts as draft ──────────────────────────────
# Plain tables, so that the filter below never applies to its own subqueries.
_months = CallMonth.__table__
_shifts = CallShift.__table__.alias("draft_shifts")


def _month_number(day):
    return extract("year", day) * 12 + extract("month", day)


def _touches_draft(first, last=None):
    """SQL: a month from ``first`` to ``last`` is a draft. False for NULL dates."""
    last = first if last is None else last
    return exists(
        select(_months.c.year).where(
            _months.c.status == DRAFT,
            (_months.c.year * 12 + _months.c.month).between(
                _month_number(first), _month_number(last)),
        )
    ).correlate_except(_months)


def _draft_shift(shift_id):
    return exists(
        select(_shifts.c.id).where(_shifts.c.id == shift_id, _touches_draft(_shifts.c.date))
    ).correlate_except(_shifts)


CallShift.draft = column_property(_touches_draft(CallShift.date))
SwapRequest.draft = column_property(_draft_shift(SwapRequest.shift_id))
_cover_draft = or_(_touches_draft(Payback.covered_date), _draft_shift(Payback.cover_shift_id))
Payback.cover_draft = column_property(_cover_draft)
Payback.repay_draft = column_property(_draft_shift(Payback.repay_shift_id))
Payback.draft = column_property(or_(_cover_draft, _draft_shift(Payback.repay_shift_id)))
BackupWeek.draft = column_property(_touches_draft(
    BackupWeek.week_start, func.date(BackupWeek.week_start, "+6 days", type_=Date)))
AutofillRun.draft = column_property(
    _touches_draft(AutofillRun.start_date, AutofillRun.end_date))
# A reason that does not say what it counted is not shown either.
CallShift.reason_draft = column_property(or_(
    and_(CallShift.reason.is_not(None),
         or_(CallShift.reason_from.is_(None), CallShift.reason_to.is_(None))),
    _touches_draft(CallShift.reason_from, CallShift.reason_to),
))


# ── Enforcement ───────────────────────────────────────
_PUBLISHED_ONLY = [
    with_loader_criteria(model, ~model.draft, include_aliases=True)
    for model in (CallShift, SwapRequest, BackupWeek, AutofillRun)
] + [
    with_loader_criteria(Payback, ~Payback.cover_draft, include_aliases=True),
    # Nor is a fellow told which months are being worked on.
    with_loader_criteria(CallMonth, CallMonth.status != DRAFT, include_aliases=True)
]


@event.listens_for(Session, "do_orm_execute")
def _leave_out_drafts(state) -> None:
    # A column load only refreshes a row that already passed this filter.
    if state.is_select and not state.is_column_load and not viewer_sees_drafts():
        state.statement = state.statement.options(*_PUBLISHED_ONLY)


def payback_status():
    """SQL: the status of a payback as the viewer may know it."""
    if viewer_sees_drafts():
        return Payback.status
    return case((_draft_shift(Payback.repay_shift_id), "owed"), else_=Payback.status)


@event.listens_for(Payback, "load")
@event.listens_for(Payback, "refresh")
def _still_owed(row, *_) -> None:
    if not viewer_sees_drafts() and row.__dict__.get("repay_draft", True):
        for name, value in (("status", "owed"), ("repay_shift_id", None), ("settled_at", None),
                            ("repay_draft", False), ("draft", False)):
            set_committed_value(row, name, value)


@event.listens_for(CallShift, "load")
@event.listens_for(CallShift, "refresh")
def _blank_reason(shift, *_) -> None:
    if not viewer_sees_drafts() and shift.__dict__.get("reason_draft", True):
        set_committed_value(shift, "reason", None)
