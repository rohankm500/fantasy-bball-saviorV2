"""Replays the season day by day, using only what was known before each game.

One exception: who sat out is taken from the box score, as if injury news was perfect.
"""
from __future__ import annotations

import pandas as pd

from .projection import MIN_GAMES, ROTATION_MINUTES, LastSeason, Settings, Tracker, project

VERSIONS = {"Season average only": "season", "Last 7 games only": "l7",
            "Recent minutes x points per minute": "baseline", "+ who's out": "with_out", "+ defense (full formula)": "projection"}


def replay(logs: pd.DataFrame, last: LastSeason = LastSeason()) -> pd.DataFrame:
    """Formula ingredients and the real result for each rotation player's game."""
    tracker, rows = Tracker(last), []
    for period, day in logs.groupby("period"):
        rosters, league = tracker.rosters(), tracker.league_average()
        for (_, team), played in day.groupby(["gid", "team"]):
            ids = set(played["id"])
            absent = [a for a in rosters.get(team, []) if a.id not in ids]
            for r in played.itertuples():
                found = tracker.ingredients(r.id, r.pos, r.opp, absent, league)
                if found and found["gp"] >= MIN_GAMES and found["mpg"] >= ROTATION_MINUTES:
                    rows.append({"period": period, "id": r.id, "actual": r.fp, **found})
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
