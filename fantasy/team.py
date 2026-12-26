"""What a move does for one fantasy team: its best lineup every day, with and without the move.

A pickup only helps on days they'd really start, so everything is measured in lineup points.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass

OPEN_SPOT = 0   # "drops" nobody, because the roster has room


def best_lineup(points: dict[int, float], fits: dict[int, tuple], slots: dict[int, int],
                ) -> dict[int, int]:
    """Player -> lineup slot, for the most points. Taking players from best to worst and moving
    earlier ones to another slot when that makes room always finds the best lineup."""
    placed: dict[int, list[int]] = {s: [] for s, n in slots.items() if n > 0}

    def place(pid: int, seen: set[int]) -> bool:
        open_to = [s for s in fits.get(pid, ()) if s in placed and s not in seen]
        for s in open_to:
            if len(placed[s]) < slots[s]:
                placed[s].append(pid)
                return True
        for s in open_to:
            if s in seen:
                continue
            seen.add(s)
            for other in list(placed[s]):
                if place(other, seen):
                    placed[s].remove(other)
                    placed[s].append(pid)
                    return True
        return False

    for pid in sorted(points, key=lambda p: (-points[p], p)):
        if points[pid] > 0:
            place(pid, set())
    return {pid: s for s, pids in placed.items() for pid in pids}


@dataclass(frozen=True)
class Move:
    add: int
    drop: int
    gain: float


class Planner:
    """Lineup points for any roster over a set of days."""

    def __init__(self, days: dict[dt.date, dict[int, float]], fits: dict[int, tuple],
                 slots: dict[int, int], slots_on: dict[dt.date, dict[int, int]] | None = None,
                 ) -> None:
        self.days, self.fits, self.slots = days, fits, slots
        self.slots_on = slots_on or {}   # days when some slots are already used up
        self._known: dict[tuple, float] = {}

    def lineup(self, date: dt.date, roster: Iterable[int]) -> dict[int, int]:
        points = self.days[date]
        return best_lineup({p: points[p] for p in roster if p in points}, self.fits,
                           self.slots_on.get(date, self.slots))

    def on(self, date: dt.date, roster: Iterable[int]) -> float:
        key = (date, frozenset(p for p in roster if p in self.days[date]))
        if key not in self._known:
            self._known[key] = sum(self.days[date][p] for p in self.lineup(date, key[1]))
        return self._known[key]

    def total(self, roster: Iterable[int]) -> float:
        roster = set(roster)
        return sum(self.on(d, roster) for d in self.days)

    def alone(self, pid: int) -> float:
        """Everything a player would score, if they always started."""
        return sum(points.get(pid, 0.0) for points in self.days.values())

    def moves(self, roster: set[int], adds: Iterable[int], drops: Iterable[int]) -> list[Move]:
        """The best drop for each pickup, best pickups first."""
        now, drops = self.total(roster), list(drops)
        found = []
        for a in adds:
            options = [Move(a, d, self.total(roster - {d} | {a}) - now) for d in drops]
            if options:
                # On a tie, drop whoever would score the least.
                found.append(max(options, key=lambda m: (round(m.gain, 6), -self.alone(m.drop))))
        return sorted(found, key=lambda m: -m.gain)

    def plan(self, roster: set[int], adds: Iterable[int], drops: Iterable[int], most: int,
             worth: float) -> list[Move]:
        """The best moves in order. Each one counts the moves before it."""
        roster, adds, drops, steps = set(roster), list(adds), list(drops), []
        while len(steps) < most and (options := self.moves(roster, adds, drops)):
            best = options[0]
            if best.gain < worth:
                break
            steps.append(best)
            roster = roster - {best.drop} | {best.add}
            adds.remove(best.add)
            drops.remove(best.drop)
        return steps

    def after_trade(self, roster: set[int], gives: set[int], gets: set[int],
                    free: Iterable[int]) -> tuple[set[int], list[int], list[int]]:
        """The roster after a trade, plus who has to be picked up or dropped to keep it the same
        size: whichever free agents help the lineup most, or whichever players not in the trade
        it would miss least."""
        after, extra = roster - gives | gets, len(gets) - len(gives)
        added, dropped = [], []
        for _ in range(-extra):
            if options := set(free) - after - gives:
                added.append(max(options, key=lambda p: (self.total(after | {p}), self.alone(p))))
                after = after | {added[-1]}
        for _ in range(extra):
            if options := after - gets:
                dropped.append(max(options, key=lambda p: (self.total(after - {p}),
                                                           -self.alone(p))))
                after = after - {dropped[-1]}
        return after, added, dropped
