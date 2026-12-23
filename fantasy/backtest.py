"""Replays the season day by day, using only what was known before each game.

One exception: who sat out is taken from the box score, as if injury news was perfect.
"""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

from .projection import MIN_GAMES, ROTATION_MINUTES, Settings, Tracker, project

VERSIONS = {"Season average only": "season", "Your baseline (season, last 15, last 7)": "baseline",
            "+ who's out": "with_out", "+ defense (your slider formula)": "projection",
            "Learned formula": "learned"}


def replay(logs: pd.DataFrame, last_season: dict[int, tuple] | None = None) -> pd.DataFrame:
    """Formula ingredients and the real result for each rotation player's game."""
    tracker, rows = Tracker(last_season), []
    for period, day in logs.groupby("period"):
        rosters, league = tracker.rosters(), tracker.league_average()
        for (_, team), played in day.groupby(["gid", "team"]):
            ids = set(played["id"])
            absent = [a for a in rosters.get(team, []) if a.id not in ids]
            for r in played.itertuples():
                found = tracker.ingredients(r.id, r.pos, r.opp, absent, league, r.team)
                if found and found["gp"] >= MIN_GAMES and found["mpg"] >= ROTATION_MINUTES:
                    rows.append({"period": period, "id": r.id, "actual": r.fp, "home": r.home,
                                 **found})
        tracker.add_day(day)
    return pd.DataFrame(rows)


def in_range(rows: pd.DataFrame, settings: Settings) -> float:
    """How often the real result landed inside the 80% range."""
    f = project(rows, settings)
    return float(f["actual"].between(f["low"], f["high"]).mean())


def compare(rows: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    f = project(rows, replace(settings, learned=False))
    f["learned"] = project(rows, replace(settings, learned=True))["projection"]
    base = (f["season"] - f["actual"]).abs().mean()
    out = []
    for label, column in VERSIONS.items():
        error = f[column] - f["actual"]
        out.append({"Version": label, "Average miss": error.abs().mean(),
                    "Better than season average": 100 * (1 - error.abs().mean() / base),
                    "Too high or low by": error.mean()})
    return pd.DataFrame(out)
