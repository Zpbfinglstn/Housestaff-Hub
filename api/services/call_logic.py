"""Pure call/weekend scheduling logic — no DB access (spec: phase 4).

Routers load plain rows and hand them to these functions; everything returns
plain data so the arithmetic can be unit-tested by hand. All functions are
deterministic: the same inputs always produce the same tally, warnings and
autofill proposal (candidate order is an explicit tie-break; sets are never
iterated for output).

Semantics the chief relies on to prove the split is even:

- ``weekend_shifts`` counts shifts dated Sat or Sun.
- ``weekends_worked`` counts *distinct weekends*: a Sat+Sun pair shares one
  key (the Saturday) and counts once.
- ``holiday_shifts`` counts shifts on a date in the holidays table.
- ``delta_from_mean`` is over ALL active fellows, zero-shift included.
- Autofill balance uses the academic year (start month to the month before)
  containing the start date as historical points; the range's own shifts count
  on top.
- Rotation rules (``services/call_rules.py``) reach this module as plain
  ``(fellow, date)`` pairs. ``exempt``: on a rotation that takes no call of
  that day's kind. ``no_call``: a session that blocks that one day.
- A shift is ``(date, type_key, worker)`` or, when it was covered,
  ``(date, type_key, worker, credited)``. Points and every fairness target
  count for the credited fellow; spacing, days off and "worked" counts for the
  worker. A cover is settled in the payback ledger, so counting it for the
  worker as well would repay it twice.
- ``pools`` (``services/call_pools.Pools``) says who may take a type on a day.
  Fair is then what is as even as the pools allow: somebody who carries more
  call that few people may take gets less of the call everybody may take.
  Without pools, or when they shut nobody out, that is the plain mean and every
  number is what it was before pools existed.
"""

import csv
import io
from collections import Counter
from datetime import date, timedelta
from itertools import combinations

# Shift-type day classes (models.ShiftType.days).
WEEKDAY = "weekday"
WEEKEND = "weekend"
HOLIDAY = "holiday"
ANY = "any"
DAY_CLASSES = (WEEKDAY, WEEKEND, HOLIDAY, ANY)

# "Longest rest" for a fellow with no prior shifts at all.
_INF_REST = 10**6

# Shifts this many days outside a range can still break a spacing rule inside
# it (the Saturday of the weekend before a range starting on a Sunday is 8 away).
NEARBY_DAYS = 8

# A half-typed year (0026, 2206) must not create an invisible shift, overflow
# date arithmetic or start a century-long autofill.
FIRST_YEAR, LAST_YEAR = 2000, 2099
EARLIEST, LATEST = date(FIRST_YEAR, 1, 1), date(LAST_YEAR, 12, 31)
MAX_AUTOFILL_DAYS = 366
# Balancing compares shifts pairwise, so there is a limit. It grows with the
# program: 100 a year is call every fourth day. The largest still fits in one apply.
MIN_SLOT_LIMIT, SLOTS_PER_PERSON, MAX_AUTOFILL_SHIFTS = 1500, 100, 5000


def check_call_date(d: date) -> date:
    if not FIRST_YEAR <= d.year <= LAST_YEAR:
        raise ValueError(f"date must be between {FIRST_YEAR} and {LAST_YEAR}")
    return d


# ── Calendar helpers ──────────────────────────────────
def is_weekend(d: date) -> bool:
    return d.weekday() >= 5


def weekend_key(d: date) -> date:
    """The Saturday identifying ``d``'s weekend; a Sunday maps to the day before.

    A Sat+Sun pair therefore shares one key and counts as one weekend.
    """
    return d if d.weekday() == 5 else d - timedelta(days=1)


def day_class(d: date, holidays) -> str:
    """How the calendar sees ``d``: holiday beats weekend beats weekday."""
    if d in holidays:
        return HOLIDAY
    return WEEKEND if is_weekend(d) else WEEKDAY


def type_applies(type_days: str, d: date, holidays) -> bool:
    return type_days == ANY or type_days == day_class(d, holidays)


# The academic year starts on the first of this month. The setting
# ``academic_year_start_month`` moves it; kept in memory like the time zone
# (read at the start and when the chief changes it — one worker is the whole
# app). Training levels move with it: services/people.py reads this value.
DEFAULT_START_MONTH = 7
_START_MONTH = DEFAULT_START_MONTH


def use_start_month(month: int) -> None:
    global _START_MONTH
    _START_MONTH = month


def start_month() -> int:
    return _START_MONTH


def academic_year(start: date) -> tuple[date, date]:
    """The academic year containing ``start``: the first of the start month
    to the last day of the month before it."""
    month = _START_MONTH
    year = start.year if start.month >= month else start.year - 1
    first = date(year, month, 1)
    return first, first.replace(year=year + 1) - timedelta(days=1)


# ── Who a shift counts for ────────────────────────────
def credit_of(shift):
    """``(date, type_key, worker, credited)``; the worker unless it was covered."""
    d, key, worker, *credit = shift
    return d, key, worker, (credit[0] if credit and credit[0] else worker)


def split_by_day(load, fellow_ids, exempt):
    """Each fellow's part of ``load`` (``{date: amount}``), in ``fellow_ids`` order.

    Every day's call is split evenly over the fellows who were not exempt that
    day. So exempt days lower what a fellow owes, for good: the others carried
    those days, and nothing is handed back later. A day on which everybody was
    exempt is split over everybody.
    """
    parts = dict.fromkeys(fellow_ids, 0.0)
    for d in sorted(load):
        on = [fid for fid in fellow_ids if (fid, d) not in exempt] or fellow_ids
        for fid in on:
            parts[fid] += load[d] / len(on)
    return list(parts.values())


def share_pool(fellow_ids, key, d, pools):
    """Those of ``fellow_ids`` who share a shift of this type on this day.

    One that nobody was allowed to take is shared by everybody: the points have
    to go somewhere.
    """
    allowed = pools.eligible(key, d) if pools else None
    if allowed is None:
        return fellow_ids
    return [f for f in fellow_ids if f in allowed] or fellow_ids


# ── Tally + warnings ──────────────────────────────────
def eligibility_warnings(fid, shifts, pools):
    """``shifts``: ``(date, type_key)`` pairs the fellow works or would work."""
    hit = sorted({d for d, key in shifts if pools and not pools.allows(fid, key, d)})
    if not hit:
        return []
    return [{"code": "not_eligible", "message": "Shift outside this person's level or group",
             "dates": [d.isoformat() for d in hit]}]


def blocked_warnings(fid, dates, exempt, no_call):
    """Rotation rules that a manual shift or swap on ``dates`` goes against."""
    found = []
    for code, message, blocked in (
        ("exempt_rotation", "Shift during a rotation that is exempt from call", exempt),
        ("no_call_session", "Shift on a day with a no-call session", no_call),
    ):
        hit = sorted(d for d in dates if (fid, d) in blocked)
        if hit:
            found.append({"code": code, "message": message,
                          "dates": [d.isoformat() for d in hit]})
    return found


def _fellow_warnings(fid, inside, nearby, unavailable,
                     exempt=frozenset(), no_call=frozenset()):
    """Scheduling checks for one fellow — never ACGME compliance claims.

    ``inside`` / ``nearby`` are sets of dates in and just outside the range. A
    pair is reported when at least one of its dates is inside.
    """
    every = inside | nearby

    def pairs(gap):
        found = set()
        for d in inside:
            for other in (d - timedelta(days=gap), d + timedelta(days=gap)):
                if other in every:
                    found.update((d, other))
        return found

    warnings = []

    def warn(code, message, dates):
        if dates:
            warnings.append({"code": code, "message": message,
                             "dates": [d.isoformat() for d in sorted(dates)]})

    warn("back_to_back", "Worked consecutive days", pairs(1))
    warn("frequent", "Call more often than every third day", pairs(2))

    weekends = {weekend_key(d) for d in every if is_weekend(d)}
    flagged = set()
    for sat in {weekend_key(d) for d in inside if is_weekend(d)}:
        for other in (sat - timedelta(days=7), sat + timedelta(days=7)):
            if other in weekends:
                flagged.update((sat, other))
    warn("consecutive_weekends", "Worked consecutive weekends",
         {d for d in every if is_weekend(d) and weekend_key(d) in flagged})

    warn("time_off", "Shift on an approved day off",
         {d for d in inside if (fid, d) in unavailable})
    return warnings + blocked_warnings(fid, inside, exempt, no_call)


def swap_new_warnings(fellow_dates, new_date):
    """The scheduling checks approving a swap onto ``new_date`` would add.

    Reuses :func:`_fellow_warnings` — the same rules the equity tally runs —
    over the receiving fellow's dates with and without ``new_date``, and
    reports only the warnings that appear because of the added date: a
    warning that already held is not reported. ``fellow_dates`` should be the
    fellow's whole schedule, so neighbours outside the month and across the
    academic-year boundary are all seen. Spacing checks only — never an ACGME
    compliance claim, and never a block.
    """

    def signatures(dates):
        return {
            (w["code"], tuple(w["dates"]))
            for w in _fellow_warnings(None, set(dates), set(), frozenset())
        }

    held = signatures(fellow_dates)
    return [
        w
        for w in _fellow_warnings(None, set(fellow_dates) | {new_date}, set(), frozenset())
        if (w["code"], tuple(w["dates"])) not in held
    ]


def compute_tally(fellow_ids, names, shifts, weights, holidays,
                  unavailable=frozenset(), nearby=(),
                  exempt=frozenset(), no_call=frozenset(), make_up_exempt=True,
                  pools=None):
    """Equity tally over ``shifts`` = iterable of ``(date, type_key, fellow_id)``.

    ``weights`` maps type_key → weight (unknown keys weigh 0.0). Every fellow
    in ``fellow_ids`` appears in the output, zero-shift fellows included, so
    ``delta_from_mean`` is over the whole active pool. ``nearby`` shifts lie
    just outside the range: they are never counted, only checked for spacing
    against the shifts inside. ``exempt`` and ``no_call`` hold pairs inside the
    range only; they add warnings and ``exempt_days``, never points. Returns
    one dict per fellow, in ``fellow_ids`` order.

    ``weighted_points`` counts the credited fellow, ``worked_points`` the
    worker. ``expected_points`` is the fair share: the mean, unless exempt days
    are not made up or a type is not open to everybody. Then everybody's share
    is as even as that allows (``fair_parts``). The other ``expected_`` fields
    do the same for the weekend days and the holidays that were worked.
    """
    exempt_days = Counter(fid for fid, _ in exempt)
    credited = {fid: [] for fid in fellow_ids}
    shifts = [credit_of(s) for s in shifts]
    per = {fid: [] for fid in fellow_ids}
    for d, key, fid, credit in shifts:
        if fid in per:
            per[fid].append((d, key))
        if credit in credited:
            credited[credit].append((d, key))
    near = {fid: set() for fid in fellow_ids}
    for d, _, fid, *_ in nearby:
        if fid in near:
            near[fid].add(d)

    rows = []
    total_points = 0.0
    for fid in fellow_ids:
        mine = per[fid]
        by_type = {}
        for _, key in mine:
            by_type[key] = by_type.get(key, 0) + 1
        points = round(sum(weights.get(key, 0.0) for _, key in credited[fid]), 2)
        total_points += points
        rows.append({
            "fellow_id": fid,
            "name": names.get(fid, ""),
            "total": len(mine),
            "by_type": dict(sorted(by_type.items())),
            "weekend_shifts": sum(1 for d, _ in mine if is_weekend(d)),
            "weekends_worked": len({weekend_key(d) for d, _ in mine if is_weekend(d)}),
            "holiday_shifts": sum(1 for d, _ in mine if d in holidays),
            "weighted_points": points,
            "worked_points": round(sum(weights.get(key, 0.0) for _, key in mine), 2),
            "delta_from_mean": 0.0,  # these three are filled in below
            "expected_points": 0.0,
            "delta_from_expected": 0.0,
            "exempt_days": exempt_days[fid],
            "warnings": _fellow_warnings(fid, {d for d, _ in mine}, near[fid], unavailable,
                                         exempt, no_call)
            + eligibility_warnings(fid, mine, pools),
        })

    if make_up_exempt:
        exempt = frozenset()
    in_order = sorted(shifts, key=lambda s: (s[0], s[1]))
    counted = [(d, key) for d, key, _, credit in in_order if credit in credited]
    mean = total_points / len(fellow_ids) if fellow_ids else 0.0
    expected = [mean] * len(rows)
    if shut_out(fellow_ids, counted, pools):
        expected, _ = fair_parts(
            fellow_ids, [(d, key, weights.get(key, 0.0)) for d, key in counted], pools, exempt)
    elif exempt:
        load = Counter()
        for d, key in counted:
            load[d] += weights.get(key, 0.0)
        expected = split_by_day(load, fellow_ids, exempt)

    worked = [(d, key, 1.0) for d, key, fid, _ in in_order if fid in per]
    weekend_days, _ = fair_parts(
        fellow_ids, [shift for shift in worked if is_weekend(shift[0])], pools, exempt)
    holiday_shifts, _ = fair_parts(
        fellow_ids, [shift for shift in worked if shift[0] in holidays], pools, exempt)
    for i, (row, due) in enumerate(zip(rows, expected)):
        row["delta_from_mean"] = round(row["weighted_points"] - mean, 2)
        row["expected_points"] = round(due, 2)
        row["delta_from_expected"] = round(row["weighted_points"] - due, 2)
        row["expected_weekend_shifts"] = round(weekend_days[i], 2)
        row["expected_holiday_shifts"] = round(holiday_shifts[i], 2)
    return rows


def shut_out(fellow_ids, booked, pools) -> bool:
    """Whether any ``(date, type_key)`` was closed to one of the fellows."""
    if not pools:
        return False
    for key, d in dict.fromkeys((key, d) for d, key in booked):
        allowed = pools.eligible(key, d)
        if allowed is not None and not all(f in allowed for f in fellow_ids):
            return True
    return False


_LEVEL_ROUNDS, _LEVEL_CLOSE = 400, 1e-5


def level_out(loads):
    """Share each load among its own people so that everybody's total ends up
    as even as that allows.

    ``loads``: ``{people: amount}``, the people as a frozenset. Returns
    ``{people: {person: part of the amount}}``.

    Ten points only a and b may take and ten anybody of a, b, c, d may take:
    five each, with a and b doing the first ten and c and d the others. Were
    the first twenty points, a and b would have ten each, and c and d five
    each: whoever carries more than the common level already gets nothing on top.

    People with the same possibilities get the same. Each load in turn is
    poured onto whoever has least so far; repeated, that settles on the one
    most even set of totals.
    """
    order = sorted(loads, key=lambda people: (len(people), sorted(people)))
    alike = {}
    for person in sorted(frozenset().union(*order)):
        alike.setdefault(tuple(c for c, people in enumerate(order) if person in people),
                         []).append(person)
    groups = list(alike.values())
    sizes = [len(group) for group in groups]
    inside = [[g for g, which in enumerate(alike) if c in which] for c in range(len(order))]
    part = [{g: loads[people] / len(people) for g in inside[c]} for c, people in enumerate(order)]
    total = [sum(part[c][g] for c in which) for g, which in enumerate(alike)]
    for _ in range(_LEVEL_ROUNDS if len(order) > 1 else 0):
        moved = 0.0
        for c, people in enumerate(order):
            without = sorted((total[g] - part[c][g], g) for g in inside[c])
            level, count, below = 0.0, 0, 0.0
            for base, g in without:
                if count and base >= level:
                    break
                count, below = count + sizes[g], below + sizes[g] * base
                level = (loads[people] + below) / count
            for base, g in without:
                new = max(0.0, level - base)
                moved = max(moved, abs(new - part[c][g]))
                part[c][g], total[g] = new, base + new
        if moved < _LEVEL_CLOSE:
            break
    return {people: {person: part[c][g] for g in inside[c] for person in groups[g]}
            for c, people in enumerate(order)}


def fair_parts(fellow_ids, booked, pools, exempt=frozenset()):
    """What everybody's total should be for ``booked``: ``(date, type_key, amount)``.

    As even as the pools allow (``level_out``). A day somebody was exempt goes
    to the others of its pool, in the proportion they share it otherwise, and
    is not made up. Returns the totals in ``fellow_ids`` order, and
    ``share(date, type_key)``: ``{person: fraction}`` without the exemptions.
    """
    ids, people_for = list(fellow_ids), {}

    def people_of(d, key):
        allowed = pools.eligible(key, d) if pools else None
        if allowed not in people_for:
            people_for[allowed] = frozenset(share_pool(ids, key, d, pools))
        return people_for[allowed]

    loads = {}
    for d, key, amount in booked:
        people = people_of(d, key)
        loads[people] = loads.get(people, 0.0) + amount
    plan = level_out(loads)
    parts = dict.fromkeys(ids, 0.0)
    for people in plan.values():
        for fid, part in people.items():
            parts[fid] += part

    def share(d, key):
        people = people_of(d, key)
        if not loads.get(people):
            return dict.fromkeys(people, 1 / len(people))
        return {fid: part / loads[people] for fid, part in plan[people].items()}

    closed = {}
    for fid, d in exempt:
        closed.setdefault(d, set()).add(fid)
    for d, key, amount in booked:
        away = closed.get(d, frozenset()) & people_of(d, key)
        if not away or not amount:
            continue
        usual = share(d, key)
        there = {fid: part for fid, part in usual.items() if fid not in away}
        if not there:
            continue
        if sum(there.values()) <= _LEVEL_CLOSE:
            there = dict.fromkeys(there, 1.0)
        whole = sum(there.values())
        for fid, part in usual.items():
            parts[fid] += amount * (there.get(fid, 0.0) / whole - part)
    return [parts[fid] for fid in ids], share


# ── Autofill ──────────────────────────────────────────
# A fellow who is behind (joined late, long leave) catches up, but is never
# aimed at more than this multiple of an even share of the range being filled,
# pro-rated for the days they are available in it.
CATCH_UP_LIMIT = 1.5

# Rebalance cost: squared distance from each target, plus a price per broken
# rule. The prices are high but finite on purpose. Were a broken rule
# infinitely bad, three fellows covering weekends in blocks would end at 26, 26
# and 1 weekends a year, because two people alternating breaks no rule. At these
# prices a rule is broken only when shifts cannot be filled otherwise or when
# keeping it would leave two fellows about five points (or four weekends) apart.
_W_POINTS, _W_WEEKENDS, _W_HOLIDAYS, _W_TYPES = 4.0, 6.0, 6.0, 0.25
_BROKEN_RULE = 30.0      # back-to-back days, consecutive weekends
_SAME_DAY = 10.0         # two shifts on one day
_EVERY_OTHER_DAY = 1.0   # two shifts only two days apart
_MAX_PASSES = 60
_SWAP_WINDOW_DAYS = 14
_EPS = 1e-9
_HOPELESS = 1e-6         # an exchange that costs at least this is not tried

# Wishes only choose between plans that are equally even, so these prices are
# never weighed against points, weekends, holidays or broken rules.
_REPEATED_HOLIDAY = 50.0  # the same named holiday as last academic year
_RATHER_NOT = 10.0        # a day the fellow asked to avoid
_PAST_HOLIDAY = 0.01      # per holiday worked in the previous two years
_MAX_WISH_PASSES = 10
_BUNDLE_SIZE = 4          # at most this many shifts are given for a heavier one,
_BUNDLE_FROM = 8          # chosen from this many of the taker's nearest
_MAX_TRADES = 100_000     # keeps a hostile number of wishes from running for minutes


def fair_targets(total, history, floor, capacity):
    """Split ``total`` so that ``history + share`` ends as level as possible.

    ``history``: what each fellow already carries from outside the range.
    ``floor``: what each already holds inside it (cannot be taken away).
    ``capacity``: how much of the range each is available for (any unit).
    Nobody's share exceeds ``CATCH_UP_LIMIT`` times their capacity-weighted
    even share (unless the floor already does). The shares sum to ``total``
    whenever anyone is available.
    """
    cap_sum = sum(capacity)
    caps = [
        max(low, CATCH_UP_LIMIT * total * c / cap_sum if cap_sum else 0.0)
        for low, c in zip(floor, capacity)
    ]

    def shares(level):
        return [min(max(level - h, low), cap)
                for h, low, cap in zip(history, floor, caps)]

    # The sum of shares only grows with the level, so bisect for it.
    lo = min(0.0, min(history, default=0.0))
    hi = max(history, default=0.0) + max(caps, default=0.0)
    for _ in range(60):
        mid = (lo + hi) / 2
        if sum(shares(mid)) < total:
            lo = mid
        else:
            hi = mid
    return shares(hi)


class _Ledger:
    """The days each fellow works, and what a change does to their spacing.

    Dates are ordinals. ``add``/``remove`` return the change in ``(rule
    breaks, same-day doubles, every-other-day pairs, weekends worked)``.
    """

    def __init__(self, n, block):
        self.block = block
        self.days = [{} for _ in range(n)]      # ordinal -> shifts that day
        self.weekends = [{} for _ in range(n)]  # Saturday ordinal -> shifts

    @staticmethod
    def _saturday(o):
        """The weekend's Saturday ordinal, or None on a weekday."""
        weekday = (o - 1) % 7  # ordinal 1 is a Monday
        return None if weekday < 5 else o - (weekday - 5)

    def _adjacent(self, f, o):
        # A block weekend is one assignment: its own Sat-Sun is not back-to-back.
        days, weekday = self.days[f], (o - 1) % 7
        return ((o - 1 in days and not (self.block and weekday == 6))
                + (o + 1 in days and not (self.block and weekday == 5)))

    def _weekends_beside(self, f, sat):
        return (sat - 7 in self.weekends[f]) + (sat + 7 in self.weekends[f])

    def breaks(self, f, o):
        """Spacing rules that working day ``o`` breaks against f's other days."""
        found = ["back_to_back"] if self._adjacent(f, o) else []
        sat = self._saturday(o)
        if sat is not None and self._weekends_beside(f, sat):
            found.append("consecutive_weekend")
        return found

    def add(self, f, ords):
        broken = doubles = close = weekends = 0
        days, worked = self.days[f], self.weekends[f]
        for o in ords:
            if o in days:
                days[o] += 1
                doubles += 1
            else:
                broken += self._adjacent(f, o)
                close += (o - 2 in days) + (o + 2 in days)
                days[o] = 1
            sat = self._saturday(o)
            if sat is None:
                continue
            if sat in worked:
                worked[sat] += 1
            else:
                broken += self._weekends_beside(f, sat)
                worked[sat] = 1
                weekends += 1
        return broken, doubles, close, weekends

    def remove(self, f, ords):
        broken = doubles = close = weekends = 0
        days, worked = self.days[f], self.weekends[f]
        for o in ords:
            days[o] -= 1
            if days[o]:
                doubles -= 1
            else:
                del days[o]
                broken -= self._adjacent(f, o)
                close -= (o - 2 in days) + (o + 2 in days)
            sat = self._saturday(o)
            if sat is None:
                continue
            worked[sat] -= 1
            if not worked[sat]:
                del worked[sat]
                broken -= self._weekends_beside(f, sat)
                weekends -= 1
        return broken, doubles, close, weekends


def _open_slots(start, end, types, candidates, held, holidays,
                unavailable, weekend_as_block, pools=None):
    """Every ``(dates, type key, able)`` still to fill, plus what cannot be.

    A type may need several people a day (``needed``, default 1): that many
    slots, less the shifts already held. ``able`` lists the indexes of
    candidates who are eligible, free on all of ``dates`` and not on that shift
    yet. ``held``: ``{(date, key): [fellow ids]}`` for all known shifts.
    With ``weekend_as_block`` a Saturday and Sunday form one two-day slot, and
    a half-booked weekend is offered only to the fellow who has the other half.
    """
    index = {fid: i for i, fid in enumerate(candidates)}
    slots, unmet, relaxed = [], [], []

    def holders(d, key):
        return {index.get(fid, fid) for fid in held.get((d, key), ())}

    def free(dates, key, without=()):
        """Eligible on each of the dates, not off and not there already."""
        taken = set(without).union(*(holders(d, key) for d in dates))
        allowed = [pools.eligible(key, d) for d in dates] if pools else []
        allowed = [who for who in allowed if who is not None]
        return [i for i, fid in enumerate(candidates)
                if i not in taken and all(fid in who for who in allowed)
                and not any((fid, d) in unavailable for d in dates)]

    def add(dates, key, able, count=1):
        """``count`` places for ``able``; those there is nobody for are unmet."""
        for place in range(count):
            if place < len(able):
                slots.append((dates, key, able))
                continue
            for d in dates:
                who = pools.eligible(key, d) if pools else None
                nobody = who is not None and not any(fid in who for fid in candidates)
                unmet.append({"date": d, "shift_type_key": key,
                              "reason": "nobody is eligible" if nobody else "no available fellow"})

    def add_split(dates, key, count, without=()):
        for _ in range(count):
            relaxed.append({"dates": list(dates), "shift_type_key": key,
                            "fellow_id": None, "constraint": "weekend_as_block"})
        for d in dates:
            add((d,), key, free((d,), key, without), count)

    paired = Counter()  # places on a Sunday that its Saturday has taken care of
    for offset in range((end - start).days + 1):
        d = start + timedelta(days=offset)
        for t in types:
            key = t["key"]
            needed = t.get("needed", 1)
            places = needed - len(held.get((d, key), ())) - paired[d, key]
            if places <= 0 or not type_applies(t["days"], d, holidays):
                continue
            if not (weekend_as_block and is_weekend(d)):
                add((d,), key, free((d,), key), places)
                continue
            other = d + timedelta(days=1 if d.weekday() == 5 else -1)
            # First whoever has the other half of the weekend and not this one.
            halves = holders(other, key) - holders(d, key)
            finishing = min(places, len(halves))
            same = [i for i in free((d,), key) if i in halves][:finishing]
            for i in same:
                add((d,), key, [i])
            if finishing > len(same):
                add_split((d,), key, finishing - len(same), same)
            places -= finishing
            if places <= 0:
                continue
            if d.weekday() == 5 and other <= end and type_applies(t["days"], other, holidays):
                paired[other, key] = places
                both = free((d, other), key)
                whole = min(places, len(both))
                add((d, other), key, both, whole)
                if places > whole:
                    add_split((d, other), key, places - whole, both)
            else:
                add((d,), key, free((d,), key, same), places)
    return slots, unmet, relaxed


class _FairTotals:
    """What each candidate should have after the fill, history included.

    Candidates who share any shift, directly or through others, form a circle:
    two services with nobody in common are two circles. Each circle is levelled
    on its own, so parallel services come out as if they were two programs.

    Where everybody in a circle may take everything, all are aimed at the same
    total. Where pools differ, the totals are as even as the pools allow
    (``fair_parts``): the same numbers as the tally's ``expected_`` fields.
    Either way, call missed through time off is made up from later shifts.
    """

    def __init__(self, candidates, slots, credited, span, holidays, weights, blocked,
                 exempt, make_up_exempt, pools):
        self.ids, self.span, self.holidays, self.weights = candidates, span, holidays, weights
        self.blocked, self.make_up_exempt, self.pools = blocked, make_up_exempt, pools
        self.cache = {}
        index = {fid: i for i, fid in enumerate(candidates)}
        first = list(range(len(candidates)))  # union-find: who leads a circle

        def lead(i):
            while first[i] != i:
                first[i] = first[first[i]]
                i = first[i]
            return i

        def join(people):
            leads = [lead(index[fid]) for fid in people]
            for i in leads:
                first[lead(i)] = lead(leads[0])

        booked = [(d, key) for d, key, *_ in credited]
        booked += [(d, key) for dates, key, _ in slots for d in dates]
        shared = self.shared = {}  # (type key, date) -> who shares such a shift
        if not pools:
            join(candidates)
        else:
            linked = set()
            for d, key in booked:
                if (key, d) not in shared:
                    allowed = pools.eligible(key, d)
                    shared[key, d] = share_pool(candidates, key, d, pools)
                    if allowed not in linked:
                        linked.add(allowed)
                        join(shared[key, d])
            for d, key, _, credit in credited:  # may be somebody from outside the pool
                join([shared[key, d][0], credit])

        members = {}
        for i in range(len(candidates)):
            members.setdefault(lead(i), []).append(i)

        def circle_of(d, key):
            return lead(index[shared[key, d][0]] if shared else 0)

        self.circles = [
            {"members": people, "ids": [candidates[i] for i in people], "slots": [], "booked": [],
             "exempt": frozenset(p for p in exempt if p[0] in index and lead(index[p[0]]) == head),
             "even": True}
            for head, people in members.items()]
        by_lead = dict(zip(members, self.circles))
        for s, (dates, key, _) in enumerate(slots):
            by_lead[circle_of(dates[0], key)]["slots"].append(s)
        for d, key in sorted(booked):
            circle = by_lead[circle_of(d, key)]
            circle["booked"].append((d, key))
            if shared and len(shared[key, d]) < len(circle["members"]):
                circle["even"] = False

    def _amount(self, measure, d, key):
        if measure == "points":
            return self.weights.get(key, 0.0)
        if measure == "weekends":
            return int(is_weekend(d))
        if measure == "holidays":
            return int(d in self.holidays)
        return int(measure == ("type", key))

    def _basis(self, number, measure):
        """``(capacity, parts | None)`` of a circle; see ``fair_targets``.

        ``parts`` are the fair parts of the whole academic year known so far.
        """
        circle = self.circles[number]
        ids, booked, exempt = circle["ids"], circle["booked"], circle["exempt"]
        not_made_up = frozenset() if self.make_up_exempt else exempt
        if not circle["even"]:
            return self._pooled(circle, measure, not_made_up)
        if not exempt:
            days = [d for d in self.span
                    if (measure != "weekends" or is_weekend(d))
                    and (measure != "holidays" or d in self.holidays)]
            return [sum((fid, d) not in self.blocked for d in days) for fid in ids], None
        # Someone free on weekends only is still free for much of the points,
        # so availability is measured in load instead of days.
        load = Counter()
        for d, key in booked:
            amount = self._amount(measure, d, key)
            if amount:
                load[d] = 1 if measure == "weekends" else load[d] + amount
        capacity = [sum(load[d] for d in self.span if (fid, d) not in self.blocked)
                    for fid in ids]
        return capacity, split_by_day(load, ids, exempt) if not_made_up and load else None

    def _pooled(self, circle, measure, exempt):
        """``_basis`` for a circle whose people may not all take the same."""
        ids = circle["ids"]
        amounts = [(d, key, self._amount(measure, d, key)) for d, key in circle["booked"]]
        amounts = [shift for shift in amounts if shift[2]]
        in_range = [shift for shift in amounts if self.span[0] <= shift[0] <= self.span[-1]]
        if measure[0] == "type":
            # How many of each type goes with the most even points, not with an
            # even split of the type: those two would pull against each other.
            if "points" not in circle:
                _, circle["points"] = fair_parts(
                    ids, [(d, key, self.weights.get(key, 0.0)) for d, key in circle["booked"]],
                    self.pools)
            points = circle["points"]
            due, expected = [dict.fromkeys(ids, 0.0) for _ in range(2)]
            for found, shifts in ((expected, amounts), (due, in_range)):
                for d, key, amount in shifts:
                    for fid, part in points(d, key).items():
                        found[fid] += amount * part
            due, expected = list(due.values()), list(expected.values())
        else:
            due, _ = fair_parts(ids, in_range, self.pools)
            expected, _ = fair_parts(ids, amounts, self.pools, exempt)
        # Somebody who is off for part of what they could take catches up less.
        could, can = [dict.fromkeys(ids, 0.0) for _ in range(2)]
        for d, key, amount in in_range:
            for fid in self.shared[key, d]:
                could[fid] += amount
                if (fid, d) not in self.blocked:
                    can[fid] += amount
        capacity = [part * can[fid] / could[fid] if could[fid] else 0.0
                    for fid, part in zip(ids, due)]
        return capacity, expected

    def totals(self, measure, past, held, per_slot=None, now=None):
        """``past``: before the range; ``held``: with what is booked in it. The
        rest to share out is ``per_slot``, or what ``now`` has on top."""
        want = [0.0] * len(self.ids)
        for number, circle in enumerate(self.circles):
            people = circle["members"]
            if (number, measure) not in self.cache:
                self.cache[number, measure] = self._basis(number, measure)
            capacity, parts = self.cache[number, measure]
            before, kept = [past[i] for i in people], [held[i] for i in people]
            new = (sum(per_slot[s] for s in circle["slots"]) if now is None
                   else sum(now[i] for i in people) - sum(kept))
            floor = [a - b for a, b in zip(kept, before)]
            history = before
            if parts is not None:
                # Count the call somebody was not there for as if it had been done.
                total = new + sum(kept)
                scale = total / sum(parts) if sum(parts) else 0.0
                history = [p + total / len(people) - part * scale
                           for p, part in zip(before, parts)]
            shares = fair_targets(new + sum(floor), history, floor, capacity)
            for i, p, share in zip(people, before, shares):
                want[i] = p + share
        return want


def compute_autofill(start, end, types, candidates, baseline, existing,
                     holidays, weights, unavailable=frozenset(),
                     weekend_as_block=False, nearby=(),
                     exempt=frozenset(), make_up_exempt=True,
                     rather_not=frozenset(), repeat_holiday=frozenset(),
                     prior_holidays=None, pools=None):
    """Deterministic fill of ``[start, end]``; writes nothing.

    ``types``: list of ``{"key", "weight", "days"}`` dicts, in fill order;
        ``"needed"`` is the number of people a day, 1 when left out.
    ``candidates``: fellow ids in preference (tie-break) order.
    ``baseline``: ``(date, type_key, fellow_id)`` — academic-year shifts
        OUTSIDE the range; they set each fellow's historical balance.
    ``existing``: ``(date, type_key, fellow_id)`` — assignments INSIDE the
        range; kept as-is and counted toward fairness.
    ``unavailable``: ``(fellow_id, date)`` pairs that must never be booked
        (approved time off). Hard constraint: never relaxed.
    ``weekend_as_block``: same fellow for Sat and Sun of a weekend.
    ``nearby``: shifts just outside the range that belong to another academic
        year; they count for spacing, never for points.
    ``exempt``: ``(fellow_id, date)`` pairs on a rotation that takes no call,
        for the range AND the academic year around it. Hard, like time off.
    ``make_up_exempt``: True makes exempt days up later, like time off. False
        never does, in this fill or a later one: each fellow's fair total is
        their part of the days they were not exempt (``split_by_day``), over
        the whole academic year known so far.
    ``rather_not``: pairs a fellow asked to avoid. Soft.
    ``repeat_holiday``: pairs that repeat last year's named holiday. Soft.
    ``prior_holidays``: ``{fellow_id: holidays}`` of the previous two years.
    ``baseline`` and ``existing`` may carry a credited fellow (module notes).
    ``pools``: who may take which type on which day. Hard, and fairness is then
        measured against the pools: see ``_FairTotals``.

    1. Greedy: holidays first, then weekends, then weekdays, so the scarce
       heavy shifts are dealt evenly and the many light ones level the points.
       Types that few people may take come before types open to more.
       Each goes to the fellow furthest below their fair total (with no cap in
       play: the lowest academic-year points), then same-type count, weekends
       worked, longest rest, candidate order.
    2. Rebalance: move or swap proposed shifts while that lowers the total
       cost: broken spacing rules, same-day doubles, and the distance of
       points, weekends worked, holidays and type counts from even.
    3. Wishes: starting from that plan, trade shifts to level the holidays
       (only when somebody is exempt), then to avoid repeated holidays, then
       rather-not dates. A trade may not make points, weekends
       or holidays less even, nor break one rule more. For rather-not dates it
       must also leave every fellow's points exactly as they were.

    Fair totals come from ``fair_targets``: short time off is made up in
    full, a long absence or late start only up to ``CATCH_UP_LIMIT``.
    Returns ``{"assignments", "unmet", "relaxed", "balance",
    "broken_preferences", "repeated_holidays"}``.
    """
    exempt = frozenset(pair for pair in exempt if pair[0] in candidates)
    blocked = unavailable | exempt
    n = len(candidates)
    index = {fid: i for i, fid in enumerate(candidates)}

    def ordered(shifts):  # row order must never influence float sums or ties
        return sorted(map(credit_of, shifts),
                      key=lambda s: (s[0], s[1], index.get(s[2], n), index.get(s[3], n)))

    baseline, existing, nearby = ordered(baseline), ordered(existing), ordered(nearby)
    known = baseline + existing + nearby
    held = {}
    for d, key, fid, _ in known:
        held.setdefault((d, key), []).append(fid)
    slots, unmet, relaxed = _open_slots(
        start, end, types, candidates, held, holidays, blocked, weekend_as_block, pools)

    limit = min(MAX_AUTOFILL_SHIFTS, max(MIN_SLOT_LIMIT, SLOTS_PER_PERSON * n))
    if len(slots) > limit or sum(len(dates) for dates, _, _ in slots) > MAX_AUTOFILL_SHIFTS:
        raise ValueError(
            f"That is {len(slots)} open shifts; auto-fill handles {limit} at a time. "
            "Choose a shorter period or fewer shift types"
        )

    ords = [tuple(d.toordinal() for d in dates) for dates, _, _ in slots]
    slot_points = [weights.get(key, 0.0) * len(dates) for dates, key, _ in slots]
    slot_holidays = [sum(d in holidays for d in dates) for dates, _, _ in slots]
    slot_weekend = [is_weekend(dates[0]) for dates, _, _ in slots]
    able_sets = [frozenset(able) for _, _, able in slots]

    # ── What each fellow carries; shifts by non-candidates only fill slots ──
    ledger = _Ledger(n, weekend_as_block)
    points, weekends, holiday_counts = [0.0] * n, [0] * n, [0] * n
    type_counts = [{} for _ in range(n)]

    def count(i, dates, key, sign):
        points[i] += sign * weights.get(key, 0.0) * len(dates)
        holiday_counts[i] += sign * sum(d in holidays for d in dates)
        type_counts[i][key] = type_counts[i].get(key, 0) + sign * len(dates)

    credited_weekends = set()

    def count_known(shifts):
        for d, key, worker, credit in shifts:
            if worker in index:  # spacing follows the person who is there
                ledger.add(index[worker], (d.toordinal(),))
            if credit in index:  # fairness follows the person it counts for
                i = index[credit]
                count(i, (d,), key, 1)
                if is_weekend(d) and (i, weekend_key(d)) not in credited_weekends:
                    credited_weekends.add((i, weekend_key(d)))
                    weekends[i] += 1

    def snapshot():
        return list(points), list(weekends), list(holiday_counts), [dict(c) for c in type_counts]

    count_known(baseline)
    past_points, past_weekends, past_holidays, past_types = snapshot()
    count_known(existing)
    held_points, held_weekends, held_holidays, held_types = snapshot()
    for d, _, fid, _ in nearby:
        if fid in index:
            ledger.add(index[fid], (d.toordinal(),))

    # ── Fair totals (history included) ──
    span = [start + timedelta(days=k) for k in range((end - start).days + 1)]
    available = [sum((fid, d) not in blocked for d in span) for fid in candidates]
    fair = _FairTotals(candidates, slots, [s for s in baseline + existing if s[3] in index],
                       span, holidays, weights, blocked, exempt, make_up_exempt, pools)
    want_points = fair.totals("points", past_points, held_points, slot_points)
    want_holidays = fair.totals("holidays", past_holidays, held_holidays, slot_holidays)
    want_types = {
        t["key"]: fair.totals(
            ("type", t["key"]),
            [c.get(t["key"], 0) for c in past_types],
            [c.get(t["key"], 0) for c in held_types],
            [len(dates) if key == t["key"] else 0 for dates, key, _ in slots])
        for t in types
    }

    # ── Several people on one shift ──
    # Nobody can take two places of the same type and day.
    crowded = any(t.get("needed", 1) > 1 for t in types)
    seated = {}  # (day, type key) -> who has one of the proposed places

    def seat(i, s, leave=False):
        for o in ords[s] if crowded else ():
            there = seated.setdefault((o, slots[s][1]), set())
            (there.discard if leave else there.add)(i)

    def can_sit(i, s):
        return not crowded or not any(
            i in seated.get((o, slots[s][1]), ()) for o in ords[s])

    # ── 1. Greedy ──
    pool_sizes = [len(share_pool(candidates, key, dates[0], pools)) for dates, key, _ in slots]

    def scarcity(s):
        # Among several places on one day, the ones fewest people fit go first.
        choice = (len(slots[s][2]) > 1, -len(ords[s])) if crowded else ()
        return (choice[:1], not slot_holidays[s], not slot_weekend[s], pool_sizes[s],
                choice[1:], s)

    owner = [0] * len(slots)
    left_over = []
    for s in sorted(range(len(slots)), key=scarcity):
        dates, key, able = slots[s]
        able = [i for i in able if can_sit(i, s)]
        if not able:
            left_over.append(s)
            continue

        def score(i):
            return (
                sum(len(ledger.breaks(i, o)) for o in ords[s]),
                sum(o in ledger.days[i] for o in ords[s]),
                round(points[i] - want_points[i], 6),
                type_counts[i].get(key, 0),
                weekends[i],
            )

        def rest(i):
            # Shifts are not dealt in date order: rest counts both ways.
            return min((abs(ords[s][0] - o) for o in ledger.days[i]), default=_INF_REST)

        scores = {i: score(i) for i in able}
        best = min(scores.values())
        chosen = min((i for i in able if scores[i] == best), key=lambda i: (-rest(i), i))
        owner[s] = chosen
        seat(chosen, s)
        weekends[chosen] += ledger.add(chosen, ords[s])[3]
        count(chosen, dates, key, 1)

    if left_over:  # more places than people, found only while filling them
        for s in left_over:
            unmet += [{"date": d, "shift_type_key": slots[s][1], "reason": "no available fellow"}
                      for d in slots[s][0]]
        unmet.sort(key=lambda entry: entry["date"])
        kept = [s for s in range(len(slots)) if s not in set(left_over)]
        slots, ords, slot_points, slot_holidays, slot_weekend, able_sets, owner = (
            [values[s] for s in kept] for values in
            (slots, ords, slot_points, slot_holidays, slot_weekend, able_sets, owner))

    # ── 2. Rebalance ──
    def weekend_targets():
        """The number of fellow-weekends is not fixed (a same-day double lowers
        it), so this is recomputed from the current plan before every pass."""
        return fair.totals("weekends", past_weekends, held_weekends, now=weekends)

    def unevenness(i, d_points=0.0, d_weekends=0, d_holidays=0, d_types=()):
        """Weighted squared distance of fellow i from target after a change."""
        cost = (_W_POINTS * (points[i] + d_points - want_points[i]) ** 2
                + _W_WEEKENDS * (weekends[i] + d_weekends - want_weekends[i]) ** 2
                + _W_HOLIDAYS * (holiday_counts[i] + d_holidays - want_holidays[i]) ** 2)
        for key, change in d_types:
            cost += _W_TYPES * (type_counts[i].get(key, 0) + change - want_types[key][i]) ** 2
        return cost

    def exchange(i, out, into):
        """Fellow i gives up slot ``out`` for ``into`` (either may be None).

        Updates the ledger; returns the change in (cost, weekends worked).
        """
        broken = doubles = close = d_weekends = d_holidays = 0
        d_points, d_types = 0.0, {}
        for s, sign, step in ((out, -1, ledger.remove), (into, 1, ledger.add)):
            if s is None:
                continue
            b, dbl, c, w = step(i, ords[s])
            broken, doubles, close, d_weekends = broken + b, doubles + dbl, close + c, d_weekends + w
            d_points += sign * slot_points[s]
            d_holidays += sign * slot_holidays[s]
            key = slots[s][1]
            d_types[key] = d_types.get(key, 0) + sign * len(ords[s])
        cost = (unevenness(i, d_points, d_weekends, d_holidays, d_types.items())
                - unevenness(i, d_types=[(key, 0) for key in d_types])
                + _BROKEN_RULE * broken + _SAME_DAY * doubles + _EVERY_OTHER_DAY * close)
        return cost, d_weekends

    def improve(s, other, r=None):
        """Give slot ``s`` to ``other``, taking ``r`` back, if that is better."""
        mine = owner[s]
        cost_mine, weekends_mine = exchange(mine, s, r)
        cost_other, weekends_other = exchange(other, r, s)
        if cost_mine + cost_other >= -_EPS:
            exchange(other, s, r)
            exchange(mine, r, s)
            return False
        weekends[mine] += weekends_mine
        weekends[other] += weekends_other
        for t, giver, taker in ((s, mine, other), (r, other, mine)):
            if t is not None:
                pass_on(t, giver, taker)
        return True

    def pass_on(t, giver, taker):
        """The books, once the ledger has been changed."""
        nonlocal clock
        count(giver, slots[t][0], slots[t][1], -1)
        count(taker, slots[t][0], slots[t][1], 1)
        owner[t] = taker
        seat(giver, t, leave=True)
        seat(taker, t)
        clock += 1
        touched[giver] = touched[taker] = clock

    # Most exchanges cannot help, and that is seen without trying them: giving
    # a shift up can only end broken rules, taking one can only add some. The
    # least an exchange could cost is worked out first, and only the promising
    # ones go through ``improve``, which alone decides. Pairs of people who have
    # not changed since they were last compared are left out as well. Both leave
    # the outcome exactly as it was, and make 100 people possible.
    clock = 0                  # counts exchanges
    touched = [0] * n          # when somebody's shifts last changed
    relief = [None] * len(slots)
    kinds = [(key, len(dates), slot_holidays[s], slot_weekend[s])
             for s, (dates, key, _) in enumerate(slots)]

    def giving_up(s):
        """``(change in rule costs, in weekends)`` if the owner just lost ``s``."""
        i = owner[s]
        known_at = (i, touched[i])
        if relief[s] is None or relief[s][0] != known_at:
            broken, doubles, close, fewer = ledger.remove(i, ords[s])
            ledger.add(i, ords[s])
            relief[s] = (known_at, _BROKEN_RULE * broken + _SAME_DAY * doubles
                         + _EVERY_OTHER_DAY * close, fewer)
        return relief[s][1:]

    def least_cost(i, out, into):
        """No exchange of these slots can cost person i less than this."""
        rules = d_points = d_holidays = low = high = 0
        if out is not None:
            rules, low = giving_up(out)
            high = low
            d_points -= slot_points[out]
            d_holidays -= slot_holidays[out]
        if into is not None:
            high += slot_weekend[into]
            d_points += slot_points[into]
            d_holidays += slot_holidays[into]
        off = points[i] - want_points[i]
        cost = rules + _W_POINTS * d_points * (2 * off + d_points)
        if d_holidays:
            off = holiday_counts[i] - want_holidays[i]
            cost += _W_HOLIDAYS * d_holidays * (2 * off + d_holidays)
        if low or high:
            off = weekends[i] - want_weekends[i]
            cost += _W_WEEKENDS * min(change * (2 * off + change)
                                      for change in range(low, high + 1))
        keys = (None if out is None else slots[out][1], None if into is None else slots[into][1])
        if keys[0] != keys[1] or len(ords[out]) != len(ords[into]):
            net = {}
            for s, sign in ((out, -1), (into, 1)):
                if s is not None:
                    net[slots[s][1]] = net.get(slots[s][1], 0) + sign * len(ords[s])
            for key, change in net.items():
                off = type_counts[i].get(key, 0) - want_types[key][i]
                cost += _W_TYPES * change * (2 * off + change)
        return cost

    want_weekends = None
    moves_seen, swaps_seen = [-1] * len(slots), [-1] * len(slots)
    for _ in range(_MAX_PASSES):
        previous, want_weekends = want_weekends, weekend_targets()
        same_weekends = want_weekends == previous
        changed = False
        for s in range(len(slots)):
            since = moves_seen[s] if same_weekends or not slot_weekend[s] else -1
            moves_seen[s] = clock
            mine, giver_cost = owner[s], None
            for other in slots[s][2]:
                if owner[s] != mine:
                    mine, giver_cost = owner[s], None
                if other == mine or (touched[other] <= since and touched[mine] <= since):
                    continue
                if giver_cost is None:
                    giver_cost = least_cost(mine, s, None)
                if (giver_cost + least_cost(other, None, s) <= _HOPELESS
                        and can_sit(other, s) and improve(s, other)):
                    changed = True
        for s in range(len(slots)):
            last_seen = swaps_seen[s]
            swaps_seen[s] = clock
            latest = ords[s][0] + _SWAP_WINDOW_DAYS
            weekday, kind, able = not slot_weekend[s], kinds[s], able_sets[s]
            mine = owner[s]
            r = s + 1
            while r < len(slots) and ords[r][0] <= latest:
                other = owner[r]
                if other != mine and other in able and mine in able_sets[r]:
                    plain = weekday and not slot_weekend[r]
                    since = last_seen if same_weekends or plain else -1
                    if touched[mine] > since or touched[other] > since:
                        if plain and kinds[r] == kind:
                            hope = giving_up(s)[0] or giving_up(r)[0]
                        else:
                            hope = least_cost(mine, s, r) + least_cost(other, r, s) <= _HOPELESS
                        if hope and can_sit(other, s) and can_sit(mine, r) and improve(s, other, r):
                            changed = True
                            mine = owner[s]
                r += 1
        if not changed:
            break

    # ── 3. Wishes ──
    prior_holidays = prior_holidays or {}
    trades = _MAX_TRADES

    def hits(i, s, pairs):
        return sum((candidates[i], d) in pairs for d in slots[s][0])

    def holiday_wish(i, s):
        return (_REPEATED_HOLIDAY * hits(i, s, repeat_holiday)
                + _PAST_HOLIDAY * slot_holidays[s] * prior_holidays.get(candidates[i], 0))

    def any_wish(i, s):
        return holiday_wish(i, s) + _RATHER_NOT * hits(i, s, rather_not)

    def hand_over(i, out, into, wish):
        """Fellow i gives slots ``out`` for ``into``; updates the ledger.

        Returns the changes in (rule breaks, same-day doubles, squared distance
        of points, weekends, holidays; wishes), then points and weekends.
        """
        broken = doubles = d_weekends = d_holidays = 0
        d_points = wishes = 0.0
        d_types = {}
        for group, sign, step in ((out, -1, ledger.remove), (into, 1, ledger.add)):
            for s in group:
                b, dbl, close, w = step(i, ords[s])
                broken, doubles, d_weekends = broken + b, doubles + dbl, d_weekends + w
                wishes += _EVERY_OTHER_DAY * close + sign * wish(i, s)
                d_points += sign * slot_points[s]
                d_holidays += sign * slot_holidays[s]
                d_types[slots[s][1]] = d_types.get(slots[s][1], 0) + sign * len(ords[s])

        def grows(now, change, want):
            return (now + change - want) ** 2 - (now - want) ** 2

        # Uneven type counts are a matter of taste here, not of balance.
        for key, change in d_types.items():
            wishes += _W_TYPES * grows(type_counts[i].get(key, 0), change, want_types[key][i])
        return (broken, doubles, grows(points[i], d_points, want_points[i]),
                grows(weekends[i], d_weekends, want_weekends[i]),
                grows(holiday_counts[i], d_holidays, want_holidays[i]),
                wishes, d_points, d_weekends)

    def trade(give, other, take, wish, same_points):
        """Slots ``give`` go to ``other`` for ``take``, if that serves the wishes
        and costs no balance."""
        nonlocal trades
        mine = owner[give[0]]
        if (sum(wish(other, s) - wish(mine, s) for s in give)
                + sum(wish(mine, s) - wish(other, s) for s in take)) >= -_EPS:
            return False
        if not (all(can_sit(other, s) for s in give) and all(can_sit(mine, s) for s in take)):
            return False
        trades -= 1
        a = hand_over(mine, give, take, wish)
        b = hand_over(other, take, give, wish)
        balance_kept = all(x + y <= _EPS for x, y in zip(a[:5], b[:5]))
        if (not balance_kept or a[5] + b[5] >= -_EPS
                or (same_points and abs(a[6]) > _EPS)):
            for f, back, again in ((other, give, take), (mine, take, give)):
                for s in back:
                    ledger.remove(f, ords[s])
                for s in again:
                    ledger.add(f, ords[s])
            return False
        weekends[mine] += a[7]
        weekends[other] += b[7]
        for group, giver, taker in ((give, mine, other), (take, other, mine)):
            for t in group:
                pass_on(t, giver, taker)
        return True

    def bundles(s, theirs):
        """Smaller shifts from ``theirs`` that add up to the points of ``s``.

        One holiday is worth three weeknights, so it can change hands evenly
        in a month that has no second holiday to trade it for.
        """
        smaller = [r for r in theirs if 0 < slot_points[r] < slot_points[s]][:_BUNDLE_FROM]
        worth = (slot_points[s], *(slot_points[r] for r in smaller))
        if worth not in fitting:
            fitting[worth] = [
                chosen for size in range(2, _BUNDLE_SIZE + 1)
                for chosen in combinations(range(len(smaller)), size)
                if abs(sum(worth[c + 1] for c in chosen) - worth[0]) <= _EPS]
        for chosen in fitting[worth]:
            yield tuple(smaller[c] for c in chosen)

    fitting = {}  # points of a shift and of smaller ones -> which add up to it

    def grant(wish, same_points):
        """Take each slot its holder would rather lose to somebody else."""

        def place(s):
            if trades <= 0:
                return False
            mine = owner[s]
            by_distance = sorted(
                (r for r in range(len(slots))
                 if owner[r] != mine and owner[r] in able_sets[s] and mine in able_sets[r]),
                key=lambda r: (abs(ords[r][0] - ords[s][0]), r))
            for r in by_distance:
                if trades <= 0:
                    return False
                if same_points and abs(slot_points[r] - slot_points[s]) > _EPS:
                    continue
                if trade((s,), owner[r], (r,), wish, same_points):
                    return True
            held_by = {}
            for r in by_distance:
                held_by.setdefault(owner[r], []).append(r)
            for other in slots[s][2]:
                if other == mine:
                    continue
                if not same_points and trade((s,), other, (), wish, same_points):
                    return True
                for take in bundles(s, held_by.get(other, ())):
                    if trades <= 0:
                        return False
                    if trade((s,), other, take, wish, same_points):
                        return True
            return False

        for _ in range(_MAX_WISH_PASSES):
            changed = False
            for s in range(len(slots)):
                if wish(owner[s], s) and place(s):
                    changed = True
            if not changed:
                break

    def holiday_surplus(i, s):
        """Unequal fair totals can leave one fellow a whole holiday above theirs,
        which swaps of one shift for one shift do not always resolve."""
        return _REPEATED_HOLIDAY * slot_holidays[s] * max(
            0.0, holiday_counts[i] - want_holidays[i] - 1)

    want_weekends = weekend_targets()
    if exempt:
        grant(holiday_surplus, same_points=False)
    if repeat_holiday or any(prior_holidays.values()):
        grant(holiday_wish, same_points=False)
    if rather_not:
        trades = _MAX_TRADES
        grant(any_wish, same_points=True)

    # ── Report: each broken rule once, on the later proposed shift ──
    seen = _Ledger(n, weekend_as_block)
    for d, _, fid, _ in known:
        if fid in index:
            seen.add(index[fid], (d.toordinal(),))
    assignments = []
    for s, (dates, key, _) in enumerate(slots):
        i = owner[s]
        found = [rule for o in ords[s] for rule in seen.breaks(i, o)]
        if any(o in seen.days[i] for o in ords[s]):
            found.append("same_day")
        for rule in dict.fromkeys(found):
            relaxed.append({"dates": list(dates), "shift_type_key": key,
                            "fellow_id": candidates[i], "constraint": rule})
        seen.add(i, ords[s])
        for d in dates:
            assignments.append({"date": d, "shift_type_key": key, "fellow_id": candidates[i]})
    assignments.sort(key=lambda entry: entry["date"])  # blocks list Sat, Sun, Sat, Sun
    relaxed.sort(key=lambda entry: entry["dates"][0])

    balance = [
        {
            "fellow_id": fid,
            "history_points": round(past_points[i], 2),
            "range_points": round(points[i] - past_points[i], 2),
            "total_points": round(points[i], 2),
            "target_points": round(want_points[i], 2),
            "available_days": available[i],
        }
        for i, fid in enumerate(candidates)
    ]

    def booked_on(pairs):
        return [dict(a) for a in assignments if (a["fellow_id"], a["date"]) in pairs]

    return {"assignments": assignments, "unmet": unmet, "relaxed": relaxed,
            "balance": balance, "broken_preferences": booked_on(rather_not),
            "repeated_holidays": booked_on(repeat_holiday)}


# ── Holiday memory ────────────────────────────────────
def name_key(text) -> str:
    """How names typed by hand are compared: trimmed, any case, single spaces."""
    return " ".join((text or "").split()).casefold()


def holiday_memory(start, end, holiday_names, shifts):
    """What earlier academic years say about the holidays in ``[start, end]``.

    ``holiday_names`` maps date → name; ``shifts`` are ``(date, type_key,
    fellow_id)`` from two academic years before ``start`` up to ``end``.
    Returns ``(repeats, counts)``: the ``(fellow_id, date)`` pairs that would
    repeat the holiday that fellow worked the academic year before, and
    ``{fellow_id: holidays}`` over the two academic years before ``start``'s.
    """
    first = academic_year(start)[0]
    worked = {(fid, d) for d, _, fid, *_ in shifts if d in holiday_names}
    by_holiday = {}
    for fid, d in worked:
        year = academic_year(d)[0].year
        by_holiday.setdefault((year, name_key(holiday_names[d])), set()).add(fid)
    repeats = {
        (fid, d)
        for d, name in holiday_names.items() if start <= d <= end
        for fid in by_holiday.get((academic_year(d)[0].year - 1, name_key(name)), ())
    }
    counts = Counter(fid for fid, d in sorted(worked)
                     if first.replace(year=first.year - 2) <= d < first)
    return frozenset(repeats), dict(counts)


# ── Reasons ───────────────────────────────────────────
def _number(value) -> str:
    return f"{round(value, 2):g}"


def explain_assignments(assignments, stored, fellow_ids, weights, holidays, time_off,
                        exempt=frozenset(), no_call=frozenset(),
                        rather_not=frozenset(), repeat_holiday=frozenset(),
                        make_up_exempt=True, pools=None):
    """One sentence group per ``(date, type_key, fellow_id)`` in ``assignments``.

    For a type that only some may take, the comparison is with those who may.

    Only facts that can be checked on the Equity page: ``stored`` holds every
    shift of the academic years involved before the fill, ``exempt`` covers
    those same years, and ``assignments``
    is the whole final plan. Written after the plan is settled, never by the
    solver. ``fellow_ids`` are all active fellows. Other fellows appear as
    counts, never by name.
    """
    years = {}

    def year_of(d):
        first, last = academic_year(d)
        if first not in years:
            before = [t for t in stored if first <= t[0] <= last]
            after = before + [t for t in assignments if first <= t[0] <= last]
            away = frozenset(pair for pair in exempt if first <= pair[1] <= last)
            years[first] = tuple(
                {row["fellow_id"]: row
                 for row in compute_tally(fellow_ids, {}, shifts, weights, holidays,
                                          exempt=away, make_up_exempt=make_up_exempt,
                                          pools=pools)}
                for shifts in (before, after)) + (shut_out(
                    fellow_ids, [(t[0], t[1]) for t in after], pools),)
        return years[first]

    averages = {}

    def versus(rows, fid, field, singular, plural):
        mine = rows[fid][field]
        at = (id(rows), field, allowed)
        if at not in averages:
            averages[at] = sum(rows[f][field] for f in peers) / len(peers)
        whose = "team average" if len(peers) == len(fellow_ids) else (
            f"average of the {len(peers)} eligible")
        return (f"{_number(mine)} {singular if mine == 1 else plural} "
                f"({whose} {_number(averages[at])})")

    reasons = []
    for d, key, fid in assignments:
        before, after, pooled = year_of(d)
        allowed = pools.eligible(key, d) if pools else None
        peers = share_pool(fellow_ids, key, d, pools)
        text = ["Before this fill: "
                + versus(before, fid, "weighted_points", "point", "points")
                + " this academic year."]
        if d in holidays:
            now = versus(after, fid, "holiday_shifts", "holiday shift", "holiday shifts")
        elif is_weekend(d):
            now = versus(after, fid, "weekends_worked", "weekend worked", "weekends worked")
        else:
            now = versus(after, fid, "weighted_points", "point", "points")
        text.append(f"After it: {now}.")

        days = 0 if make_up_exempt else after[fid]["exempt_days"]
        if days or pooled:
            text.append(f"Own fair share is {_number(after[fid]['expected_points'])} points"
                        + (f", with {days} exempt {'day' if days == 1 else 'days'}" if days else "")
                        + " this academic year.")

        others = [f for f in peers if f != fid]
        why = Counter()
        for other in others:  # each person once, under the first reason that holds
            for label, pairs in (("time off", time_off), ("exempt rotation", exempt),
                                 ("no-call session", no_call)):
                if (other, d) in pairs:
                    why[label] += 1
                    break
        if others:
            causes = ", ".join(f"{count} {label}" for label, count in why.items())
            text.append(f"Unavailable: {sum(why.values())} of {len(others)} others"
                        + (f" ({causes})." if causes else "."))
        if (fid, d) in repeat_holiday:
            text.append("Also worked this holiday last academic year.")
        if (fid, d) in rather_not:
            text.append("Falls on a rather-not date.")
        reasons.append(" ".join(text))
    return reasons


# ── US federal holidays ───────────────────────────────
def us_federal_holidays(year: int):
    """``[(date, name)]`` for the US federal holidays of ``year``.

    Fixed-date holidays follow the federal observed rule (Saturday →
    preceding Friday, Sunday → following Monday), so New Year's Day can land
    in the neighbouring year.
    """

    def nth_weekday(month, weekday, n):  # weekday: Mon=0 … Sun=6
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)

    def last_weekday(month, weekday):
        d = date(year, month + 1, 1) - timedelta(days=1) if month < 12 \
            else date(year, 12, 31)
        while d.weekday() != weekday:
            d -= timedelta(days=1)
        return d

    def observed(d):
        if d.weekday() == 5:
            return d - timedelta(days=1)
        if d.weekday() == 6:
            return d + timedelta(days=1)
        return d

    return [
        (observed(date(year, 1, 1)), "New Year's Day"),
        (nth_weekday(1, 0, 3), "Martin Luther King Jr. Day"),
        (nth_weekday(2, 0, 3), "Washington's Birthday"),
        (last_weekday(5, 0), "Memorial Day"),
        (observed(date(year, 6, 19)), "Juneteenth National Independence Day"),
        (observed(date(year, 7, 4)), "Independence Day"),
        (nth_weekday(9, 0, 1), "Labor Day"),
        (nth_weekday(10, 0, 2), "Columbus Day"),
        (observed(date(year, 11, 11)), "Veterans Day"),
        (nth_weekday(11, 3, 4), "Thanksgiving Day"),
        (observed(date(year, 12, 25)), "Christmas Day"),
    ]


# ── CSV import / export ───────────────────────────────
# Every word a program can call its trainees, so that a file exported before the
# word was changed, or taken from another program, still imports.
CSV_PERSON_COLUMNS = ("fellow", "resident", "trainee")


def parse_call_csv(text, trainee="fellow"):
    """Parse a call CSV (``date,shift_type,fellow``) into ``(rows, errors)``.

    The first row must be that header; ``trainee`` is the program's word, which
    the messages use for the third column. Dates are ISO (YYYY-MM-DD). ``rows``
    are ``(row_number, date, type_key, fellow_name)``; ``errors`` are
    ``(row_number, message)``. Blank lines are skipped.
    """
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        return [], [(0, "file is empty")]
    except csv.Error:
        return [], [(1, "not valid CSV")]
    names = [h.strip().lower() for h in header[:3]]
    if names[:2] != ["date", "shift_type"] or names[2:] not in ([word] for word in CSV_PERSON_COLUMNS):
        return [], [(1, f"header must be date,shift_type,{trainee}")]

    rows, errors = [], []
    lines = enumerate(reader, start=2)
    while True:
        try:
            line_no, raw = next(lines)
        except StopIteration:
            break
        except csv.Error:
            errors.append((reader.line_num, "not valid CSV"))
            break
        if not raw or all(not c.strip() for c in raw):
            continue
        if len(raw) != 3:
            errors.append((line_no, f"expected 3 columns: date,shift_type,{trainee}"))
            continue
        d_text, t_text, f_text = (c.strip() for c in raw)
        try:
            d = check_call_date(date.fromisoformat(d_text))
        except ValueError:
            # Never echo the cell back: it is unvalidated user text.
            errors.append((line_no, "invalid date (use YYYY-MM-DD)"))
            continue
        rows.append((line_no, d, t_text, f_text))
    return rows, errors


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def neutralize_cell(value) -> str:
    """Prefix formula-starting cells with an apostrophe (CSV injection)."""
    text = str(value)
    return "'" + text if text[:1] in _FORMULA_PREFIXES else text
