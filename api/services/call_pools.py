"""Who may take which shift: training levels and trainee groups (pure, no database).

A shift type has a list of rules, each in force from its start date until the
next one starts. A rule names training levels, groups or both; the person needs
one of the levels *and* one of the groups. A type without a rule on a day is
open to everybody, so a program that sets nothing up has no pools at all.

Everything is judged on the date of the shift: the level (it goes up on its own
every academic year), the dates of a membership, and the rule. A shift worked
in September keeps counting by September's rules after a change in January.
"""

from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Rule:
    """``start`` None: from the beginning. No levels and no groups: everybody."""

    start: date | None = None
    levels: frozenset = frozenset()
    groups: frozenset = frozenset()

    @property
    def open(self) -> bool:
        return not self.levels and not self.groups


@dataclass(frozen=True)
class Group:
    """Everybody at one of ``levels``, plus ``members``: ``(person id, first
    day | None, last day | None)``."""

    levels: frozenset = frozenset()
    members: tuple = ()


def rule_on(rules: Iterable[Rule], day: date) -> Rule:
    """The rule in force on that day."""
    current = Rule()
    for rule in sorted(rules, key=lambda r: r.start or date.min):
        if rule.start is None or rule.start <= day:
            current = rule
    return current


class Pools:
    """Answers "who may take this type on this day", remembering what it worked out.

    ``level_on(person id, day)`` gives a level or None, and may change only when
    ``year_of(day)`` does. False (``if pools``) while no rule limits anything,
    so that callers can keep to the plain way.
    """

    def __init__(self, rules: Mapping[str, Iterable[Rule]], groups: Mapping[str, Group],
                 people: Iterable[str], level_on: Callable[[str, date], int | None],
                 year_of: Callable[[date], int]):
        self._rules = {key: tuple(found) for key, found in rules.items()}
        self._groups = dict(groups)
        self._people = tuple(people)
        self._level_on, self._year_of = level_on, year_of
        # Between two of these days, nobody joins or leaves a group.
        self._breaks = sorted(
            {first for group in self._groups.values() for _, first, _ in group.members if first}
            | {last + timedelta(days=1)
               for group in self._groups.values() for _, _, last in group.members if last})
        self._levels, self._members, self._eligible = {}, {}, {}

    def __bool__(self) -> bool:
        return any(not rule.open for rules in self._rules.values() for rule in rules)

    def _moment(self, day: date) -> tuple[int, int]:
        return self._year_of(day), bisect_right(self._breaks, day)

    def level(self, person: str, day: date) -> int | None:
        year = self._year_of(day)
        if year not in self._levels:
            self._levels[year] = {fid: self._level_on(fid, day) for fid in self._people}
        return self._levels[year].get(person)

    def members(self, group_id: str, day: date) -> frozenset:
        """Nobody, for a group that does not exist."""
        at = (group_id, self._moment(day))
        if at not in self._members:
            group = self._groups.get(group_id, Group())
            self._members[at] = frozenset(
                [fid for fid in self._people if self.level(fid, day) in group.levels]
                + [fid for fid, first, last in group.members
                   if (first is None or first <= day) and (last is None or day <= last)])
        return self._members[at]

    def groups_of(self, person: str, day: date) -> list[str]:
        return [gid for gid in self._groups if person in self.members(gid, day)]

    def eligible(self, key: str, day: date) -> frozenset | None:
        """The people who may take this type that day. None: everybody."""
        rules = self._rules.get(key)
        if not rules:
            return None
        rule = rule_on(rules, day)
        if rule.open:
            return None
        at = (rule, self._moment(day))
        if at not in self._eligible:
            allowed = set(self._people)
            if rule.levels:
                allowed = {fid for fid in allowed if self.level(fid, day) in rule.levels}
            if rule.groups:
                allowed &= frozenset().union(*(self.members(gid, day) for gid in rule.groups))
            self._eligible[at] = frozenset(allowed)
        return self._eligible[at]

    def allows(self, person: str, key: str, day: date) -> bool:
        allowed = self.eligible(key, day)
        return allowed is None or person in allowed
