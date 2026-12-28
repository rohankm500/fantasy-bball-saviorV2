"""How each of your players looks for the rest of the season, next to the best free agent.

It uses the trade formula: swap a player for each healthy free agent, and see what the best swap
would do to your points a week. That's also how trades are judged, so the two always agree.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .projection import MIN_GAMES, TRADE, Tracker
from .trade_finder import Side

KEEP, CLOSE, UPGRADE = "Keep", "Close call", "Could upgrade"
CLEARLY_BETTER = 5.0     # points a week over the best free agent
CLEARLY_WORSE = -10.0    # about 3 points a game. Less than that is well within a normal miss
LATELY = 7               # games
STREAK = 0.15
MINUTES_MOVED = 3.0
CUT_SHORT = 0.5          # of usual minutes


@dataclass(frozen=True)
class Outlook:
    id: int
    edge: float                    # points a week over the best free agent
    instead: int | None            # that free agent
    games: int
    average: float
    lately: float
    minutes: float
    recent_minutes: float
    cut_short: float | None        # minutes in the last game, if they left it early and are hurt
    without_it: float | None       # their projection per team game if that game didn't count

    @property
    def verdict(self) -> str:
        return (KEEP if self.edge >= CLEARLY_BETTER else
                CLOSE if self.edge > CLEARLY_WORSE else UPGRADE)


def swap(side: Side, pid: int, free: Iterable[int]) -> tuple[float, int | None]:
    """What you'd lose a week by swapping a player for the best free agent, and who that is."""
    def gain(add: int) -> float:
        parts = side.parts(side.roster, side.roster - {pid} | {add})
        return sum(side.weights[k] * v for k, v in parts.items())
    best = max(((gain(p), p) for p in free), default=(0.0, None))
    return -best[0], best[1]


def outlook(side: Side, tracker: Tracker, free: Iterable[int], hurt: set[int],
            points: dict[int, float]) -> list[Outlook]:
    """Everyone on the team, best first. free should only be players who are healthy now."""
    free, found = list(free), []
    for pid in side.roster:
        games = tracker.games.get(pid, [])
        n = len(games)
        average = sum(g["fp"] for g in games) / n if n else 0.0
        minutes = sum(g["min"] for g in games) / n if n else 0.0
        last = games[-LATELY:]
        cut = without = None
        if pid in hurt and n > MIN_GAMES and games[-1]["min"] < CUT_SHORT * minutes:
            cut = games[-1]["min"]
            usual = tracker.recent_minutes(games[:-1]) - tracker.recent_minutes(games)
            without = points[pid] + (TRADE["players"].get("recent_minutes", 0.0)
                                     * tracker.rate(pid) * usual)
        found.append(Outlook(
            pid, *swap(side, pid, free), n, average,
            sum(g["fp"] for g in last) / len(last) if last else 0.0, minutes,
            tracker.recent_minutes(games) if games else 0.0, cut, without))
    return sorted(found, key=lambda o: -o.edge)


def reasons(o: Outlook, instead: str, points: float) -> list[str]:
    """Why, in short plain sentences."""
    if o.edge >= 1:
        found = [f"Worth about {o.edge:.0f} points a week more than {instead}, the best free agent "
                 "for that spot."]
    elif o.edge <= -1:
        found = [f"{instead} projects about {-o.edge:.0f} points a week better."]
    else:
        found = [f"About even with {instead}, the best free agent for that spot."]
    if o.games < MIN_GAMES:
        return [*found, f"Only {o.games} game{'s' if o.games != 1 else ''} this season, so this is "
                        "mostly a guess from last season. It's marked down, because players coming "
                        "back from long injuries usually give less."]
    if o.cut_short is not None:
        found.append(f"Left the last game early ({o.cut_short:.0f} minutes), which drags this "
                     f"down. Without that game the projection would be {o.without_it:.1f}, not "
                     f"{points:.1f}.")
    change = o.lately / o.average - 1 if o.average > 0 else 0.0
    if abs(change) >= STREAK and o.games >= 2 * LATELY:
        found.append(f"{'Hot' if change > 0 else 'Cooling off'}: {o.lately:.0f} a game over the "
                     f"last {LATELY}, {o.average:.0f} for the season.")
    moved = o.recent_minutes - o.minutes
    if o.cut_short is None and abs(moved) >= MINUTES_MOVED:
        found.append(f"Playing {'more' if moved > 0 else 'less'} lately: about "
                     f"{o.recent_minutes:.0f} minutes, {o.minutes:.0f} for the season.")
    return found
