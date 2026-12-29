"""Plans a matchup's pickups day by day: who to add, who to drop, and when.

With only so many adds, each one should buy as many useful games as it can. A player picked up on
Monday can be dropped on Wednesday for someone who plays on Thursday, so this looks for the best
whole plan, not just the best next move.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass

from .team import Planner

PLANS_KEPT = 6       # half-built plans to keep improving at once
BY_REST = 10         # free agents tried each day, by points through the end of the matchup
BY_DAY = 6           # and by points that day
BY_SLOT = 2          # and for each lineup slot that day


@dataclass(frozen=True)
class Step:
    date: dt.date
    add: int
    drop: int     # 0 or less is an open roster spot


Plan = tuple[Step, ...]     # in date order


@dataclass(frozen=True)
class Choice:
    """A day someone planned themselves. Its adds can't be taken out, and nothing joins them."""
    date: dt.date
    picks: tuple[tuple[int, int | None], ...]     # who to add and drop. None picks the best drop

    @property
    def adds(self) -> set[int]:
        return {add for add, _ in self.picks}

    @property
    def drops(self) -> set[int]:
        return {drop for _, drop in self.picks if drop is not None}


def open_spots(count: int) -> list[int]:
    """Stand-ins for empty roster spots, so filling one works like any other drop."""
    return [-n for n in range(max(count, 0))]


class Scheduler:
    def __init__(self, planner: Planner, roster: Iterable[int], drops: Iterable[int],
                 free: Iterable[int], move_days: Iterable[dt.date] | None = None) -> None:
        """drops may include open_spots(). move_days are the days a pickup can still count."""
        self.planner, self.drops = planner, set(drops)
        self.roster = frozenset(roster) | {d for d in self.drops if d <= 0}
        self.days = sorted(planner.days)
        self.move_days = [d for d in self.days if move_days is None or d in set(move_days)]
        self.free = set(free) - self.roster
        self.tried = {d: self._worth_trying(d) for d in self.move_days}

    def _worth_trying(self, date: dt.date) -> list[int]:
        """Adding someone before a day they play never helps, so only that day's players count."""
        today = {p: x for p, x in self.planner.days[date].items() if p in self.free and x > 0}
        rest = {p: sum(self.planner.days[d].get(p, 0.0) for d in self.days if d >= date)
                for p in today}
        by_day = sorted(today, key=today.get, reverse=True)
        picks = sorted(rest, key=rest.get, reverse=True)[:BY_REST] + by_day[:BY_DAY]
        for slot in self.planner.slots:
            picks += [p for p in by_day if slot in self.planner.fits.get(p, ())][:BY_SLOT]
        return list(dict.fromkeys(picks))

    def rosters(self, plan: Plan) -> dict[dt.date, frozenset]:
        found, roster = {}, self.roster
        for date in self.days:
            for step in plan:
                if step.date == date:
                    roster = roster - {step.drop} | {step.add}
            found[date] = roster
        return found

    def value(self, plan: Plan) -> float:
        return sum(self.planner.on(d, r) for d, r in self.rosters(plan).items())

    def _with(self, plan: Plan, new: Step) -> Plan:
        """If the plan dropped the same player later on, it drops the new one then instead."""
        later = [Step(s.date, s.add, new.add) if s.drop == new.drop else s for s in plan]
        return tuple(sorted([*later, new], key=lambda s: s.date))   # new goes after ties

    def _without(self, plan: Plan, old: Step) -> Plan:
        return tuple(Step(s.date, s.add, old.drop) if s.drop == old.add else s
                     for s in plan if s != old)

    def one_more(self, plan: Plan, yours: Choice | None = None) -> list[tuple[float, Plan]]:
        """Every way to fit another move into a plan."""
        rosters, used = self.rosters(plan), {s.add for s in plan}
        added_on = {s.add: s.date for s in plan}
        gone = {s.drop: s.date for s in plan}
        now = {d: self.planner.on(d, r) for d, r in rosters.items()}
        total, found = sum(now.values()), []
        for date in self.move_days:
            if yours and date == yours.date:
                continue
            ahead = [d for d in self.days if d >= date]
            can_drop = [p for p in rosters[date]
                        if (p in self.drops or p in used) and added_on.get(p) != date
                        and not (yours and date < yours.date and p in yours.drops)]
            for add in self.tried[date]:
                if add in used:
                    continue
                for drop in can_drop:
                    change = sum(self.planner.on(d, rosters[d] - {drop} | {add}) - now[d]
                                 for d in ahead if drop in rosters[d])
                    # A player who's dropped later the same day was never worth moving.
                    if change > 1e-9 and gone.get(drop) != date:
                        found.append((total + change, self._with(plan, Step(date, add, drop))))
        return sorted(found, key=lambda x: -x[0])

    def polish(self, plan: Plan, yours: Choice | None = None) -> tuple[float, Plan]:
        """Take out one move at a time and see if there's a better one to put in."""
        best = self.value(plan), plan
        improved = True
        while improved:
            improved = False
            for step in best[1]:
                if yours and step.add in yours.adds:
                    continue
                options = self.one_more(self._without(best[1], step), yours)
                if options and options[0][0] > best[0] + 1e-6:
                    best, improved = options[0], True
                    break
        return best

    def plans(self, most: int) -> list[tuple[float, Plan]]:
        """The best plan found with no moves, with one, with two, and so on. Stops early once
        another move doesn't help."""
        return self._grow([(self.value(()), ())], most)

    def what_if(self, yours: Choice, most: int, near: Plan = ()) -> tuple[float, Plan] | None:
        """The best plan that does exactly what you chose on that day, using up to `most` adds in
        all. None if there aren't enough players to drop. It starts both from nothing and from
        the rest of `near`, the plan you're changing."""
        room, found = most - len(yours.picks), []
        for plan in dict.fromkeys([(), self._around(near, yours, room)]):
            if starts := self._place(plan, yours):
                found.append(self._grow(starts, room - len(plan), yours)[-1])
        return max(found, key=lambda x: x[0], default=None)

    def _around(self, plan: Plan, yours: Choice, room: int) -> Plan:
        """A plan without the moves your choice replaces, and small enough to leave room for it."""
        while clash := [s for s in plan if s.date == yours.date or s.add in yours.adds
                        or s.drop in yours.drops]:
            plan = self._without(plan, clash[0])
        while len(plan) > room:
            plan = max((self._without(plan, s) for s in plan), key=self.value)
        return plan

    def _place(self, plan: Plan, yours: Choice) -> list[tuple[float, Plan]]:
        """The best ways to fit your picks into a plan."""
        starts = [(self.value(plan), plan)]
        # Your own drops go first, so the best drops for the rest are picked around them.
        for add, chosen in sorted(yours.picks, key=lambda p: p[1] is None):
            found: dict[frozenset, tuple[float, Plan]] = {}
            for _, before in starts:
                used = {s.add for s in before}
                options = {p for p in self.rosters(before)[yours.date] - yours.adds
                           if (p in self.drops or p in used) and p not in yours.drops}
                for drop in sorted(options) if chosen is None else [chosen]:
                    longer = self._with(before, Step(yours.date, add, drop))
                    found[frozenset(longer)] = (self.value(longer), longer)
            starts = sorted(found.values(), key=lambda x: -x[0])[:PLANS_KEPT]
        return starts

    def _grow(self, beam: list[tuple[float, Plan]], most: int,
              yours: Choice | None = None) -> list[tuple[float, Plan]]:
        best = [beam[0]]
        for _ in range(most):
            options: dict[frozenset, tuple[float, Plan]] = {}
            for _, plan in beam:
                for value, longer in self.one_more(plan, yours)[:PLANS_KEPT * 3]:
                    options.setdefault(frozenset(longer), (value, longer))
            if not options:
                break
            beam = sorted(options.values(), key=lambda x: -x[0])[:PLANS_KEPT]
            top = self.polish(beam[0][1], yours)
            if top[0] <= best[-1][0] + 1e-6:
                break
            beam = [top, *beam[1:]] if top[1] != beam[0][1] else beam
            best.append(top)
        return best

    def gains(self, plan: Plan) -> list[float]:
        """What each move adds to the ones before it."""
        values = [self.value(plan[:n]) for n in range(len(plan) + 1)]
        return [b - a for a, b in zip(values, values[1:])]

    def benched(self, plan: Plan) -> dict[dt.date, list[int]]:
        """Who has a game but no lineup spot each day, even with the best lineup."""
        found = {}
        for date, roster in self.rosters(plan).items():
            points, lineup = self.planner.days[date], self.planner.lineup(date, roster)
            sitting = [p for p in roster if points.get(p, 0) > 0 and p not in lineup]
            if sitting:
                found[date] = sorted(sitting, key=points.get, reverse=True)
        return found
