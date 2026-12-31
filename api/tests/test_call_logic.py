"""Phase 4 call logic: hand-computed tallies, warnings and autofill.

Pure functions only — no DB, no app. Every expectation here is computed by
hand (dates verified against the real 2026 calendar: 2026-09-05 is a Saturday,
2026-09-07 is Labor Day, the academic year containing 2026-09-07 runs
2026-07-01..2027-06-30).
"""

import random
from collections import Counter
from datetime import date, timedelta

import pytest

from services import call_logic as cl

WEEKEND_CALL = {"key": "weekend_call", "weight": 2.0, "days": "weekend"}
WEEK_NIGHT = {"key": "weeknight", "weight": 1.0, "days": "weekday"}
WEEKEND_ROUNDS = {"key": "weekend_rounds", "weight": 1.5, "days": "weekend"}
HOLIDAY = {"key": "holiday", "weight": 3.0, "days": "holiday"}
ALL_TYPES = [WEEK_NIGHT, WEEKEND_CALL, WEEKEND_ROUNDS, HOLIDAY]
WEIGHTS = {t["key"]: t["weight"] for t in ALL_TYPES}
SIX = [f"f{i}" for i in range(1, 7)]
HOLIDAYS = {d for year in (2026, 2027) for d, _ in cl.us_federal_holidays(year)}


def triples(result):
    return [(a["date"], a["shift_type_key"], a["fellow_id"]) for a in result["assignments"]]


def days_off(fellow, start, days):
    return {(fellow, start + timedelta(days=i)) for i in range(days)}


def spread(rows, field):
    return max(r[field] for r in rows) - min(r[field] for r in rows)


# ── Calendar helpers ──────────────────────────────────
class TestCalendar:
    def test_weekend_key_maps_sunday_to_preceding_saturday(self):
        assert cl.weekend_key(date(2026, 9, 5)) == date(2026, 9, 5)  # Sat
        assert cl.weekend_key(date(2026, 9, 6)) == date(2026, 9, 5)  # Sun
        assert cl.is_weekend(date(2026, 9, 7)) is False  # Mon

    def test_day_class_holiday_beats_weekend_beats_weekday(self):
        holidays = {date(2026, 9, 7)}  # Labor Day, a Monday
        assert cl.day_class(date(2026, 9, 7), holidays) == "holiday"
        assert cl.day_class(date(2026, 9, 5), holidays) == "weekend"
        assert cl.day_class(date(2026, 9, 8), holidays) == "weekday"

    def test_type_applies_respects_day_class(self):
        holidays = {date(2026, 9, 7)}
        assert cl.type_applies("weekday", date(2026, 9, 8), holidays) is True
        assert cl.type_applies("weekday", date(2026, 9, 7), holidays) is False
        assert cl.type_applies("weekend", date(2026, 9, 5), holidays) is True
        assert cl.type_applies("holiday", date(2026, 9, 7), holidays) is True
        assert cl.type_applies("any", date(2026, 9, 8), holidays) is True

    @pytest.mark.parametrize(
        "day,expected",
        [
            (date(2026, 7, 1), (date(2026, 7, 1), date(2027, 6, 30))),
            (date(2026, 6, 30), (date(2025, 7, 1), date(2026, 6, 30))),
            (date(2026, 9, 7), (date(2026, 7, 1), date(2027, 6, 30))),
            (date(2027, 6, 30), (date(2026, 7, 1), date(2027, 6, 30))),
        ],
    )
    def test_academic_year_boundaries(self, day, expected):
        assert cl.academic_year(day) == expected

    def test_academic_year_follows_the_start_month(self, monkeypatch):
        """A January start makes the year the calendar year; a September
        start runs Sep 1 to Aug 31. The default July is covered above."""
        monkeypatch.setattr(cl, "_START_MONTH", 1)
        assert cl.academic_year(date(2026, 6, 30)) == (date(2026, 1, 1), date(2026, 12, 31))
        assert cl.academic_year(date(2026, 1, 1)) == (date(2026, 1, 1), date(2026, 12, 31))
        assert cl.academic_year(date(2025, 12, 31)) == (date(2025, 1, 1), date(2025, 12, 31))
        monkeypatch.setattr(cl, "_START_MONTH", 9)
        assert cl.academic_year(date(2026, 8, 31)) == (date(2025, 9, 1), date(2026, 8, 31))
        assert cl.academic_year(date(2026, 9, 1)) == (date(2026, 9, 1), date(2027, 8, 31))


# ── Tally ─────────────────────────────────────────────
class TestTally:
    def test_hand_computed_equity(self):
        """a: Sat+Sun weekend_call (4.0); b: holiday (3.0); c: nothing."""
        holidays = {date(2026, 9, 7)}
        weights = {"weekend_call": 2.0, "holiday": 3.0}
        shifts = [
            (date(2026, 9, 5), "weekend_call", "a"),
            (date(2026, 9, 6), "weekend_call", "a"),
            (date(2026, 9, 7), "holiday", "b"),
        ]
        rows = cl.compute_tally(["a", "b", "c"], {"a": "A", "b": "B", "c": "C"},
                                shifts, weights, holidays)
        by_id = {r["fellow_id"]: r for r in rows}
        # mean = (4 + 3 + 0) / 3 = 2.3333
        assert by_id["a"]["weekend_shifts"] == 2
        assert by_id["a"]["weekends_worked"] == 1  # Sat+Sun pair counts once
        assert by_id["a"]["weighted_points"] == 4.0
        assert by_id["a"]["delta_from_mean"] == pytest.approx(1.67, abs=0.01)
        assert by_id["b"]["holiday_shifts"] == 1
        assert by_id["b"]["weighted_points"] == 3.0
        assert by_id["b"]["delta_from_mean"] == pytest.approx(0.67, abs=0.01)
        # Zero-shift fellow is included in the mean.
        assert by_id["c"]["total"] == 0
        assert by_id["c"]["weighted_points"] == 0.0
        assert by_id["c"]["delta_from_mean"] == pytest.approx(-2.33, abs=0.01)

    def test_shifts_by_non_listed_fellows_are_ignored(self):
        rows = cl.compute_tally(["a"], {"a": "A"}, [(date(2026, 9, 5), "x", "zz")],
                                {"x": 1.0}, set())
        assert rows[0]["total"] == 0

    def test_unknown_type_key_weighs_zero(self):
        rows = cl.compute_tally(["a"], {"a": "A"}, [(date(2026, 9, 5), "mystery", "a")],
                                {}, set())
        assert rows[0]["weighted_points"] == 0.0
        assert rows[0]["by_type"] == {"mystery": 1}

    def test_deltas_are_measured_from_the_mean_of_all_active_fellows(self):
        """Six fellows, four types, two with nothing.

        a: weeknight 1 + weekend_call 2 = 3.0      b: rounds 1.5 + 1.5 = 3.0
        c: holiday 3 + weeknight 1 + 1 = 5.0       d: weeknight = 1.0
        e, f: 0.0.  Total 12.0, mean 12 / 6 = 2.0 (it would be 3.0 over the
        four who worked).
        """
        shifts = [
            (date(2026, 9, 1), "weeknight", "a"), (date(2026, 9, 5), "weekend_call", "a"),
            (date(2026, 9, 5), "weekend_rounds", "b"), (date(2026, 9, 6), "weekend_rounds", "b"),
            (date(2026, 9, 7), "holiday", "c"), (date(2026, 9, 10), "weeknight", "c"),
            (date(2026, 9, 15), "weeknight", "c"), (date(2026, 9, 16), "weeknight", "d"),
        ]
        rows = cl.compute_tally(list("abcdef"), {}, shifts, WEIGHTS, HOLIDAYS)
        assert [r["weighted_points"] for r in rows] == [3.0, 3.0, 5.0, 1.0, 0.0, 0.0]
        assert [r["delta_from_mean"] for r in rows] == [1.0, 1.0, 3.0, -1.0, -2.0, -2.0]
        assert [r["weekend_shifts"] for r in rows] == [1, 2, 0, 0, 0, 0]
        assert [r["weekends_worked"] for r in rows] == [1, 1, 0, 0, 0, 0]
        assert [r["holiday_shifts"] for r in rows] == [0, 0, 1, 0, 0, 0]
        assert rows[2]["by_type"] == {"holiday": 1, "weeknight": 2}

    def test_empty_pool_does_not_divide_by_zero(self):
        assert cl.compute_tally([], {}, [], {}, set()) == []


# ── Warnings ──────────────────────────────────────────
def _warn_codes(row):
    return {w["code"] for w in row["warnings"]}


class TestWarnings:
    def test_back_to_back_and_frequent(self):
        shifts = [
            (date(2026, 9, 1), "weeknight", "a"),
            (date(2026, 9, 2), "weeknight", "a"),  # gap 1 -> back_to_back
            (date(2026, 9, 4), "weeknight", "a"),  # gap 2 from Sep 2 -> frequent
        ]
        row = cl.compute_tally(["a"], {"a": "A"}, shifts, {"weeknight": 1.0}, set())[0]
        assert _warn_codes(row) == {"back_to_back", "frequent"}

    def test_consecutive_weekends(self):
        shifts = [
            (date(2026, 8, 15), "weekend_call", "a"),  # Sat
            (date(2026, 8, 22), "weekend_call", "a"),  # next Sat, keys 7 apart
        ]
        row = cl.compute_tally(["a"], {"a": "A"}, shifts, {"weekend_call": 2.0}, set())[0]
        assert "consecutive_weekends" in _warn_codes(row)

    def test_time_off_warning(self):
        shifts = [(date(2026, 9, 5), "weekend_call", "a")]
        row = cl.compute_tally(["a"], {"a": "A"}, shifts, {"weekend_call": 2.0}, set(),
                               unavailable={("a", date(2026, 9, 5))})[0]
        assert "time_off" in _warn_codes(row)

    def test_clean_schedule_has_no_warnings(self):
        shifts = [
            (date(2026, 9, 8), "weeknight", "a"),
            (date(2026, 9, 15), "weeknight", "a"),
        ]
        row = cl.compute_tally(["a"], {"a": "A"}, shifts, {"weeknight": 1.0}, set())[0]
        assert row["warnings"] == []


    def test_spacing_is_checked_across_the_edge_of_the_range(self):
        """Tally for September: Aug 31 is not counted but still back-to-back."""
        row = cl.compute_tally(
            ["a"], {}, [(date(2026, 9, 1), "weeknight", "a")], WEIGHTS, set(),
            nearby=[(date(2026, 8, 31), "weeknight", "a"),
                    # Both outside the range: not this report's business.
                    (date(2026, 8, 30), "weekend_call", "a")])[0]
        assert row["total"] == 1 and row["weighted_points"] == 1.0
        warned = {w["code"]: w["dates"] for w in row["warnings"]}
        assert warned == {"back_to_back": ["2026-08-31", "2026-09-01"],
                          "frequent": ["2026-08-30", "2026-09-01"]}


# ── Swap preview warnings ─────────────────────────────
class TestSwapNewWarnings:
    """swap_new_warnings: only what the swap newly introduces (hand-worked)."""

    @staticmethod
    def _codes(warnings):
        return {w["code"]: w["dates"] for w in warnings}

    def test_back_to_back(self):
        # Bo works Mon Sep 7; the swap brings Tue Sep 8.
        got = self._codes(cl.swap_new_warnings({date(2026, 9, 7)}, date(2026, 9, 8)))
        assert got == {"back_to_back": ["2026-09-07", "2026-09-08"]}

    def test_frequent(self):
        # Sep 1 and Sep 3 are two apart: "more often than every third day".
        got = self._codes(cl.swap_new_warnings({date(2026, 9, 1)}, date(2026, 9, 3)))
        assert got == {"frequent": ["2026-09-01", "2026-09-03"]}

    def test_consecutive_weekends(self):
        # Sat Sep 5 already worked; the swap brings Sat Sep 12.
        got = self._codes(cl.swap_new_warnings({date(2026, 9, 5)}, date(2026, 9, 12)))
        assert got == {"consecutive_weekends": ["2026-09-05", "2026-09-12"]}

    def test_across_the_jun_30_jul_1_boundary(self):
        # Tue Jun 30 worked; the swap brings Wed Jul 1 — consecutive across
        # the academic-year boundary.
        got = self._codes(cl.swap_new_warnings({date(2026, 6, 30)}, date(2026, 7, 1)))
        assert got == {"back_to_back": ["2026-06-30", "2026-07-01"]}

    def test_neighbour_outside_the_month_is_included(self):
        # Aug 31 (Mon) sits outside a September window; the swap onto Sep 1
        # still breaks back-to-back.
        got = self._codes(cl.swap_new_warnings({date(2026, 8, 31)}, date(2026, 9, 1)))
        assert got == {"back_to_back": ["2026-08-31", "2026-09-01"]}

    def test_existing_warning_is_not_reported_again(self):
        # Back-to-back Sep 1-2 already stands; an isolated Sep 24 adds nothing.
        assert cl.swap_new_warnings({date(2026, 9, 1), date(2026, 9, 2)},
                                    date(2026, 9, 24)) == []
        # Consecutive weekends Sep 5 + Sep 12 already stand; Tue Sep 8 is isolated.
        assert cl.swap_new_warnings({date(2026, 9, 5), date(2026, 9, 12)},
                                    date(2026, 9, 8)) == []

    def test_clean_schedule_gets_no_warnings(self):
        assert cl.swap_new_warnings({date(2026, 9, 1)}, date(2026, 9, 10)) == []

    def test_extending_an_existing_run_is_reported(self):
        # Sep 1-2 back-to-back stands; the swap onto Sep 3 lengthens it, so
        # the changed warning is reported.
        got = self._codes(cl.swap_new_warnings(
            {date(2026, 9, 1), date(2026, 9, 2)}, date(2026, 9, 3)))
        assert got == {"back_to_back": ["2026-09-01", "2026-09-02", "2026-09-03"],
                       "frequent": ["2026-09-01", "2026-09-03"]}


# ── Fair totals ───────────────────────────────────────
class TestFairTargets:
    def test_levels_history(self):
        # 6 points to share, history 4/1/1: level 4 -> 0, 3, 3 (12 / 3 = 4 each).
        assert cl.fair_targets(6, [4, 1, 1], [0, 0, 0], [30] * 3) == pytest.approx([0, 3, 3])

    def test_catch_up_is_limited(self):
        # Even share 60 / 6 = 10. The newcomer is 40 behind but aims at 15
        # (1.5 x 10); the other 45 points are split five ways, 9 each.
        shares = cl.fair_targets(60, [40] * 5 + [0], [0] * 6, [30] * 6)
        assert shares == pytest.approx([9] * 5 + [15])

    def test_share_is_prorated_only_for_long_absence(self):
        # Two of 13 weeks off: an even share still fits, so no discount.
        assert cl.fair_targets(120, [0] * 6, [0] * 6, [77] + [91] * 5) == pytest.approx([20] * 6)
        # Nine of 13 weeks off: 1.5 x 120 x 28 / (28 + 5 x 91) = 10.43.
        shares = cl.fair_targets(120, [0] * 6, [0] * 6, [28] + [91] * 5)
        assert shares[0] == pytest.approx(10.435, abs=0.001)
        assert sum(shares) == pytest.approx(120)

    def test_what_is_already_held_is_never_taken_away(self):
        assert cl.fair_targets(10, [0, 0], [8, 0], [30, 30]) == pytest.approx([8, 2])


# ── Autofill ──────────────────────────────────────────
class TestAutofill:
    def test_four_fellows_four_weekends_block_gives_each_exactly_one(self):
        """Hand-computed: 4 weekends Aug 15..Sep 6, block mode, 4 fellows."""
        start, end = date(2026, 8, 15), date(2026, 9, 6)  # Sat..Sun, 4 weekends
        candidates = ["f1", "f2", "f3", "f4"]
        result = cl.compute_autofill(start, end, [WEEKEND_CALL], candidates, [], [],
                                     set(), {"weekend_call": 2.0},
                                     weekend_as_block=True)
        assert result["unmet"] == []
        assert result["relaxed"] == []
        # 4 block slots -> 8 assignments, two per fellow.
        assert len(result["assignments"]) == 8
        per_fellow = {}
        for a in result["assignments"]:
            per_fellow.setdefault(a["fellow_id"], []).append(a["date"])
        assert set(per_fellow) == set(candidates)
        for fid, dates in per_fellow.items():
            assert len(dates) == 2
            sats = [d for d in dates if d.weekday() == 5]
            suns = [d for d in dates if d.weekday() == 6]
            assert len(sats) == 1 and len(suns) == 1
            assert cl.weekend_key(sats[0]) == cl.weekend_key(suns[0])  # same weekend
        # Each fellow worked exactly one weekend and earned 4.0 points.
        triples = [(a["date"], a["shift_type_key"], a["fellow_id"])
                   for a in result["assignments"]]
        rows = cl.compute_tally(candidates, {}, triples,
                                {"weekend_call": 2.0}, set())
        for row in rows:
            assert row["weekends_worked"] == 1
            assert row["weighted_points"] == 4.0
            assert row["delta_from_mean"] == 0.0

    def test_fellow_with_history_gets_fewer_new_shifts(self):
        """f1 carries 3.0 points of July history; f2/f3 start empty.

        Range Sep 8..11 (Tue..Fri; Sep 7 is a holiday so weeknight does not
        apply). Hand-traced greedy: f2->Sep 8, f3->Sep 9, f2->Sep 10,
        f3->Sep 11, so f1 (history) gets zero new shifts.
        """
        start, end = date(2026, 9, 7), date(2026, 9, 11)
        holidays = {date(2026, 9, 7)}  # Labor Day: weeknight type skipped
        baseline = [
            (date(2026, 7, 6), "weeknight", "f1"),
            (date(2026, 7, 7), "weeknight", "f1"),
            (date(2026, 7, 8), "weeknight", "f1"),
        ]
        result = cl.compute_autofill(start, end, [WEEK_NIGHT], ["f1", "f2", "f3"],
                                     baseline, [], holidays, {"weeknight": 1.0})
        assert result["unmet"] == []
        counts = {}
        for a in result["assignments"]:
            counts[a["fellow_id"]] = counts.get(a["fellow_id"], 0) + 1
        assert counts.get("f1", 0) == 0
        assert counts.get("f2", 0) == 2
        assert counts.get("f3", 0) == 2
        assert sum(counts.values()) == 4  # Sep 8,9,10,11 all filled

    def test_unavailable_is_never_assigned(self):
        result = cl.compute_autofill(
            date(2026, 9, 8), date(2026, 9, 9), [WEEK_NIGHT], ["f1", "f2"],
            [], [], set(), {"weeknight": 1.0},
            unavailable={("f1", date(2026, 9, 8)), ("f2", date(2026, 9, 8))},
        )
        # Sep 8 has no available fellow; Sep 9 goes to f1.
        assert any(u["date"] == date(2026, 9, 8) for u in result["unmet"])
        assert all(a["date"] != date(2026, 9, 8) for a in result["assignments"])

    def test_existing_assignments_are_kept_and_counted(self):
        existing = [(date(2026, 9, 8), "weeknight", "f1")]
        result = cl.compute_autofill(
            date(2026, 9, 7), date(2026, 9, 9), [WEEK_NIGHT], ["f1", "f2"],
            [], existing, {date(2026, 9, 7)}, {"weeknight": 1.0},
        )
        # Sep 7 is a holiday (no weeknight slot); Sep 8 already filled; Sep 9 open.
        assert all(a["date"] != date(2026, 9, 8) for a in result["assignments"])
        assert len(result["assignments"]) == 1
        assert result["assignments"][0]["date"] == date(2026, 9, 9)

    def test_holiday_date_uses_holiday_type_when_requested(self):
        result = cl.compute_autofill(
            date(2026, 9, 7), date(2026, 9, 7), ALL_TYPES, ["f1"],
            [], [], {date(2026, 9, 7)},
            {"weeknight": 1.0, "weekend_call": 2.0, "weekend_rounds": 1.5, "holiday": 3.0},
        )
        assert len(result["assignments"]) == 1
        assert result["assignments"][0]["shift_type_key"] == "holiday"

    def test_relaxed_reported_when_constraint_must_break(self):
        # One fellow, two consecutive weekdays: the second must relax back_to_back.
        result = cl.compute_autofill(
            date(2026, 9, 8), date(2026, 9, 9), [WEEK_NIGHT], ["f1"],
            [], [], set(), {"weeknight": 1.0},
        )
        assert len(result["assignments"]) == 2
        assert len(result["relaxed"]) == 1
        assert result["relaxed"][0]["constraint"] == "back_to_back"

    def test_unmet_when_no_candidates(self):
        result = cl.compute_autofill(
            date(2026, 9, 8), date(2026, 9, 8), [WEEK_NIGHT], [],
            [], [], set(), {"weeknight": 1.0},
        )
        assert result["assignments"] == []
        assert len(result["unmet"]) == 1

    def test_deterministic(self):
        kwargs = dict(
            start=date(2026, 7, 1), end=date(2026, 7, 31), types=ALL_TYPES,
            candidates=["f1", "f2", "f3"], baseline=[], existing=[],
            holidays={date(2026, 7, 3)}, weights={t["key"]: t["weight"] for t in ALL_TYPES},
        )
        first = cl.compute_autofill(**kwargs)
        second = cl.compute_autofill(**kwargs)
        assert first == second

    def test_three_month_spread_at_most_one_weekend_call_weight(self):
        """6 fellows, all types, Jul 1..Sep 30: weighted-point spread <= 2.0."""
        start, end = date(2026, 7, 1), date(2026, 9, 30)
        holidays = {d for d, _ in cl.us_federal_holidays(2026) if start <= d <= end}
        result = cl.compute_autofill(start, end, ALL_TYPES, SIX, [], [],
                                     holidays, WEIGHTS)
        assert result["unmet"] == []
        rows = cl.compute_tally(SIX, {}, triples(result), WEIGHTS, holidays)
        # 92 days = 64 weekday nights + 26 weekend days x 2 types + 2 holidays,
        # worth 64 x 1 + 26 x 3.5 + 2 x 3 = 161 points.
        assert sum(r["weighted_points"] for r in rows) == 161.0
        assert spread(rows, "weighted_points") <= 2.0

    def test_full_year_autofill_is_fast(self):
        import time

        start, end = date(2026, 1, 1), date(2026, 12, 31)
        holidays = {d for d, _ in cl.us_federal_holidays(2026)}
        candidates = [f"f{i}" for i in range(1, 7)]
        weights = {t["key"]: t["weight"] for t in ALL_TYPES}
        began = time.monotonic()
        result = cl.compute_autofill(start, end, ALL_TYPES, candidates, [], [],
                                     holidays, weights)
        elapsed = time.monotonic() - began
        assert elapsed < 5.0
        assert result["unmet"] == []

    @pytest.mark.parametrize("block", [False, True])
    @pytest.mark.parametrize("off", [set(), days_off("f1", date(2026, 8, 3), 14)],
                             ids=["nobody-off", "f1-off-2-weeks"])
    @pytest.mark.parametrize("end", [date(2026, 9, 30), date(2027, 6, 30)],
                             ids=["quarter", "year"])
    def test_points_weekends_and_holidays_all_come_out_even(self, end, off, block):
        result = cl.compute_autofill(date(2026, 7, 1), end, ALL_TYPES, SIX, [], [],
                                     HOLIDAYS, WEIGHTS, unavailable=off,
                                     weekend_as_block=block)
        assert result["unmet"] == []
        booked = triples(result)
        assert not any((fid, d) in off for d, _, fid in booked)
        rows = cl.compute_tally(SIX, {}, booked, WEIGHTS, HOLIDAYS)
        assert spread(rows, "weighted_points") <= 2.0
        assert spread(rows, "weekends_worked") <= 2
        assert spread(rows, "holiday_shifts") <= 1
        if block:
            assert result["relaxed"] == []
            holder = {(d, key): fid for d, key, fid in booked}
            for (d, key), fid in holder.items():
                if d.weekday() == 5 and (d + timedelta(days=1), key) in holder:
                    assert holder[d + timedelta(days=1), key] == fid

    def test_three_fellows_share_the_weekends(self):
        """Two people alternating weekends breaks no rule but is not fair."""
        result = cl.compute_autofill(date(2026, 7, 1), date(2027, 6, 30), ALL_TYPES,
                                     SIX[:3], [], [], HOLIDAYS, WEIGHTS,
                                     weekend_as_block=True)
        rows = cl.compute_tally(SIX[:3], {}, triples(result), WEIGHTS, HOLIDAYS)
        assert spread(rows, "weekends_worked") <= 3
        assert spread(rows, "weighted_points") <= 2.0

    def test_late_joiner_catches_up_gradually(self):
        """f6 starts in January; the other five carry a half-year of call."""
        history = [(date(2026, 7, 1) + timedelta(days=i), "weeknight", SIX[i % 5])
                   for i in range(180)]  # 36 points each
        result = cl.compute_autofill(date(2027, 1, 1), date(2027, 3, 31), ALL_TYPES, SIX,
                                     history, [], HOLIDAYS, WEIGHTS)
        rows = cl.compute_tally(SIX, {}, triples(result), WEIGHTS, HOLIDAYS)
        points = [r["weighted_points"] for r in rows]
        even_share = sum(points) / 6
        assert points[5] == pytest.approx(1.5 * even_share, abs=2.0)
        assert max(points[:5]) - min(points[:5]) <= 2.0
        balance = result["balance"][5]
        assert balance["history_points"] == 0.0
        assert balance["range_points"] == balance["total_points"] == points[5]

    def test_block_completes_a_half_booked_weekend(self):
        """Sat already held by f3: Sunday goes to f3, unless f3 is off."""
        args = (date(2026, 9, 5), date(2026, 9, 6), [WEEKEND_CALL], SIX, [],
                [(date(2026, 9, 5), "weekend_call", "f3")], set(), WEIGHTS)
        result = cl.compute_autofill(*args, weekend_as_block=True)
        assert triples(result) == [(date(2026, 9, 6), "weekend_call", "f3")]
        assert result["relaxed"] == []
        result = cl.compute_autofill(*args, weekend_as_block=True,
                                     unavailable={("f3", date(2026, 9, 6))})
        assert result["assignments"][0]["fellow_id"] != "f3"
        assert [r["constraint"] for r in result["relaxed"]] == ["weekend_as_block"]

    def test_block_splits_when_nobody_is_free_both_days(self):
        off = {("f1", date(2026, 9, 5)), ("f2", date(2026, 9, 6))}
        result = cl.compute_autofill(date(2026, 9, 5), date(2026, 9, 6), [WEEKEND_CALL],
                                     ["f1", "f2"], [], [], set(), WEIGHTS,
                                     unavailable=off, weekend_as_block=True)
        assert triples(result) == [(date(2026, 9, 5), "weekend_call", "f2"),
                                   (date(2026, 9, 6), "weekend_call", "f1")]
        assert [r["constraint"] for r in result["relaxed"]] == ["weekend_as_block"]

    def test_shifts_just_before_the_range_count_for_spacing_not_points(self):
        # Jun 30 belongs to the previous academic year.
        result = cl.compute_autofill(
            date(2026, 7, 1), date(2026, 7, 1), [WEEK_NIGHT], ["f1", "f2"], [], [],
            set(), WEIGHTS, nearby=[(date(2026, 6, 30), "weeknight", "f1")])
        assert triples(result) == [(date(2026, 7, 1), "weeknight", "f2")]
        assert result["balance"][0]["history_points"] == 0.0

    def test_input_order_does_not_change_the_proposal(self):
        history = [(date(2026, 7, 1) + timedelta(days=i), "odd", SIX[i % 4]) for i in range(40)]
        existing = [(date(2026, 9, 5), "weekend_call", "f1"), (date(2026, 9, 9), "weeknight", "f2")]
        weights = {**WEIGHTS, "odd": 0.1}

        def run(past, now):
            return cl.compute_autofill(date(2026, 9, 1), date(2026, 10, 31), ALL_TYPES, SIX,
                                       past, now, HOLIDAYS, weights)

        assert run(history, existing) == run(history[::-1], existing[::-1])

    @pytest.mark.parametrize("seed", range(12))
    def test_random_schedules_hold_every_guarantee(self, seed):
        """Recount the proposal from scratch, sharing no code with the module."""
        rng = random.Random(seed)
        fellows = SIX[:rng.randint(2, 6)]
        start = date(2026, 7, 1) + timedelta(days=rng.randrange(330))
        end = start + timedelta(days=rng.randrange(1, 100))
        block = rng.random() < 0.5
        off = set().union(*(days_off(f, start + timedelta(days=rng.randrange(60)),
                                     rng.randrange(25)) for f in fellows))
        existing = []
        for i in range((end - start).days + 1):
            d = start + timedelta(days=i)
            if d not in HOLIDAYS and rng.random() < 0.1:
                key = "weeknight" if d.weekday() < 5 else "weekend_call"
                existing.append((d, key, rng.choice(fellows)))
        result = cl.compute_autofill(start, end, ALL_TYPES, fellows, [], existing, HOLIDAYS,
                                     WEIGHTS, unavailable=off, weekend_as_block=block)
        booked = triples(result)

        # Every open shift is either booked once or reported unmet, and unmet
        # only when all are off; time off is never booked.
        expected = Counter()
        for i in range((end - start).days + 1):
            d = start + timedelta(days=i)
            keys = (["holiday"] if d in HOLIDAYS else
                    ["weekend_call", "weekend_rounds"] if d.weekday() > 4 else ["weeknight"])
            expected.update((d, k) for k in keys)
        expected -= Counter((d, k) for d, k, _ in existing)
        unmet = [(u["date"], u["shift_type_key"]) for u in result["unmet"]]
        assert Counter([(d, k) for d, k, _ in booked] + unmet) == expected
        assert not any((f, d) in off for d, _, f in booked)
        assert all(all((f, d) in off for f in fellows) for d, _ in unmet)

        # The balance report agrees with a plain recount.
        for row in result["balance"]:
            mine = [WEIGHTS[k] for _, k, f in booked + existing if f == row["fellow_id"]]
            assert row["range_points"] == pytest.approx(sum(mine))

        # Whoever breaks a spacing rule on a proposed shift is reported.
        worked = {f: {d for d, _, g in booked + existing if g == f} for f in fellows}
        breakers = set()
        for d, _, f in booked:
            if any(d + timedelta(days=s) in worked[f]
                   and not (block and {d.weekday(), (d + timedelta(days=s)).weekday()} == {5, 6})
                   for s in (-1, 1)):
                breakers.add((f, "back_to_back"))
            if d.weekday() > 4:
                sat = d - timedelta(days=d.weekday() - 5)
                if any(sat + timedelta(days=s) in worked[f] for s in (-7, -6, 7, 8)):
                    breakers.add((f, "consecutive_weekend"))
        reported = {(r["fellow_id"], r["constraint"]) for r in result["relaxed"]
                    if r["constraint"] in ("back_to_back", "consecutive_weekend")}
        assert reported == breakers


# ── US federal holidays ───────────────────────────────
class TestUsHolidays:
    def test_2026_has_eleven_and_observes_july_fourth(self):
        holidays = cl.us_federal_holidays(2026)
        assert len(holidays) == 11
        by_date = dict(holidays)
        # July 4 2026 is a Saturday -> observed Friday July 3.
        assert date(2026, 7, 3) in by_date
        assert date(2026, 7, 4) not in by_date
        assert by_date[date(2026, 9, 7)] == "Labor Day"  # first Monday of September
        assert by_date[date(2026, 11, 26)] == "Thanksgiving Day"  # 4th Thursday


# ── CSV import / export ───────────────────────────────
class TestCsv:
    def test_parse_valid(self):
        text = "date,shift_type,fellow\n2026-09-08,weeknight,A\n\n2026-09-09,weeknight,B\n"
        rows, errors = cl.parse_call_csv(text)
        assert errors == []
        assert rows == [
            (2, date(2026, 9, 8), "weeknight", "A"),
            (4, date(2026, 9, 9), "weeknight", "B"),
        ]

    def test_parse_rejects_bad_header_and_empty(self):
        assert cl.parse_call_csv("")[1] == [(0, "file is empty")]
        assert cl.parse_call_csv("a,b,c\n")[1] == [(1, "header must be date,shift_type,fellow")]

    def test_parse_row_errors_do_not_echo_cells(self):
        _, errors = cl.parse_call_csv("date,shift_type,fellow\nnot-a-date,weeknight,A\n")
        assert errors and "not-a-date" not in errors[0][1]

    def test_neutralize_formula_prefixes(self):
        assert cl.neutralize_cell("=cmd") == "'=cmd"
        assert cl.neutralize_cell("+1") == "'+1"
        assert cl.neutralize_cell("-2") == "'-2"
        assert cl.neutralize_cell("@x") == "'@x"
        assert cl.neutralize_cell("2026-09-08") == "2026-09-08"
        assert cl.neutralize_cell("Weeknight") == "Weeknight"