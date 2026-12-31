"""Pure conference logic: which dates a rule gives, and whose turn it is."""

from datetime import date, timedelta

import pytest

from services import conference_fairness as fairness
from services.conference_dates import Rule, next_slot, occurrences, pair_slots

D = date


def rule(recurrence="weekly", start=D(2026, 9, 3), **extra):  # a Thursday
    return Rule(recurrence=recurrence, start=start, **{"weekday": 3, **extra})


class TestOccurrences:
    @pytest.mark.parametrize("weeks", range(1, 13))
    def test_every_n_weeks(self, weeks):
        found = occurrences(rule(interval_weeks=weeks), D(2026, 9, 1), D(2027, 9, 1))
        assert found[0] == D(2026, 9, 3)
        assert {b - a for a, b in zip(found, found[1:])} == {timedelta(weeks=weeks)}

    def test_the_rhythm_is_counted_from_the_start_not_from_the_window(self):
        every_third = rule(interval_weeks=3)
        whole = occurrences(every_third, D(2026, 9, 1), D(2027, 6, 30))
        later = occurrences(every_third, D(2027, 1, 1), D(2027, 6, 30))
        assert later == [d for d in whole if d >= D(2027, 1, 1)]

    def test_starts_on_the_first_such_weekday(self):
        assert occurrences(rule(start=D(2026, 9, 1)), D(2026, 1, 1), D(2026, 9, 10)) == [
            D(2026, 9, 3), D(2026, 9, 10)]

    def test_monthly_on_the_second_thursday(self):
        assert occurrences(rule("monthly", month_week=2), D(2026, 9, 1), D(2026, 12, 31)) == [
            D(2026, 9, 10), D(2026, 10, 8), D(2026, 11, 12), D(2026, 12, 10)]

    def test_monthly_on_the_last_thursday(self):
        assert occurrences(rule("monthly", month_week=-1), D(2026, 9, 1), D(2026, 12, 31)) == [
            D(2026, 9, 24), D(2026, 10, 29), D(2026, 11, 26), D(2026, 12, 31)]

    def test_end_date_is_inclusive(self):
        assert occurrences(rule(end=D(2026, 9, 17)), D(2026, 9, 1), D(2027, 1, 1))[-1] == D(2026, 9, 17)

    def test_no_rule_gives_no_dates(self):
        assert occurrences(Rule("none"), D(2026, 9, 1), D(2027, 9, 1)) == []

    def test_next_slot(self):
        assert next_slot(rule(interval_weeks=2), D(2026, 9, 3)) == D(2026, 9, 17)
        assert next_slot(rule(end=D(2026, 9, 9)), D(2026, 9, 3)) is None
        assert next_slot(Rule("none"), D(2026, 9, 3)) is None


class TestPairing:
    """Which new date each old date turns into when the rule changes."""

    def pair(self, old, new, **options):
        first, last = D(2026, 9, 1), D(2026, 12, 31)
        return pair_slots(old, new, occurrences(old, first, last),
                          occurrences(new, first, last), **options)

    def test_another_weekday_moves_each_date_within_its_week(self):
        found = self.pair(rule(), rule(weekday=2, start=D(2026, 9, 2)))
        assert found[D(2026, 9, 10)] == D(2026, 9, 9)
        assert found[D(2026, 11, 26)] == D(2026, 11, 25)

    def test_fewer_dates_keep_only_the_ones_that_still_fit(self):
        found = self.pair(rule(), rule(interval_weeks=2))
        assert D(2026, 9, 10) not in found and found[D(2026, 9, 17)] == D(2026, 9, 17)

    def test_fourth_to_last_stays_in_its_month(self):
        found = self.pair(rule("monthly", month_week=4), rule("monthly", month_week=-1))
        assert found[D(2026, 10, 22)] == D(2026, 10, 29)
        assert found[D(2026, 9, 24)] == D(2026, 9, 24)

    def test_a_later_start_does_not_push_everyone(self):
        found = self.pair(rule(), rule(start=D(2026, 9, 17)))
        assert D(2026, 9, 3) not in found and found[D(2026, 9, 17)] == D(2026, 9, 17)

    def test_in_order(self):
        found = self.pair(rule(), rule(start=D(2026, 9, 10)), in_order=True)
        assert found[D(2026, 9, 3)] == D(2026, 9, 10)


class TestSuggest:
    PEOPLE = [("a", "Ada"), ("b", "Bo"), ("c", "Cy")]

    def suggest(self, days, turns=None, overall=None, open_=1, available=None):
        slots = [fairness.Slot(f"s{n}", day, open_, frozenset()) for n, day in enumerate(days)]
        return fairness.suggest(
            slots, self.PEOPLE, available or (lambda person_id, day: True),
            {k: list(v) for k, v in (turns or {}).items()},
            {k: list(v) for k, v in (overall or turns or {}).items()})

    def picks(self, *args, **kwargs):
        return [p.person_id for p in self.suggest(*args, **kwargs)]

    def test_fewest_turns_first_then_everyone_once(self):
        days = [D(2026, 10, 1) + timedelta(weeks=n) for n in range(6)]
        picks = self.picks(days, {"a": [D(2026, 9, 3)]})
        assert picks[:2] == ["b", "c"]
        assert sorted(picks) == ["a", "a", "b", "b", "b", "c"] or sorted(picks).count("a") == 2

    def test_equal_turns_go_to_the_longest_since_last(self):
        turns = {"a": [D(2026, 9, 17)], "b": [D(2026, 9, 3)], "c": [D(2026, 9, 10)]}
        assert self.picks([D(2026, 10, 1)], turns) == ["b"]

    def test_last_years_turns_only_break_ties(self):
        turns = {"a": [D(2025, 9, 1), D(2025, 10, 1), D(2026, 1, 8)], "b": [D(2026, 6, 25)],
                 "c": [D(2026, 7, 2)]}
        assert self.picks([D(2026, 9, 3)], turns) == ["a"]

    def test_a_turn_booked_right_after_counts_as_recent(self):
        turns = {"a": [D(2026, 10, 8)], "b": [D(2026, 9, 3)], "c": [D(2026, 9, 10)]}
        assert self.picks([D(2026, 10, 1)], turns) == ["b"]

    def test_unavailable_people_are_never_picked(self):
        assert self.picks([D(2026, 10, 1)], available=lambda p, day: p == "c") == ["c"]
        assert self.picks([D(2026, 10, 1)], available=lambda p, day: False) == []

    def test_turns_count_within_the_academic_year_of_the_setting(self, monkeypatch):
        """The turn year follows the start month: a January-2027 turn is this
        year's from a July start, a March-2026 turn is this year's from a
        January start, and the other's pick flips with it."""
        from services import call_logic
        people = [("a", "Ada"), ("b", "Bo")]
        slots = [fairness.Slot("s0", D(2026, 9, 3), 1, frozenset())]
        turns = {"a": [D(2027, 1, 15)], "b": [D(2026, 3, 1)]}

        def pick():
            found = fairness.suggest(slots, people, lambda p, day: True,
                                     {k: list(v) for k, v in turns.items()},
                                     {k: list(v) for k, v in turns.items()})
            return found[0].person_id

        monkeypatch.setattr(call_logic, "_START_MONTH", 7)
        assert pick() == "b"  # Bo's March turn lies outside the Jul year
        monkeypatch.setattr(call_logic, "_START_MONTH", 1)
        assert pick() == "a"  # now Bo's turn is the this-year one

    def test_nobody_twice_in_one_session_or_on_one_day(self):
        assert sorted(self.picks([D(2026, 10, 1)], open_=5)) == ["a", "b", "c"]
        assert len(set(self.picks([D(2026, 10, 1), D(2026, 10, 1)]))) == 2
        assert self.picks([D(2026, 10, 1)], overall={"a": [D(2026, 10, 1)]}) == ["b"]

    def test_turns_elsewhere_decide_between_equals(self):
        assert self.picks([D(2026, 10, 1)], {}, {"a": [D(2026, 9, 1)], "b": [D(2026, 9, 2)]}) == ["c"]

    def test_a_hundred_people_share_two_years_evenly(self):
        people = [(f"p{n:03}", f"P{n:03}") for n in range(100)]
        slots = [fairness.Slot(f"s{n}", D(2026, 7, 2) + timedelta(weeks=n), 2, frozenset())
                 for n in range(52)]
        picked = [p.person_id for p in fairness.suggest(slots, people, lambda p, d: True, {}, {})]
        assert len(picked) == 104
        assert max(picked.count(p) for p, _ in people) - min(picked.count(p) for p, _ in people) <= 1
