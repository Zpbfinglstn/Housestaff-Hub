"""Unit tests for the rotation schedule CSV parser.

Year inference follows the weekday rule: each header label carries the weekday
it falls on ("Mon Aug 31"), and the year is the one in {today-1, today, today+1}
where that weekday matches, nearest to today. NOTE: 2025-08-31 is a SUNDAY —
"Mon Aug 31" with today = 2026-09-07 resolves to 2026-08-31 (a Monday).
All tests pass a fixed ``today`` so they hold on any real date.
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import date, timedelta

import pytest

from services.rotation_parser import parse_rotation_csv, sample_csv, _resolve_years

TODAY = date(2026, 9, 7)  # a Monday

# Two weekly blocks mirroring the real format: mixed AM/PM splits, all-day
# assignments, `+` additions, `(EAST)` suffixes, and trailing placeholder rows.
# Weekday labels are internally consistent with 2026 (Aug 31 2026 = Monday).
FIXTURE = """Ā,Mon Aug 31,Tues Sept 1,Wed Sept 2,Thurs Sept 3,Fri Sept 4,
Jordan (PTO),PTO,PTO,PTO,PTO,PTO,
Riley (GEN IBD),Rivera Scope AM / Fellow Clinic PM,Colorectal Clinic / Rivera Clinic,Rivera Clinic,Rivera Scope / Rivera Clinic,Rivera Clinic,
Morgan (GEN Motility),Scope Tait Rockaway AM/Read HRM+VCE ,Read VCE / Self Study Powerpoint,111 Eso HRM 6:00 AM (Grossman Case),Weiss Scopes AM / Read VCE PM,Read VCE / Self Study Powerpoint,
,,,,,,
Ā,Mon Sept 7,Tues Sept 8,Wed Sept 9,Thurs Sept 10,Fri Sept 11,
Jordan (PTO),PTO,PTO,PTO,PTO,PTO,
Riley (GEN IBD),Labor Day,Colorectal Clinic / Rivera Scope,Rivera Clinic / Fellows Clinic PM,Rivera Scope / Rivera Clinic,Rivera Clinic AM,
Casey (EAST IBD/Motility),Okafor Clinic / Okafor Scope,Lindgren Clinic,Research / Self Study,Research Self Study / Fellow Clinic PM,Research / Fellow Scopes EAST ,
,,,,,,
,,,,,,
"""


def _entry(result, fellow, day):
    matches = [e for e in result["entries"] if e["fellow_name"] == fellow and e["date"] == day]
    assert len(matches) == 1, f"expected exactly one entry for {fellow} on {day}, got {matches}"
    return matches[0]


class TestParseRotationCsv:
    def test_dates_and_range(self):
        result = parse_rotation_csv(FIXTURE, today=TODAY)
        # "Mon Aug 31": 2025-08-31 is a Sunday, 2026-08-31 a Monday → 2026.
        # The whole fixture resolves inside 2026.
        assert result["start_date"] == "2026-08-31"
        assert result["end_date"] == "2026-09-11"
        assert result["years"] == [2026]

    def test_month_label(self):
        result = parse_rotation_csv(FIXTURE, today=TODAY)
        assert result["month_label"] == "August–September 2026"

    def test_am_pm_split_on_first_slash(self):
        result = parse_rotation_csv(FIXTURE, today=TODAY)
        entry = _entry(result, "Riley", "2026-08-31")
        assert entry["am"] == "Rivera Scope AM"
        assert entry["pm"] == "Fellow Clinic PM"
        assert entry["rotation"] == "GEN IBD"

    def test_all_day_assignment(self):
        result = parse_rotation_csv(FIXTURE, today=TODAY)
        entry = _entry(result, "Jordan", "2026-08-31")
        assert entry["am"] == "PTO"
        assert entry["pm"] is None
        assert entry["rotation"] == "PTO"

    def test_free_form_detail_kept_verbatim(self):
        result = parse_rotation_csv(FIXTURE, today=TODAY)
        entry = _entry(result, "Morgan", "2026-08-31")
        assert entry["am"] == "Scope Tait Rockaway AM"
        assert entry["pm"] == "Read HRM+VCE"
        entry = _entry(result, "Morgan", "2026-09-02")
        # No slash → all-day text including time + case suffix kept verbatim.
        assert entry["am"] == "111 Eso HRM 6:00 AM (Grossman Case)"
        assert entry["pm"] is None

    def test_multiple_slashes_split_only_on_first(self):
        # "EAST IBD/Motility" appears only in the name cell; a cell with several
        # slashes must split once.
        fixture = """Ā,Mon Sept 1,
Bob (X),A / B / C,
"""
        result = parse_rotation_csv(fixture, today=TODAY)
        entry = result["entries"][0]
        assert entry["am"] == "A"
        assert entry["pm"] == "B / C"

    def test_fellows_distinct_order_of_first_appearance(self):
        result = parse_rotation_csv(FIXTURE, today=TODAY)
        assert result["fellows"] == ["Jordan", "Riley", "Morgan", "Casey"]

    def test_trailing_placeholder_rows_ignored(self):
        result = parse_rotation_csv(FIXTURE, today=TODAY)
        dates = {e["date"] for e in result["entries"]}
        # Only the two weeks' weekdays exist — no phantom entries from the
        # trailing all-empty rows.
        assert dates == {
            "2026-08-31", "2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04",
            "2026-09-07", "2026-09-08", "2026-09-09", "2026-09-10", "2026-09-11",
        }

    def test_no_recognizable_header_raises(self):
        try:
            parse_rotation_csv("hello,world\nfoo,bar\n", today=TODAY)
            raise AssertionError("expected ValueError")
        except ValueError as e:
            assert "No rotation schedule found" in str(e)

    def test_empty_content_raises(self):
        try:
            parse_rotation_csv("", today=TODAY)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass


def _said(text):
    return [(e["date"], e["fellow_name"], e["am"])
            for e in parse_rotation_csv(text, today=TODAY)["entries"]]


class TestNobodyIsLostOrMisplaced:
    def test_a_name_may_begin_with_the_placeholder_letter(self):
        text = "Ā,Mon Sept 7\nAda (GI),Clinic\nĀris (GI),Clinic\nBo (GI),Clinic\n"
        assert [name for _, name, _ in _said(text)] == ["Ada", "Āris", "Bo"]

    @pytest.mark.parametrize("corner", ["", "Name", "Ā", "Week 2"])
    def test_weeks_need_no_blank_row_between_them(self, corner):
        text = f"Name,Mon Sept 7\nAda (GI),Clinic\n{corner},Mon Sept 14\nAda (GI),Scope\n"
        assert _said(text) == [("2026-09-07", "Ada", "Clinic"), ("2026-09-14", "Ada", "Scope")]

    def test_the_same_weeks_again_for_another_team(self):
        """They once landed a year later, because dates never went back."""
        weeks = [date(2026, 7, 6) + timedelta(days=7 * n) for n in range(51)]  # a whole year
        def team(name):
            return "".join(f"Name,{day:%a %b} {day.day}\n{name} (GI),Clinic\n\n" for day in weeks)
        said = _said(team("Ada") + team("Bo"))
        for name in ("Ada", "Bo"):
            assert [day for day, who, _ in said if who == name] == [day.isoformat() for day in weeks]

    def test_a_mistyped_weekday_stays_in_its_week(self):
        # Sept 8 is a Tuesday in 2026; it was a Monday in 2025.
        text = "Name,Mon Sept 7,Mon Sept 8,Wed Sept 9\nAda (GI),A,B,C\n"
        assert [day for day, _, _ in _said(text)] == ["2026-09-07", "2026-09-08", "2026-09-09"]

    def test_an_empty_column_does_not_shift_the_days(self):
        text = "Name,Mon Sept 7,,Wed Sept 9\nAda (GI),Clinic,,Scope\n"
        assert _said(text) == [("2026-09-07", "Ada", "Clinic"), ("2026-09-09", "Ada", "Scope")]


class TestSample:
    def test_it_parses_on_every_day_of_many_years(self):
        """Its dates have no year, so each has to come back as the one it was made for."""
        for offset in range(0, 366 * 6):
            today = date(2026, 1, 1) + timedelta(days=offset)
            result = parse_rotation_csv(sample_csv(today), today=today)
            monday = today - timedelta(days=today.weekday())
            assert result["start_date"] == monday.isoformat(), today
            assert result["end_date"] == (monday + timedelta(days=11)).isoformat(), today
            assert result["repeated_rows"] == 0
            assert len(result["entries"]) == 29


class TestYearInference:
    def test_weekday_selects_the_year(self):
        # "Sun Aug 31" → 2025-08-31 is the only Sunday in the window.
        assert _resolve_years([(6, 8, 31)], TODAY)[0] == date(2025, 8, 31)
        # "Mon Aug 31" → 2026-08-31 is the only Monday (2025 is a Sunday).
        assert _resolve_years([(0, 8, 31)], TODAY)[0] == date(2026, 8, 31)

    def test_current_year_when_date_at_or_after_today(self):
        # "Mon Sept 7" is exactly "now" (a Monday) → current year.
        assert _resolve_years([(0, 9, 7)], TODAY)[0] == date(2026, 9, 7)
        # "Tues Sept 8" is after now → current year.
        assert _resolve_years([(1, 9, 8)], TODAY)[0] == date(2026, 9, 8)

    def test_weekday_rule_can_straddle_two_years(self):
        # Sun Aug 31 → 2025 (Sunday); Fri Sept 4 → 2026 (Friday; 2025-09-04
        # is a Thursday). The weekday rule, not the calendar position, decides.
        dates = _resolve_years([(6, 8, 31), (4, 9, 4)], TODAY)
        assert [d.isoformat() for d in dates] == ["2025-08-31", "2026-09-04"]

    def test_dec_to_jan_roll(self):
        # Mon Dec 29 → 2025-12-29 (the only Monday in the window); Thurs Jan 1
        # → 2026-01-01 (the only Thursday). Monotonic across the wrap.
        labels = [(0, 12, 29), (1, 12, 30), (2, 12, 31), (3, 1, 1), (4, 1, 2)]
        dates = _resolve_years(labels, TODAY)
        assert [d.isoformat() for d in dates] == [
            "2025-12-29", "2025-12-30", "2025-12-31", "2026-01-01", "2026-01-02",
        ]

    def test_full_dec_jan_block(self):
        fixture = """Ā,Mon Dec 29,Tues Dec 30,Wed Dec 31,Thurs Jan 1,Fri Jan 2,
Bob (PTO),PTO,PTO,PTO,PTO,PTO,
"""
        result = parse_rotation_csv(fixture, today=TODAY)
        assert result["start_date"] == "2025-12-29"
        assert result["end_date"] == "2026-01-02"
        assert result["years"] == [2025, 2026]
        assert result["month_label"] == "December 2025–January 2026"

    def test_single_month_label(self):
        fixture = """Ā,Mon Sept 1,Tues Sept 2,
Bob (PTO),PTO,PTO,
"""
        # Mon Sept 1 → 2025-09-01 (Monday); 2026-09-01 is a Tuesday.
        result = parse_rotation_csv(fixture, today=TODAY)
        assert result["month_label"] == "September 2025"