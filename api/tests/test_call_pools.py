"""Who may take what, several people a day, and fairness between pools (pure).

September 2026: the 14th and 21st are Mondays, the 19th a Saturday; there is no
holiday between Sep 8 and Oct 11. Sep 14-25 has ten weekdays.
"""

import random
from collections import Counter
from datetime import date, timedelta

import pytest

from services import call_logic as cl
from services.call_pools import Group, Pools, Rule, rule_on

F = frozenset
HOLIDAYS = {d for year in (2026, 2027) for d, _ in cl.us_federal_holidays(year)}
FIRST, LAST = date(2026, 9, 14), date(2026, 9, 25)


def day(month, number, year=2026):
    return date(year, month, number)


def pools_of(people, rules, groups=None, levels=None, level_on=None):
    """Pools for people whose level stays, unless ``level_on`` says otherwise."""
    return Pools({key: found if isinstance(found, list) else [found]
                  for key, found in rules.items()},
                 groups or {}, people, level_on or (lambda fid, _: (levels or {}).get(fid)),
                 lambda d: d.year if d.month >= 7 else d.year - 1)


def named(**members):
    """Groups with fixed members, and one rule for the shift type of the same name."""
    groups = {name: Group(members=tuple((fid, None, None) for fid in who))
              for name, who in members.items()}
    return {name: Rule(groups=F({name})) for name in members}, groups


def night(key, needed=1, weight=1.0, days="weekday"):
    return {"key": key, "weight": weight, "days": days, "needed": needed}


def fill(first, last, types, people, pools, **more):
    weights = {t["key"]: t["weight"] for t in types}
    return cl.compute_autofill(first, last, types, list(people), more.pop("baseline", []),
                               more.pop("existing", []), HOLIDAYS, weights, pools=pools, **more)


def triples(result):
    return [(a["date"], a["shift_type_key"], a["fellow_id"]) for a in result["assignments"]]


def tally(people, shifts, weights, pools, **more):
    return {row["fellow_id"]: row for row in cl.compute_tally(
        list(people), {}, shifts, weights, HOLIDAYS, pools=pools, **more)}


# ── Who may take what ─────────────────────────────────
class TestPools:
    PEOPLE = ["a", "b", "c", "d"]
    LEVELS = {"a": 1, "b": 2, "c": 3}  # d has none

    def eligible(self, rule, on=FIRST, groups=None):
        return pools_of(self.PEOPLE, {"x": rule}, groups, self.LEVELS).eligible("x", on)

    def test_no_rule_and_an_empty_rule_mean_everybody(self):
        assert self.eligible([]) is None and self.eligible(Rule()) is None
        assert not pools_of(self.PEOPLE, {"x": [Rule()]})
        assert pools_of(self.PEOPLE, {"x": [Rule(levels=F({1}))]})

    def test_levels_groups_and_both(self):
        team = {"team": Group(members=(("a", None, None), ("c", None, None))),
                "other": Group(members=(("d", None, None),))}
        assert self.eligible(Rule(levels=F({2, 3}))) == {"b", "c"}
        assert self.eligible(Rule(groups=F({"team", "other"})), groups=team) == {"a", "c", "d"}
        # Both: one of the levels and one of the groups.
        assert self.eligible(Rule(levels=F({2, 3}), groups=F({"team"})), groups=team) == {"c"}
        assert self.eligible(Rule(groups=F({"deleted"})), groups=team) == F()

    def test_a_membership_counts_between_its_dates(self):
        team = {"team": Group(members=(("a", day(9, 14), day(9, 20)), ("b", day(9, 21), None),
                                       ("a", day(10, 5), None)))}
        def members(on):
            return self.eligible(Rule(groups=F({"team"})), on, team)
        assert members(day(9, 13)) == F() and members(day(9, 14)) == {"a"}
        assert members(day(9, 20)) == {"a"} and members(day(9, 21)) == {"b"}
        assert members(day(10, 4)) == {"b"} and members(day(10, 5)) == {"a", "b"}

    def test_a_group_can_follow_levels(self):
        interns = {"interns": Group(levels=F({1}), members=(("d", None, None),))}
        pools = pools_of(self.PEOPLE, {}, interns, self.LEVELS)
        assert pools.members("interns", FIRST) == {"a", "d"}
        assert pools.groups_of("a", FIRST) == ["interns"] and pools.groups_of("b", FIRST) == []

    def test_the_rule_of_the_day_counts(self):
        rules = [Rule(day(1, 1, 2027), levels=F({1})), Rule(None), Rule(day(3, 1, 2027))]
        assert rule_on(rules, day(12, 31)).open
        assert rule_on(rules, day(1, 1, 2027)).levels == {1}
        assert rule_on(rules, day(3, 1, 2027)).open
        assert rule_on([Rule(day(1, 1, 2027), levels=F({1}))], day(12, 31)).open

    def test_levels_are_judged_on_the_date_of_the_shift(self):
        """Ada is an intern until June 30; Bo starts as one on July 1."""
        def level_on(fid, d):
            year = 2027 if d >= day(7, 1, 2027) else 2026
            return {("a", 2026): 1, ("a", 2027): 2, ("b", 2027): 1}.get((fid, year))
        pools = pools_of(["a", "b"], {"ward": Rule(levels=F({1}))}, level_on=level_on)
        result = fill(day(6, 28, 2027), day(7, 6, 2027), [night("ward", days="any")], "ab", pools)
        assert {(d < day(7, 1, 2027), fid) for d, _, fid in triples(result)} == {
            (True, "a"), (False, "b")}
        assert len(result["assignments"]) == 9 and result["unmet"] == []


# ── What is fair ──────────────────────────────────────
class TestLevelOut:
    def totals(self, loads):
        plan, found = cl.level_out({F(people): amount for people, amount in loads.items()}), Counter()
        for people, parts in plan.items():
            assert set(parts) == set(people)
            assert sum(parts.values()) == pytest.approx(loads["".join(sorted(people))])
            found.update(parts)
        return {fid: round(total, 3) for fid, total in sorted(found.items())}

    def test_the_shared_pool_evens_out_the_closed_one(self):
        """20 points for four people: 5 each. a and b do the closed 10."""
        assert self.totals({"ab": 10, "abcd": 10}) == dict.fromkeys("abcd", 5)

    def test_who_carries_more_already_gets_nothing_on_top(self):
        """a and b have 10 each whatever happens; the open 10 are for c and d."""
        assert self.totals({"ab": 20, "abcd": 10}) == {"a": 10, "b": 10, "c": 5, "d": 5}

    def test_through_a_chain_of_pools(self):
        """18 points for three: a does its own 6, b all of ab's, c all of bc's."""
        assert self.totals({"a": 6, "ab": 6, "bc": 6}) == dict.fromkeys("abc", 6)

    def test_pools_with_nobody_in_common_stay_apart(self):
        assert self.totals({"ab": 10, "cd": 30}) == {"a": 5, "b": 5, "c": 15, "d": 15}

    @pytest.mark.parametrize("seed", range(30))
    def test_nobody_could_take_something_off_a_busier_person(self, seed):
        """Then, and only then, the totals are as even as they can be."""
        rng = random.Random(seed)
        people = [f"p{i:02d}" for i in range(rng.randint(2, 30))]
        loads = {F(rng.sample(people, rng.randint(1, len(people)))): rng.uniform(1, 90)
                 for _ in range(rng.randint(1, 12))}
        plan, total = cl.level_out(loads), Counter()
        for parts in plan.values():
            total.update(parts)
        for who, parts in plan.items():
            assert min(parts.values()) >= 0
            assert sum(parts.values()) == pytest.approx(loads[who])
            busiest = max(total[fid] for fid, part in parts.items() if part > 1e-6)
            assert busiest <= min(total[fid] for fid in who) + 0.01


class TestFairShareInTheTally:
    WEIGHTS = {"team": 1.0, "open": 1.0}

    def shifts(self, key, count, who):
        return [(FIRST + timedelta(days=k), key, who[k % len(who)]) for k in range(count)]

    def test_overlapping_pools_by_hand(self):
        """Ten team nights by a and b, five open ones by a and five by c.

        20 points for four people, so 5 each is possible and fair. a has 10,
        b and c 5, d none. The mean is also 5 here.
        """
        rules, groups = named(team="ab")
        pools = pools_of("abcd", rules, groups)
        rows = tally("abcd", self.shifts("team", 10, "ab") + self.shifts("open", 10, "ac"),
                     self.WEIGHTS, pools)
        assert {f: r["expected_points"] for f, r in rows.items()} == dict.fromkeys("abcd", 5)
        assert [rows[f]["delta_from_expected"] for f in "abcd"] == [5, 0, 0, -5]

    def test_a_fair_share_above_the_mean(self):
        """20 team nights and 4 open ones: a and b owe 10, c and d 2; mean 6."""
        rules, groups = named(team="ab")
        rows = tally("abcd", self.shifts("team", 20, "ab") + self.shifts("open", 4, "cd"),
                     self.WEIGHTS, pools_of("abcd", rules, groups))
        assert [rows[f]["expected_points"] for f in "abcd"] == [10, 10, 2, 2]
        assert [rows[f]["delta_from_mean"] for f in "abcd"] == [4, 4, -4, -4]
        assert {r["delta_from_expected"] for r in rows.values()} == {0}

    def test_weekend_days_and_holidays_have_their_own_share(self):
        """Two team weekend days for a and b, one open holiday for a, b and c."""
        rules, groups = named(team="ab")
        shifts = [(day(9, 19), "team", "a"), (day(9, 20), "team", "a"), (day(9, 7), "open", "a")]
        rows = tally("abc", shifts, self.WEIGHTS, pools_of("abc", rules, groups))
        assert [rows[f]["expected_weekend_shifts"] for f in "abc"] == [1, 1, 0]
        assert [rows[f]["expected_holiday_shifts"] for f in "abc"] == [0.33] * 3

    def test_exempt_days_are_not_made_up_inside_a_pool(self):
        """a, b, c do ten team nights, d and e ten of their own. a is exempt for
        the first five: 5/3 for a, 5/2 + 5/3 for b and c, 5 for d and e."""
        rules, groups = named(team="abc", other="de")
        shifts = [(d, key, who) for k, d in enumerate(
            d for d in (FIRST + timedelta(days=n) for n in range(12)) if d.weekday() < 5)
            for key, who in (("team", "bc"[k % 2]), ("other", "de"[k % 2]))]
        away = F(("a", FIRST + timedelta(days=k)) for k in range(5))
        rows = tally("abcde", shifts, {"team": 1.0, "other": 1.0}, pools_of("abcde", rules, groups),
                     exempt=away, make_up_exempt=False)
        assert [rows[f]["expected_points"] for f in "abcde"] == [1.67, 4.17, 4.17, 5, 5]

    def test_a_shift_outside_the_pool_is_marked_and_shared_by_the_pool(self):
        """d stood in for the team once: d is a point ahead, a and b half a point behind."""
        rules, groups = named(team="ab")
        rows = tally("abcd", [(FIRST, "team", "d")], self.WEIGHTS, pools_of("abcd", rules, groups))
        assert rows["d"]["warnings"] == [
            {"code": "not_eligible", "message": "Shift outside this person's level or group",
             "dates": ["2026-09-14"]}]
        assert [rows[f]["delta_from_expected"] for f in "abcd"] == [-0.5, -0.5, 0, 1]

    def test_what_was_open_before_a_rule_stays_shared_by_everybody(self):
        """The nights belong to a and b from Sep 21. The ten of Sep 14-23 are
        seven open ones and three for the team: still 2.5 each."""
        rules = {"team": [Rule(None), Rule(day(9, 21), groups=F({"g"}))]}
        groups = {"g": Group(members=(("a", None, None), ("b", None, None)))}
        rows = tally("abcd", self.shifts("team", 10, "abcd"), self.WEIGHTS,
                     pools_of("abcd", rules, groups))
        assert {r["expected_points"] for r in rows.values()} == {2.5}
        # c worked on Sep 16 and 20, d on Sep 17 and 21: only the last is outside.
        assert [bool(rows[f]["warnings"] and rows[f]["warnings"][-1]["code"] == "not_eligible")
                for f in "abcd"] == [False, False, False, True]


# ── Auto-fill ─────────────────────────────────────────
class TestFill:
    def test_overlapping_pools_come_out_level(self):
        """Ten team nights (a, b) and ten open ones (all): 5 each, and that is
        only possible when a and b do the team's and c and d the open ones."""
        rules, groups = named(team="ab")
        pools = pools_of("abcd", rules, groups)
        result = fill(FIRST, LAST, [night("team"), night("open")], "abcd", pools)
        assert result["unmet"] == []
        assert [b["target_points"] for b in result["balance"]] == [5.0] * 4
        assert [b["range_points"] for b in result["balance"]] == [5.0] * 4
        by = Counter((key, fid) for _, key, fid in triples(result))
        assert by == {("team", "a"): 5, ("team", "b"): 5, ("open", "c"): 5, ("open", "d"): 5}

    def test_a_heavy_pool_keeps_its_own_level(self):
        """Two team nights a day for a, b, c (20 / 3 = 6.67) and one open night
        for all six: d, e and f share those ten (3.33)."""
        rules, groups = named(team="abc")
        result = fill(FIRST, LAST, [night("team", needed=2), night("open")], "abcdef",
                      pools_of("abcdef", rules, groups))
        assert [b["target_points"] for b in result["balance"]] == [6.67] * 3 + [3.33] * 3
        got = [b["range_points"] for b in result["balance"]]
        assert sorted(got[:3]) == [6, 7, 7] and sorted(got[3:]) == [3, 3, 4]

    def test_history_counts_inside_overlapping_pools(self):
        """c has five open nights from August. Of the ten new open ones and the
        ten for the team, 25 in all, everybody ends at 6.25."""
        rules, groups = named(team="ab")
        before = [(day(8, 3) + timedelta(days=2 * k), "open", "c") for k in range(5)]
        result = fill(FIRST, LAST, [night("team"), night("open")], "abcd",
                      pools_of("abcd", rules, groups), baseline=before)
        assert [b["target_points"] for b in result["balance"]] == [6.25] * 4
        assert [b["total_points"] for b in result["balance"]] in (
            [6, 6, 6, 7], [6, 6, 7, 6], [6, 7, 6, 6], [7, 6, 6, 6])

    def test_time_off_is_still_made_up_inside_a_pool(self):
        """a is off for the first four of ten team nights and catches up."""
        rules, groups = named(team="abc", other="de")
        off = F(("a", FIRST + timedelta(days=k)) for k in range(4))
        result = fill(FIRST, LAST, [night("team"), night("other")], "abcde",
                      pools_of("abcde", rules, groups), unavailable=off)
        got = [b["range_points"] for b in result["balance"]]
        assert sorted(got[:3]) == [3, 3, 4] and got[3:] == [5, 5]

    def test_somebody_away_for_most_of_it_catches_up_less(self):
        """20 weekdays: 40 team nights for a, b, c (13.33 each) and 20 others,
        which go to d and e (10 each) because c has more already.

        a is there for a quarter of it, 3.33. That may be stretched 1.5 times
        over what everybody is there for (3.33 + 2 x 13.33 + 2 x 10 = 50):
        1.5 x 60 x 3.33 / 50 = 6. The other four add (60 - 6 - 46.67) / 4 = 1.83.
        """
        rules, groups = named(team="abc", other="cde")
        last = FIRST + timedelta(days=25)
        off = F(("a", FIRST + timedelta(days=k)) for k in range(7, 26))
        pools = pools_of("abcde", rules, groups)
        types = [night("team", needed=2), night("other")]
        aims = [b["target_points"] for b in
                fill(FIRST, last, types, "abcde", pools, unavailable=off)["balance"]]
        there = [b["target_points"] for b in fill(FIRST, last, types, "abcde", pools)["balance"]]
        assert there == [13.33, 13.33, 13.33, 10, 10]
        assert aims == [6, 15.17, 15.17, 11.83, 11.83]

    def test_a_late_joiner_of_a_pool_is_not_buried(self):
        """d joins the team when a, b and c have 40 nights each. An even share
        of the 20 new ones is 5, so d aims at 7.5 at most (and gets a bit less,
        because that would be too many nights in a row)."""
        groups = {"team": Group(members=(("a", None, None), ("b", None, None), ("c", None, None),
                                         ("d", FIRST, None)))}
        pools = pools_of("abcdef", {"team": Rule(groups=F({"team"})),
                                    "other": Rule(levels=F({9}))}, groups, {"e": 9, "f": 9})
        before = [(day(7, 1) + timedelta(days=k), "team", "abc"[(k + n) % 3])
                  for k in range(60) for n in range(2)]
        result = fill(FIRST, LAST, [night("team", needed=2), night("other")], "abcdef", pools,
                      baseline=before)
        got = [b["range_points"] for b in result["balance"]]
        assert result["balance"][3]["target_points"] == 7.5
        assert max(got[:3]) < got[3] <= 7.5

    @pytest.mark.parametrize("block", [False, True])
    def test_two_services_side_by_side_are_two_programs(self, block):
        """Same shifts, person by person, as when each is filled on its own."""
        rng = random.Random(7)
        types = {"icu": [night("icu", 2), night("icu_we", 1, 2.0, "weekend")],
                 "ward": [night("ward", 1), night("ward_we", 2, 1.5, "weekend")]}
        people = {"icu": [f"i{n}" for n in range(7)], "ward": [f"w{n}" for n in range(9)]}
        groups = {name: Group(members=tuple((fid, None, None) for fid in who))
                  for name, who in people.items()}
        rules = {t["key"]: Rule(groups=F({name})) for name, own in types.items() for t in own}
        everybody = [fid for pair in zip(people["ward"], people["icu"]) for fid in pair]
        everybody += people["ward"][7:]
        off = F((fid, FIRST + timedelta(days=rng.randrange(60) + k))
                for fid in everybody for k in range(5))
        away = F((fid, FIRST + timedelta(days=rng.randrange(60) + k))
                 for fid in everybody[:4] for k in range(9))
        options = dict(unavailable=off, exempt=away, make_up_exempt=False, weekend_as_block=block)
        last = FIRST + timedelta(days=69)
        both = fill(FIRST, last, types["icu"] + types["ward"], everybody,
                    pools_of(everybody, rules, groups), **options)
        for name in types:
            alone = fill(FIRST, last, types[name], [f for f in everybody if f in people[name]],
                         None, **options)
            assert alone["assignments"] == [
                a for a in both["assignments"] if a["fellow_id"] in people[name]]
            assert alone["balance"] == [
                b for b in both["balance"] if b["fellow_id"] in people[name]]


class TestSeveralPeople:
    def test_different_people_and_the_rest_unmet(self):
        result = fill(FIRST, FIRST, [night("ward", needed=4)], "abc", None)
        assert sorted(fid for _, _, fid in triples(result)) == ["a", "b", "c"]
        assert result["unmet"] == [
            {"date": FIRST, "shift_type_key": "ward", "reason": "no available fellow"}]

    def test_nobody_eligible_says_so(self):
        pools = pools_of("ab", {"ward": Rule(levels=F({1}))}, levels={"a": 2})
        result = fill(FIRST, FIRST, [night("ward")], "ab", pools)
        assert result["assignments"] == []
        assert result["unmet"][0]["reason"] == "nobody is eligible"

    def test_who_is_there_already_is_counted_and_not_asked_twice(self):
        """b is the least busy, but b is on the shift; one place is left."""
        result = fill(FIRST, FIRST, [night("ward", needed=2)], "abc", None,
                      existing=[(FIRST, "ward", "b")], baseline=[(day(8, 3), "ward", "a")])
        assert triples(result) == [(FIRST, "ward", "c")]
        assert fill(FIRST, FIRST, [night("ward", needed=2)], "abc", None, existing=[
            (FIRST, "ward", "b"), (FIRST, "ward", "gone")])["assignments"] == []

    SAT, SUN = date(2026, 9, 19), date(2026, 9, 20)

    def weekend(self, needed, people, **more):
        result = fill(self.SAT, self.SUN, [night("we", needed, 2.0, "weekend")], people, None,
                      weekend_as_block=True, **more)
        by = {}
        for d, _, fid in triples(result):
            by.setdefault(fid, []).append(d.day)
        return by, result

    def test_a_block_is_the_same_people_on_both_days(self):
        by, result = self.weekend(2, "abc")
        assert by == {"a": [19, 20], "b": [19, 20]} and result["relaxed"] == []

    def test_a_half_booked_weekend_is_finished_by_those_who_have_the_other_half(self):
        """Two of three Saturday places are taken: c and d get Sunday as well."""
        by, result = self.weekend(3, "abcd", existing=[(self.SAT, "we", "c"), (self.SAT, "we", "d")])
        assert by == {"c": [20], "d": [20], "a": [19, 20]} and result["relaxed"] == []

    def test_a_block_is_split_when_too_few_are_free_on_both_days(self):
        """a is free on both days, b on Saturday, c on Sunday; two are needed."""
        by, result = self.weekend(2, "abc", unavailable=F({("b", self.SUN), ("c", self.SAT)}))
        assert by == {"a": [19, 20], "b": [19], "c": [20]} and result["unmet"] == []
        assert [r["constraint"] for r in result["relaxed"]] == ["weekend_as_block"]

    @pytest.mark.parametrize("people,needed,limit", [(15, 5, 1500), (20, 6, 2000), (100, 14, 5000)])
    def test_the_limit_grows_with_the_program(self, people, needed, limit):
        with pytest.raises(ValueError, match=f"auto-fill handles {limit} at a time"):
            fill(day(7, 1), day(6, 30, 2027), [night("ward", needed, days="any")],
                 [f"p{n}" for n in range(people)], None)


@pytest.mark.parametrize("seed", range(25))
def test_random_programs_hold_every_guarantee(seed):
    """Recounted without any help from the modules under test."""
    rng = random.Random(seed)
    people = [f"p{n:02d}" for n in range(rng.randint(3, 14))]
    level = {fid: rng.choice([1, 2, 3, None]) for fid in people}
    first = date(2026, 7, 1) + timedelta(days=rng.randrange(330))
    last = first + timedelta(days=rng.randrange(5, 70))
    stints = {}  # group -> [(person, first day, last day)]
    for name in ("g", "h"):
        stints[name] = [(fid, begin, begin + timedelta(days=rng.randrange(60)))
                        for fid in rng.sample(people, rng.randint(1, len(people)))
                        for begin in [first + timedelta(days=rng.randrange(-20, 30))]]
    types, rules = [], {}
    for key in ("one", "two", "three", "four"):
        types.append(night(key, rng.randint(1, 3), rng.choice([1.0, 1.5, 2.0]),
                           rng.choice(["weekday", "weekend", "holiday", "any"])))
        rules[key] = [Rule(start, F(rng.sample([1, 2, 3], rng.randint(0, 2))),
                           F(rng.sample(["g", "h"], rng.randint(0, 1))))
                      for start in (None, first + timedelta(days=rng.randrange(40)))]
    pools = pools_of(people, rules, {name: Group(members=tuple(found))
                                     for name, found in stints.items()}, level)
    off = F((fid, first + timedelta(days=rng.randrange(60) + k)) for fid in people
            for k in range(rng.randrange(9)))
    span = [first + timedelta(days=k) for k in range((last - first).days + 1)]

    def may(fid, key, d):
        rule = rules[key][1] if d >= rules[key][1].start else rules[key][0]
        in_group = any(a == fid and b <= d <= c for g in rule.groups for a, b, c in stints[g])
        return (not rule.levels or level[fid] in rule.levels) and (not rule.groups or in_group)

    def applies(t, d):
        kind = "holiday" if d in HOLIDAYS else "weekend" if d.weekday() > 4 else "weekday"
        return t["days"] in ("any", kind)

    existing = []
    for d in span:
        for t in types:
            if applies(t, d) and rng.random() < 0.15:
                existing += [(d, t["key"], fid) for fid in
                             rng.sample(people, rng.randint(1, min(2, t["needed"])))]
    options = dict(unavailable=off, weekend_as_block=rng.random() < 0.5, existing=existing,
                   rather_not=F((fid, rng.choice(span)) for fid in people))
    result = fill(first, last, types, people, pools, **options)
    booked = triples(result)
    unmet = Counter((u["date"], u["shift_type_key"]) for u in result["unmet"])

    assert all(may(fid, key, d) and (fid, d) not in off for d, key, fid in booked)
    everything = Counter(booked + existing)
    assert max(everything.values(), default=1) == 1, "somebody has two places of one shift"
    for d in span:
        for t in types:
            key = t["key"]
            there = [fid for x, k, fid in everything if (x, k) == (d, key)]
            if applies(t, d):
                assert len(there) + unmet[d, key] == t["needed"]
                if unmet[d, key]:  # then really nobody was left
                    assert not [fid for fid in people if may(fid, key, d)
                                and (fid, d) not in off and fid not in there]
            else:
                assert not there and not unmet[d, key]
    points = Counter()
    for _, key, fid in everything:
        points[fid] += next(t["weight"] for t in types if t["key"] == key)
    assert {b["fellow_id"]: b["range_points"] for b in result["balance"]} == {
        fid: pytest.approx(points[fid]) for fid in people}
    assert result == fill(first, last, types, people, pools, **options)  # deterministic


# ── Reasons ───────────────────────────────────────────
def test_reasons_compare_with_those_who_may_take_the_shift():
    """a and b are the team. a has a point from August; the plan gives b one.

    Two points only a and b could take, so a fair share is one each. c is off,
    but could not have taken it and is not mentioned.
    """
    rules, groups = named(team="ab")
    text, = cl.explain_assignments(
        [(FIRST, "team", "b")], [(day(8, 3), "team", "a")], ["a", "b", "c"], {"team": 1.0},
        HOLIDAYS, F({("c", FIRST)}), pools=pools_of("abc", rules, groups))
    assert text == (
        "Before this fill: 0 points (average of the 2 eligible 0.5) this academic year. "
        "After it: 1 point (average of the 2 eligible 1). "
        "Own fair share is 1 points this academic year. Unavailable: 0 of 1 others.")
