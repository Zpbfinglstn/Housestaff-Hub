"""Without pools, auto-fill and the tally give what they gave before pools existed.

``GOLDEN`` holds digests of what commit 96b74a0, the last one without pools,
answered for these random programs: 1 to 16 people, any mix of time off,
exemptions, wishes, history, covers and block weekends. A change here means
that programs without groups would get another schedule for the same input.
"""

import hashlib
import json
import random
from datetime import date, timedelta

import pytest

from services import call_logic as cl
from services.call_pools import Pools, Rule

TYPES = [{"key": "weeknight", "weight": 1.0, "days": "weekday"},
         {"key": "weekend_call", "weight": 2.0, "days": "weekend"},
         {"key": "weekend_rounds", "weight": 1.5, "days": "weekend"},
         {"key": "holiday", "weight": 3.0, "days": "holiday"},
         {"key": "extra", "weight": 0.35, "days": "any"}]
WEIGHTS = {t["key"]: t["weight"] for t in TYPES}
NAMES = {d: name for year in range(2023, 2029) for d, name in cl.us_federal_holidays(year)}
TALLY_FIELDS = ["fellow_id", "name", "total", "by_type", "weekend_shifts", "weekends_worked",
                "holiday_shifts", "weighted_points", "worked_points", "delta_from_mean",
                "expected_points", "delta_from_expected", "exempt_days", "warnings"]

GOLDEN = dict(enumerate([
    "39e074c1ab7e851c", "5d33af8a83852fc4", "067743aae836d13e", "e2717877e68f15ad",
    "b124916dc61399c9", "f634f103ca39fc63", "39d7dfde89e8cecd", "3fa6f5da89e86961",
    "ec5addece543696b", "713a1fd116fbf3b4", "a1a7a80539991997", "7b860352b9a73307",
    "6537b6126370fe0c", "6de497616a263f5e", "263d62f6ea3c4280", "e6bc97642b232c73",
    "2c7b3b0b8979f8c8", "ab98a739bf6f1174", "af9f52bc200e99ee", "1f5caed56213b260",
    "73d01557589e9409", "a339d45c74166cb8", "4d96fe454f032d2c", "370b2db18f57438a",
    "42e7b0d1b96a6443", "b0e48b91f5dc5082", "3b74d4af92302790", "c83744bf1136901b",
    "50fa3530b344e7e0", "3e286ad92dd6eab3", "7537b0c9c1c2e072", "a64068c8bd2a4509",
    "b9f09642c3187cc8", "095e2e4adcdac2ab", "fbe33003f41aa100", "f7c64c1a9f4bccbb",
    "66101530596aa7a2", "b81ee8411652e21b", "550ec4e31239ea15", "5f925178a7cf7e2d",
])) | {
    # Found by looking for one that notices when pairs of weekend shifts are not
    # compared again after the weekend targets have moved.
    167: "9b3e45e83705f2fa",
}


def program(seed):
    """Arguments for one auto-fill, and the shifts around it."""
    rng = random.Random(seed)
    people = [f"p{i:02d}" for i in range(rng.randint(1, 16 if seed % 5 == 0 else 8))]
    types = rng.sample(TYPES, rng.randint(1, 5))
    start = date(2026, 7, 1) + timedelta(days=rng.randrange(360))
    end = start + timedelta(days=rng.randrange(1, 150))
    first, last = cl.academic_year(start)

    def stretches(chance, most, begin=start, finish=end):
        found = set()
        for who in people:
            while rng.random() < chance:
                at = begin + timedelta(days=rng.randrange((finish - begin).days + 1))
                found |= {(who, at + timedelta(days=k)) for k in range(rng.randint(1, most))}
        return frozenset(found)

    def shifts(begin, finish, chance):
        found, day = [], begin
        while day <= finish:
            for t in types:
                if cl.type_applies(t["days"], day, NAMES) and rng.random() < chance:
                    credit = rng.choice([None, None, None, rng.choice(people)])
                    found.append((day, t["key"], rng.choice(people + ["left"]), credit))
            day += timedelta(days=1)
        return found

    exempt = frozenset()
    if rng.random() < 0.5:
        exempt = frozenset(pair for pair in sorted(stretches(0.4, 60, first, max(last, end)))
                           if pair[1].weekday() < 5 or rng.random() < 0.5)
    baseline = shifts(first, start - timedelta(days=1), rng.choice([0, 0.5, 1]))
    past = [(d, "holiday", rng.choice(people)) for d in sorted(NAMES) if d < start]
    options = dict(
        unavailable=stretches(0.5, 14), weekend_as_block=rng.random() < 0.5,
        nearby=[(start - timedelta(days=1), "weeknight", rng.choice(people))],
        exempt=exempt, make_up_exempt=rng.random() < 0.5, rather_not=stretches(0.5, 6))
    if rng.random() < 0.6:
        repeats, counts = cl.holiday_memory(start, end, NAMES, past)
        options.update(repeat_holiday=repeats, prior_holidays=counts)
    existing = shifts(start, end, rng.choice([0, 0.15]))
    return (start, end, types, people, baseline, existing, set(NAMES), WEIGHTS), options


def digest(seed, logic=cl, **pools):
    args, options = program(seed)
    people, stored = args[3], args[4] + args[5]
    filled = logic.compute_autofill(*args, **options, **pools)
    plan = [(a["date"], a["shift_type_key"], a["fellow_id"]) for a in filled["assignments"]]
    rows = logic.compute_tally(people, {}, stored + plan, WEIGHTS, set(NAMES),
                               exempt=options["exempt"],
                               make_up_exempt=options["make_up_exempt"], **pools)
    reasons = logic.explain_assignments(plan, stored, people, WEIGHTS, set(NAMES),
                                        options["unavailable"], exempt=options["exempt"],
                                        make_up_exempt=options["make_up_exempt"], **pools)
    answer = [filled, [{field: row[field] for field in TALLY_FIELDS} for row in rows], reasons]
    return hashlib.sha256(json.dumps(answer, default=str).encode()).hexdigest()[:16]


@pytest.mark.parametrize("seed", GOLDEN)
def test_same_input_same_answer(seed):
    assert digest(seed) == GOLDEN[seed]


@pytest.mark.parametrize("seed", list(GOLDEN)[::4])
def test_rules_that_shut_nobody_out_change_nothing(seed):
    """A type for levels 1 to 3 in a program where everybody is at one of them."""
    people = program(seed)[0][3] + ["left"]
    pools = Pools({t["key"]: [Rule(levels=frozenset({1, 2, 3}))] for t in TYPES}, {}, people,
                  lambda person, day: 2, lambda day: day.year)
    assert pools and digest(seed, pools=pools) == GOLDEN[seed]


def test_the_programs_differ_enough():
    """The digests would prove little if most programs had nothing to fill."""
    sizes = [len(cl.compute_autofill(*args, **options)["assignments"])
             for args, options in map(program, GOLDEN)]
    assert len(GOLDEN) == 41 and sum(size > 20 for size in sizes) >= 25
