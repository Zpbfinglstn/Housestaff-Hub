"""Rotation rules, wishes, holiday memory and reasons: pure, worked by hand.

September 2026: the 5th is a Saturday, the 7th is Labor Day (Monday), the 14th
and 21st are Mondays. No holiday falls between Sep 8 and Oct 11.
"""

import random
from datetime import date, timedelta

import pytest

from services import call_logic as cl
from services import call_rules as cr

NIGHT = {"key": "weeknight", "weight": 1.0, "days": "weekday"}
CALL = {"key": "weekend_call", "weight": 2.0, "days": "weekend"}
ROUNDS = {"key": "weekend_rounds", "weight": 1.5, "days": "weekend"}
HOLIDAY = {"key": "holiday", "weight": 3.0, "days": "holiday"}
TYPES = [NIGHT, CALL, ROUNDS, HOLIDAY]
WEIGHTS = {t["key"]: t["weight"] for t in TYPES}
NAMES = {d: name for y in range(2024, 2028) for d, name in cl.us_federal_holidays(y)}
SIX = [f"f{i}" for i in range(1, 7)]
PEOPLE = [("a", "Ada"), ("b", "Bo")]


def day(month, number, year=2026):
    return date(year, month, number)


def span(first, last):
    return [first + timedelta(days=k) for k in range((last - first).days + 1)]


def entry(d, name, rotation, am=None, pm=None):
    return {"date": d.isoformat(), "fellow_name": name, "rotation": rotation, "am": am, "pm": pm}


def week(monday, name, rotation, am="Clinic", days=5):
    return [entry(monday + timedelta(days=k), name, rotation, am) for k in range(days)]


def rule(name, weekdays=True, weekends=False):
    return {"name": name, "exempt_weekdays": weekdays, "exempt_weekends": weekends}


def exempt(entries, *rules, holidays=(), aliases=None, first=day(9, 1), last=day(10, 31)):
    schedule = cr.read_schedule(entries, PEOPLE, aliases or {})
    return cr.exempt_pairs(schedule, rules, set(holidays), first, last)


def triples(result):
    return [(a["date"], a["shift_type_key"], a["fellow_id"]) for a in result["assignments"]]


def tally(fellows, shifts, **more):
    return {r["fellow_id"]: r for r in cl.compute_tally(fellows, {}, shifts, WEIGHTS,
                                                        set(NAMES), **more)}


def spread(rows, field):
    return max(r[field] for r in rows.values()) - min(r[field] for r in rows.values())


# ── Reading the schedule ──────────────────────────────
class TestExemptRotation:
    # Ada: Away Sep 14-18, Wards Sep 21-25. Only weekdays are in the file.
    BLOCKS = week(day(9, 14), "Ada", "Away") + week(day(9, 21), "Ada", "Wards")

    def test_weekday_call_only_by_default(self):
        assert exempt(self.BLOCKS, rule("Away")) == {
            ("a", d) for d in span(day(9, 14), day(9, 18))}

    def test_weekend_takes_the_friday_before_it_when_ticked(self):
        """Sat 19 and Sun 20 follow Away's Friday; the next block starts Monday.

        The weekend before the block (12-13) belongs to the week before, which
        the schedule does not cover, so nothing is assumed about it.
        """
        got = exempt(self.BLOCKS, rule("Away", weekends=True))
        assert got == {("a", d) for d in span(day(9, 14), day(9, 20))}

    def test_weekend_before_an_exempt_block_is_not_exempt(self):
        blocks = week(day(9, 14), "Ada", "Wards") + week(day(9, 21), "Ada", "Away")
        got = exempt(blocks, rule("Away", weekends=True))
        assert got == {("a", d) for d in span(day(9, 21), day(9, 27))}

    def test_weekend_call_alone(self):
        got = exempt(self.BLOCKS, rule("Away", weekdays=False, weekends=True))
        assert got == {("a", day(9, 19)), ("a", day(9, 20))}

    def test_a_holiday_goes_with_weekend_call(self):
        monday = [day(9, 14)]
        assert ("a", day(9, 14)) not in exempt(self.BLOCKS, rule("Away"), holidays=monday)
        assert ("a", day(9, 14)) in exempt(
            self.BLOCKS, rule("Away", weekdays=False, weekends=True), holidays=monday)

    def test_a_blank_day_takes_the_entry_before_it(self):
        """Thu and Fri blank follow Wednesday; a blank Monday the last Friday."""
        blocks = (week(day(9, 14), "Ada", "Away", days=3)
                  + [entry(day(9, 22), "Ada", "Wards", "Clinic")])
        got = exempt(blocks, rule("Away"))
        assert got == {("a", d) for d in span(day(9, 14), day(9, 18))} | {("a", day(9, 21))}

    def test_a_week_without_entries_is_never_guessed(self):
        blocks = week(day(9, 14), "Ada", "Away") + week(day(9, 28), "Ada", "Wards")
        got = exempt(blocks, rule("Away", weekends=True))
        assert max(d for _, d in got) == day(9, 20)

    def test_matching_ignores_case_and_spaces(self):
        entries = week(day(9, 14), "  ada ", "away  Rotation")
        assert len(exempt(entries, rule(" AWAY rotation "))) == 5
        assert exempt(entries, rule("Away")) == frozenset()  # never part of a name


class TestNames:
    def test_alias_and_unmatched(self):
        entries = week(day(9, 14), "Dr. A", "Away") + week(day(9, 14), "Zed", "Away")
        bare = cr.read_schedule(entries, PEOPLE, {})
        assert bare.unmatched == ("Dr. A", "Zed") and bare.rotations == {}
        aliased = cr.read_schedule(entries, PEOPLE, {"dr. a": "a"})
        assert aliased.unmatched == ("Zed",) and set(aliased.rotations) == {"a"}
        assert len(exempt(entries, rule("Away"), aliases={"dr. a": "a"})) == 5

    def test_an_alias_beats_a_name_and_case_twins_are_not_guessed(self):
        twins = [("1", "Ada"), ("2", "ADA")]
        assert cr.match_people(["Ada", "ADA", "ada"], twins, {}) == {"Ada": "1", "ADA": "2"}
        assert cr.match_people(["Ada"], twins, {"ada": "2"}) == {"Ada": "2"}


class TestNoCallSessions:
    def test_blocks_its_own_date_only(self):
        entries = [entry(day(9, 18), "Ada", "Wards", "Read", "Fellow Clinic PM"),
                   entry(day(9, 17), "Ada", "Wards", "fellow clinic pm")]
        schedule = cr.read_schedule(entries, PEOPLE, {})
        got = cr.no_call_pairs(schedule, ["Fellow Clinic PM"], day(9, 1), day(9, 30))
        assert got == {("a", day(9, 17)), ("a", day(9, 18))}  # not the weekend after


class TestCoverage:
    def test_uncovered_dates_and_people_without_a_schedule(self):
        """Sep 14-18 for Ada; Sep 14-25 for Bo; asked about Sep 10-30."""
        entries = (week(day(9, 14), "Ada", "Wards") + week(day(9, 14), "Bo", "Wards")
                   + week(day(9, 21), "Bo", "Wards"))
        schedule = cr.read_schedule(entries, PEOPLE, {})
        uncovered, lacking = cr.missing_days(schedule, ["a", "b"], day(9, 10), day(9, 30))
        assert cr.date_ranges(uncovered) == [
            {"start": day(9, 10), "end": day(9, 13)}, {"start": day(9, 28), "end": day(9, 30)}]
        assert lacking == {"a": 7}  # Sep 21-27


# ── Exempt days in auto-fill ──────────────────────────
class TestExemptInAutofill:
    THREE = ["a", "b", "c"]

    def fill(self, first, last, fellows=None, types=(NIGHT,), **more):
        return cl.compute_autofill(first, last, list(types), fellows or self.THREE,
                                   more.pop("baseline", []), [], set(NAMES), WEIGHTS, **more)

    def test_never_booked_and_unmet_when_nobody_is_left(self):
        away = {(f, day(9, 15)) for f in self.THREE} | {("a", day(9, 16))}
        result = self.fill(day(9, 14), day(9, 16), exempt=away)
        assert [u["date"] for u in result["unmet"]] == [day(9, 15)]
        assert not {(f, d) for d, _, f in triples(result)} & away

    def test_target_without_making_up(self):
        """Ten nights, Ada exempt for the first five.

        The first five are Bo's and Cy's (2.5 each), the last five everybody's
        (5/3 each): Ada 1.67, Bo and Cy 4.17.
        """
        away = {("a", d) for d in span(day(9, 14), day(9, 18))}
        result = self.fill(day(9, 14), day(9, 25), exempt=away, make_up_exempt=False)
        assert [b["target_points"] for b in result["balance"]] == [1.67, 4.17, 4.17]
        assert [b["range_points"] for b in result["balance"]] == [2.0, 4.0, 4.0]

    def two_fills(self, make_up):
        """Ada exempt for all of Sep 14-25 (10 nights), then nobody for 10 more."""
        away = {("a", d) for d in span(day(9, 14), day(9, 25)) if d.weekday() < 5}
        first = self.fill(day(9, 14), day(9, 25), exempt=away, make_up_exempt=make_up)
        assert [b["range_points"] for b in first["balance"]] == [0.0, 5.0, 5.0]
        second = self.fill(day(9, 28), day(10, 9), baseline=triples(first), exempt=away,
                           make_up_exempt=make_up)
        return away, first, second

    def test_no_make_up_across_two_successive_fills(self):
        """The second ten nights are shared 10/3 each, as if Ada were level.

        Year to date: Ada 0 + 3.33, Bo and Cy 5 + 3.33.
        """
        away, first, second = self.two_fills(make_up=False)
        assert [b["target_points"] for b in second["balance"]] == [3.33, 8.33, 8.33]
        new = [b["range_points"] for b in second["balance"]]
        assert sorted(new) == [3.0, 3.0, 4.0]

        rows = tally(self.THREE, triples(first) + triples(second), exempt=away,
                     make_up_exempt=False)
        assert [rows[f]["expected_points"] for f in self.THREE] == [3.33, 8.33, 8.33]
        assert rows["a"]["exempt_days"] == 10
        assert rows["a"]["delta_from_mean"] < -2.5  # 20/3 = 6.67 each
        assert all(abs(r["delta_from_expected"]) <= 0.67 for r in rows.values())

    def test_make_up_on_the_other_hand_catches_up(self):
        """Even would be 6.67 each; Ada may take at most 1.5 x 10/3 = 5."""
        _, _, second = self.two_fills(make_up=True)
        assert [b["range_points"] for b in second["balance"]][0] == 5.0

    def test_weekend_call_is_untouched_by_a_weekday_exemption(self):
        """Six fellows, four weeks; f1 is exempt on every weekday.

        Weekends are 8 days x 3.5 = 28 points, 4.67 each; the 20 weeknights are
        shared by the other five, 4 each. So 4.67 and 8.67.
        """
        first, last = day(9, 12), day(10, 9)
        away = {("f1", d) for d in span(first, last) if d.weekday() < 5}
        result = self.fill(first, last, SIX, [NIGHT, CALL, ROUNDS], exempt=away,
                           make_up_exempt=False, weekend_as_block=True)
        assert [b["target_points"] for b in result["balance"]] == [4.67] + [8.67] * 5
        rows = tally(SIX, triples(result))
        assert rows["f1"]["by_type"].keys() <= {"weekend_call", "weekend_rounds"}
        assert 3.0 <= rows["f1"]["weighted_points"] <= 7.0
        assert spread(rows, "weekends_worked") <= 1

    @pytest.mark.parametrize("start", [0, 123, 184])
    @pytest.mark.parametrize("block", [False, True])
    def test_a_year_with_an_exempt_block_is_even_against_fair_shares(self, start, block):
        """60 days without weekday call: weekends and holidays stay even."""
        first, last = date(2026, 7, 1), date(2027, 6, 30)
        begin = first + timedelta(days=start)
        away = {("f1", d) for d in span(begin, begin + timedelta(days=59))
                if d.weekday() < 5 and d not in NAMES}
        result = self.fill(first, last, SIX, TYPES, exempt=away, make_up_exempt=False,
                           weekend_as_block=block)
        rows = tally(SIX, triples(result), exempt=away, make_up_exempt=False)
        assert rows["f1"]["expected_points"] < rows["f2"]["expected_points"] - 5
        assert spread(rows, "delta_from_expected") <= 2.0
        assert spread(rows, "weekends_worked") <= 2
        assert spread(rows, "holiday_shifts") <= 1

    def test_rules_that_touch_nobody_change_nothing(self):
        args = dict(fellows=SIX, types=TYPES, weekend_as_block=True)
        plain = self.fill(day(9, 1), day(11, 30), **args)
        for extra in ({"make_up_exempt": False}, {"exempt": frozenset({("gone", day(9, 9))})},
                      {"prior_holidays": dict.fromkeys(SIX, 0)}):
            assert self.fill(day(9, 1), day(11, 30), **args, **extra) == plain


# ── Whom a shift counts for ───────────────────────────
class TestCredit:
    def test_tally_counts_points_for_the_credited_fellow(self):
        """Bo covered Ada's Saturday: Bo worked 2.0, Ada is credited 2.0."""
        rows = tally(["a", "b"], [(day(9, 12), "weekend_call", "b", "a"),
                                  (day(9, 15), "weeknight", "b", None)])
        assert (rows["a"]["weighted_points"], rows["a"]["worked_points"]) == (2.0, 0.0)
        assert (rows["b"]["weighted_points"], rows["b"]["worked_points"]) == (1.0, 3.0)
        assert (rows["a"]["weekends_worked"], rows["b"]["weekends_worked"]) == (0, 1)
        assert rows["a"]["delta_from_mean"] == 0.5  # mean 3 / 2

    def test_autofill_spacing_follows_the_worker_and_points_the_credit(self):
        """Bo worked Mon Sep 14 for Ada. Tuesday would be back-to-back for Bo
        only, so it is Ada's, although Ada is the one with the point."""
        result = cl.compute_autofill(
            day(9, 15), day(9, 15), [NIGHT], ["a", "b"],
            [(day(9, 14), "weeknight", "b", "a")], [], set(), WEIGHTS)
        assert triples(result) == [(day(9, 15), "weeknight", "a")]
        assert [b["history_points"] for b in result["balance"]] == [1.0, 0.0]


# ── Rather-not dates ──────────────────────────────────
class TestPreferences:
    def test_the_date_moves_and_the_points_do_not(self):
        """Without a wish Ada gets Mon 14; with one she trades it for another night."""
        def fill(wishes):
            return cl.compute_autofill(day(9, 14), day(9, 18), [NIGHT], list("abcde"), [], [],
                                       set(), WEIGHTS, rather_not=wishes)

        before = {f: d for d, _, f in triples(fill(frozenset()))}
        wish = frozenset({("a", before["a"])})
        result = fill(wish)
        after = {f: d for d, _, f in triples(result)}
        assert after["a"] != before["a"] and sorted(after.values()) == sorted(before.values())
        assert result["broken_preferences"] == []
        assert result["balance"] == fill(frozenset())["balance"]

    def test_a_wish_for_everything_gets_nothing(self):
        """Asking for every date off must not mean less call."""
        first, last = day(9, 1), day(9, 30)
        wishes = frozenset(("f1", d) for d in span(first, last))
        plain = cl.compute_autofill(first, last, TYPES, SIX, [], [], set(NAMES), WEIGHTS)
        asked = cl.compute_autofill(first, last, TYPES, SIX, [], [], set(NAMES), WEIGHTS,
                                    rather_not=wishes)
        assert asked["balance"] == plain["balance"]
        mine = [a for a in asked["assignments"] if a["fellow_id"] == "f1"]
        assert mine and asked["broken_preferences"] == mine


@pytest.mark.parametrize("seed", range(20))
def test_wishes_and_memory_never_cost_balance(seed):
    """Random months: recount every plan and compare it with the one without wishes."""
    rng = random.Random(seed)
    fellows = SIX[:rng.randint(3, 6)]
    first = date(2026, 7, 1) + timedelta(days=30 * rng.randrange(9))
    last = first + timedelta(days=rng.choice([30, 60]))
    off = {(f, first + timedelta(days=rng.randrange(28) + k)) for f in fellows for k in range(3)}
    wishes = {(f, first + timedelta(days=start + k)) for f in fellows
              for start in [rng.randrange(25)] for k in range(6)}
    past = [(d, "holiday", rng.choice(fellows)) for d in sorted(NAMES)
            if date(2024, 7, 1) <= d <= date(2026, 6, 30)]
    repeats, counts = cl.holiday_memory(first, last, NAMES, past)
    common = dict(unavailable=off, weekend_as_block=rng.random() < 0.5)
    memory = dict(repeat_holiday=repeats, prior_holidays=counts)

    def fill(**more):
        return cl.compute_autofill(first, last, TYPES, fellows, [], [], set(NAMES), WEIGHTS,
                                   **common, **more)

    plain, remembered = fill(), fill(**memory)
    wished = fill(**memory, rather_not=wishes)
    rows = [tally(fellows, triples(r)) for r in (plain, remembered, wished)]

    def hits(result, pairs):
        return sum((f, d) in pairs for d, _, f in triples(result))

    for result, counted in ((remembered, rows[1]), (wished, rows[2])):
        assert sorted(t[:2] for t in triples(result)) == sorted(t[:2] for t in triples(plain))
        assert not hits(result, off)
        assert sum(r["constraint"] != "weekend_as_block" for r in result["relaxed"]) <= sum(
            r["constraint"] != "weekend_as_block" for r in plain["relaxed"])
        for field in ("weighted_points", "weekends_worked", "holiday_shifts"):
            assert spread(counted, field) <= spread(rows[0], field) + 1e-9
    # Rather-not dates leave every single total alone, not only the spread.
    assert [r["weighted_points"] for r in rows[1].values()] == [
        r["weighted_points"] for r in rows[2].values()]
    assert wished["balance"] == remembered["balance"]
    assert hits(remembered, repeats) <= hits(plain, repeats)
    assert hits(wished, wishes) <= hits(remembered, wishes)
    assert len(wished["broken_preferences"]) == hits(wished, wishes)
    assert wished == fill(**memory, rather_not=wishes)  # deterministic


# ── Holiday memory ────────────────────────────────────
class TestHolidayMemory:
    def test_what_is_remembered(self):
        """Filling December 2026: 2025-26 is last year, 2024-25 the one before.

        Christmas 2025 (a) repeats. Christmas 2024 (b) is two years back: it
        only counts. July 3 2026 (c) is in the current year: neither.
        """
        past = [(day(12, 25, 2025), "holiday", "a"), (day(12, 25, 2025), "weeknight", "a"),
                (day(11, 27, 2025), "holiday", "a"), (day(12, 25, 2024), "holiday", "b"),
                (day(7, 3), "holiday", "c"), (day(12, 24, 2025), "weeknight", "b")]
        repeats, counts = cl.holiday_memory(day(12, 1), day(12, 31), NAMES, past)
        assert repeats == {("a", day(12, 25))}
        assert counts == {"a": 2, "b": 1}

    def test_a_repeated_holiday_changes_hands(self):
        """December has one holiday, so it is traded for three weeknights."""
        args = (day(12, 1), day(12, 31), TYPES, SIX, [], [], set(NAMES), WEIGHTS)
        plain = cl.compute_autofill(*args)
        holder = next(f for d, _, f in triples(plain) if d == day(12, 25))
        result = cl.compute_autofill(*args, repeat_holiday=frozenset({(holder, day(12, 25))}))
        assert next(f for d, _, f in triples(result) if d == day(12, 25)) != holder
        assert result["repeated_holidays"] == []
        assert spread(tally(SIX, triples(result)), "weighted_points") <= spread(
            tally(SIX, triples(plain)), "weighted_points")

    def test_repeats_when_nobody_else_can(self):
        result = cl.compute_autofill(
            day(12, 25), day(12, 25), [HOLIDAY], ["a", "b"], [], [], set(NAMES), WEIGHTS,
            unavailable=frozenset({("b", day(12, 25))}),
            repeat_holiday=frozenset({("a", day(12, 25))}))
        assert result["repeated_holidays"] == result["assignments"]
        assert result["assignments"][0]["fellow_id"] == "a"

    def test_past_holidays_break_a_tie_but_not_the_balance(self):
        """One holiday, two fellows. Level: the one with fewer past holidays."""
        def holder(baseline):
            return cl.compute_autofill(
                day(12, 25), day(12, 25), [HOLIDAY], ["a", "b"], baseline, [], set(NAMES),
                WEIGHTS, prior_holidays={"a": 4, "b": 1})["assignments"][0]["fellow_id"]

        assert holder([]) == "b"
        assert holder([(day(9, 9), "weeknight", "b")]) == "a"  # b already carries more


# ── Reasons ───────────────────────────────────────────
class TestReasons:
    STORED = [(day(8, 1), "weekend_call", "a"), (day(8, 4), "weeknight", "b"),
              (day(6, 30), "weeknight", "c")]  # Jun 30 is in the year before

    def explain(self, plan, **more):
        return cl.explain_assignments(plan, self.STORED, ["a", "b", "c"], WEIGHTS, set(NAMES),
                                      more.pop("time_off", frozenset()), **more)

    def test_worked_by_hand(self):
        """Before: a 2, b 1, c 0, average 1. The plan gives a a night (3 points
        after) and c the weekend call (2 points), so the average becomes 6 / 3 = 2.
        Weekends: a and c one each, average 2/3."""
        plan = [(day(9, 9), "weeknight", "a"), (day(9, 12), "weekend_call", "c")]
        first, second = self.explain(
            plan, time_off=frozenset({("b", day(9, 9))}),
            exempt=frozenset({("b", day(9, 9)), ("c", day(9, 9))}))
        assert first == (
            "Before this fill: 2 points (team average 1) this academic year. "
            "After it: 3 points (team average 2). "
            "Unavailable: 2 of 2 others (1 time off, 1 exempt rotation).")
        assert second == (
            "Before this fill: 0 points (team average 1) this academic year. "
            "After it: 1 weekend worked (team average 0.67). "
            "Unavailable: 0 of 2 others.")

    def test_holiday_wish_repeat_and_own_share(self):
        """b is exempt on Aug 4 (one weekday) and nothing is made up. The 2
        points of Aug 1 and 3 of Labor Day are shared by three (1.67); the
        point of Aug 4 by a and c. So b owes 1.67."""
        text = self.explain(
            [(day(9, 7), "holiday", "b")], exempt=frozenset({("b", day(8, 4))}),
            make_up_exempt=False, rather_not=frozenset({("b", day(9, 7))}),
            repeat_holiday=frozenset({("b", day(9, 7))}))[0]
        assert "After it: 1 holiday shift (team average 0.33)." in text
        assert "Own fair share is 1.67 points, with 1 exempt day this academic year." in text
        assert "Also worked this holiday last academic year." in text
        assert text.endswith("Falls on a rather-not date.")

    @pytest.mark.parametrize("seed", range(5))
    def test_true_against_the_final_plan(self, seed):
        """Recount points and unavailable people without the module's help."""
        rng = random.Random(seed)
        first, last = day(9, 1), day(10, 31)
        off = {(f, first + timedelta(days=rng.randrange(50) + k)) for f in SIX for k in range(8)}
        wishes = {(f, first + timedelta(days=rng.randrange(50) + k)) for f in SIX for k in range(5)}
        plan = triples(cl.compute_autofill(first, last, TYPES, SIX, [], [], set(NAMES), WEIGHTS,
                                           unavailable=off, rather_not=wishes))
        reasons = cl.explain_assignments(plan, [], SIX, WEIGHTS, set(NAMES), frozenset(off),
                                         rather_not=frozenset(wishes))
        assert len(reasons) == len(plan)
        for (d, _, fid), text in zip(plan, reasons):
            if d in NAMES:
                own = len([1 for x, _, f in plan if f == fid and x in NAMES])
                assert f"After it: {own} holiday shift" in text
            elif d.weekday() > 4:
                own = len({x - timedelta(days=x.weekday() - 5)
                           for x, _, f in plan if f == fid and x.weekday() > 4})
                assert f"After it: {own} weekend" in text
            else:
                own = sum(WEIGHTS[k] for _, k, f in plan if f == fid)
                assert f"After it: {own:g} points" in text
            away = sum((f, d) in off for f in SIX if f != fid)
            causes = f" ({away} time off)" if away else ""
            assert f"Unavailable: {away} of 5 others{causes}." in text
            assert ("rather-not" in text) == ((fid, d) in wishes)
            assert not any(f in text for f in SIX)


def test_full_year_with_every_rule_stays_fast():
    import time

    first, last = date(2026, 7, 1), date(2027, 6, 30)
    past = [(d, "holiday", SIX[i % 6]) for i, d in enumerate(sorted(NAMES)) if d < first]
    repeats, counts = cl.holiday_memory(first, last, NAMES, past)
    wishes = {(f, first + timedelta(days=45 * i + k)) for i, f in enumerate(SIX) for k in range(20)}
    away = {("f1", d) for d in span(first, first + timedelta(days=60)) if d.weekday() < 5}
    began = time.monotonic()
    result = cl.compute_autofill(first, last, TYPES, SIX, [], [], set(NAMES), WEIGHTS,
                                 exempt=away, make_up_exempt=False, rather_not=wishes,
                                 repeat_holiday=repeats, prior_holidays=counts)
    assert time.monotonic() - began < 5.0
    assert result["unmet"] == [] and result["repeated_holidays"] == []
    rows = tally(SIX, triples(result), exempt=away, make_up_exempt=False)
    assert spread(rows, "delta_from_expected") <= 2.0
