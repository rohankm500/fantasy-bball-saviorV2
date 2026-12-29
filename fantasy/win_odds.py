"""Who wins each matchup, by playing out the rest of it thousands of times.

Every team starts from its real score and sets its best lineup each day. In each run, players sit
or play by their chance, and each game lands above or below its projection by as much as real games
do. tests/win_odds/check.py measured those sizes and replays past matchups to check the odds.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .team import best_lineup

RUNS = 10_000
GAME_LENGTH = 2.5 * 3600   # seconds, from the scheduled start
BREAK_DAYS = 5         # this long without an NBA game is the All-Star break
SHOWS_UP = 0.93        # a healthy player's chance to play, because some sit out without warning
GAME_SPREAD = 10.9     # a game's typical miss is this many points
GAME_SPREAD_SHARE = 0.06   # plus this share of the projection
WEEK_SPREAD = 0.17     # how far off a player's projection is all week, as a share of it
TEAM_SPREAD = 0.085    # moves and lineups the app can't see, as a share of the points left


@dataclass(frozen=True)
class Game:
    points: float          # projected, if they play
    chance: float = 1.0
    left: float = 1.0      # the share of the game still to be played


def play_out(score: float, roster: Iterable[int], days: dict[dt.date, dict[int, Game]],
             fits: dict[int, tuple], slots: dict[int, int], rng: np.random.Generator,
             runs: int = RUNS, slots_on: dict[dt.date, dict[int, int]] | None = None,
             playing: dict[int, Game] | None = None,
             by_day: dict[dt.date | None, float] | None = None) -> np.ndarray:
    """One team's final score in every run. `playing` holds starters whose games are under way.
    Pass a `by_day` dict to have it filled with the average points from each day still to come, and
    from `playing` under None. They add up to the average final score, minus `score`."""
    roster, parts = set(roster), {None: np.zeros(runs)}
    off = {p: rng.normal(1, WEEK_SPREAD, runs) for p in sorted(roster)}

    def result(pid: int, g: Game) -> np.ndarray:
        spread = GAME_SPREAD + GAME_SPREAD_SHARE * g.points
        return g.points * g.left * off[pid] + rng.normal(0, spread * g.left ** .5, runs)

    for pid, g in (playing or {}).items():
        if pid in off:
            parts[None] += result(pid, g)
    for date, games in days.items():
        mine = {p: games[p] for p in sorted(roster & games.keys()) if games[p].points > 0}
        points = {p: g.points for p, g in mine.items()}
        room = (slots_on or {}).get(date, slots)
        unsure = [p for p, g in mine.items() if g.chance < 1]
        # Lineups are set knowing who's in, so each mix of who plays gets its own best lineup.
        sits = np.array([rng.random(runs) >= mine[p].chance for p in unsure]).reshape(-1, runs)
        code = (1 << np.arange(len(unsure))) @ sits if unsure else np.zeros(runs, int)
        starts = {p: np.zeros(runs, bool) for p in mine}
        for mix in np.unique(code):
            out = {p for i, p in enumerate(unsure) if mix >> i & 1}
            here = code == mix
            for p in best_lineup({p: v for p, v in points.items() if p not in out}, fits, room):
                starts[p] |= here
        parts[date] = np.zeros(runs)
        for p, g in mine.items():
            if starts[p].any():
                parts[date] += result(p, g) * (starts[p] & (rng.random(runs) < SHOWS_UP))
    moves = rng.normal(1, TEAM_SPREAD, runs)
    if by_day is not None:
        by_day.update({d: float((x * moves).mean()) for d, x in parts.items()})
    return score + sum(parts.values()) * moves


def last_day(schedule: pd.DataFrame, first_period: int, weeks: int = 1) -> tuple[dt.date, dt.date]:
    """The first and last day of a matchup that began on this ESPN day. They end on Sundays, and
    the one around the All-Star break gets an extra week."""
    known = schedule.iloc[(schedule["period"] - first_period).abs().argmin()]
    start = known["date"] + dt.timedelta(int(first_period - known["period"]))
    end = start + dt.timedelta(6 - start.weekday() + 7 * (weeks - 1))
    dates = sorted(set(schedule["date"]))
    for before, after in zip(dates, dates[1:]):
        if (after - before).days >= BREAK_DAYS and start <= before <= end:
            end += dt.timedelta(7)
    return start, end


def chance_to_win(mine: np.ndarray, theirs: np.ndarray) -> float:
    """A tie counts as half."""
    return float(np.mean(mine > theirs) + np.mean(mine == theirs) / 2)
