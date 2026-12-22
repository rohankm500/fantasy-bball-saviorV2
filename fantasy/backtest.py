"""Replays the season day by day, using only what was known before each game.

One exception: who sat out is taken from the box score, as if injury news was perfect.
"""
from __future__ import annotations

import pandas as pd

from .projection import MIN_GAMES, ROTATION_MINUTES, Settings, Tracker, project

VERSIONS = {"Season average only": "season", "Your baseline (season, last 15, last 7)": "baseline",
            "+ who's out": "with_out", "+ defense (full formula)": "projection"}


def day_ingredients(tracker: Tracker, day: pd.DataFrame) -> list[dict]:
    """Formula ingredients and the real result for one day's games, from games before it."""
    rosters, league, rows = tracker.rosters(), tracker.league_average(), []
    for (_, team), played in day.groupby(["gid", "team"]):
        ids = set(played["id"])
        absent = [a for a in rosters.get(team, []) if a.id not in ids]
        for r in played.itertuples():
            found = tracker.ingredients(r.id, r.pos, r.opp, absent, league)
            if found and found["gp"] >= MIN_GAMES:
                rows.append({"period": r.period, "id": r.id, "name": r.name, "team": r.team,
                             "actual": r.fp, **found})
    return rows


def replay(logs: pd.DataFrame) -> pd.DataFrame:
    """Formula ingredients and the real result for each rotation player's game."""
    tracker, rows = Tracker(), []
    for _, day in logs.groupby("period"):
        rows += [r for r in day_ingredients(tracker, day) if r["mpg"] >= ROTATION_MINUTES]
        tracker.add_day(day)
    return pd.DataFrame(rows)


def compare(rows: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    f = project(rows, settings)
    base = (f["season"] - f["actual"]).abs().mean()
    out = []
    for label, column in VERSIONS.items():
        error = f[column] - f["actual"]
        out.append({"Version": label, "Average miss": error.abs().mean(),
                    "Better than season average": 100 * (1 - error.abs().mean() / base),
                    "Too high or low by": error.mean()})
    return pd.DataFrame(out)
