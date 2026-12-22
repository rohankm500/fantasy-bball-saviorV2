"""Compares projections with what really happened.

Two sources of projections: a file saved from Daily pickups before the games (exactly what was
shown), or a rebuild for a past day from only the games before it.
"""
from __future__ import annotations

import json
import math

import pandas as pd

from . import espn
from .backtest import day_ingredients
from .projection import Settings, project, track

COLUMNS = ["Date", "Player", "Team", "Projected", "Player ID", "Data from", "Scoring"]
PLAYED, DID_NOT_PLAY, NOT_FINAL, NO_GAME = "", "Didn't play", "Not final yet", "No game found"


def to_csv(f: pd.DataFrame, day, loaded: str, scoring: dict[str, float]) -> bytes:
    """Projections as a file. Scoring goes along so results are always scored the same way."""
    return pd.DataFrame({
        "Date": day.isoformat(), "Player": f["name"], "Team": f["team"].map(espn.TEAMS),
        "Projected": f["projection"].round(6), "Player ID": f["id"], "Data from": loaded,
        "Scoring": json.dumps(scoring)}, columns=COLUMNS).to_csv(index=False).encode()


def from_csv(file) -> tuple[pd.DataFrame, object, str, dict[str, float]]:
    """Projections, their day, when their data was loaded, and the scoring used."""
    try:
        saved = pd.read_csv(file)
        day = pd.to_datetime(saved["Date"]).dt.date.unique()
        scoring = {str(k): float(v) for k, v in json.loads(saved["Scoring"].iloc[0]).items()}
        projected = pd.to_numeric(saved["Projected"])
        if (len(day) != 1 or saved["Player ID"].duplicated().any()
                or not all(map(math.isfinite, [*projected, *scoring.values()]))):
            raise ValueError
        teams = {name: t for t, name in espn.TEAMS.items()}
        found = pd.DataFrame({"id": saved["Player ID"].astype("int64"), "name": saved["Player"],
                              "team": saved["Team"].map(teams), "projection": projected})
        return found, day[0], str(saved["Data from"].iloc[0]), scoring
    except (ValueError, KeyError, IndexError, AttributeError, TypeError, OverflowError):
        raise espn.EspnError("That doesn't look like a file saved from Daily pickups. "
                             "If you edited it, save a fresh one.") from None


def rebuild(logs: pd.DataFrame, day, settings: Settings) -> pd.DataFrame:
    """What the formula says for everyone who played on a past day, using earlier games only."""
    played = logs[logs["date"] == day]
    if played.empty:
        return pd.DataFrame()
    rows = day_ingredients(track(logs, int(played["period"].min())), played)
    return project(pd.DataFrame(rows), settings) if rows else pd.DataFrame()


def compare(projected: pd.DataFrame, logs: pd.DataFrame, schedule: pd.DataFrame, day,
            now: float) -> pd.DataFrame:
    """Projected next to actual. Actual is empty for anyone without a finished game."""
    box = logs.loc[logs["date"] == day, ["id", "fp", "min"]].rename(columns={"fp": "actual"})
    f = projected[["id", "name", "team", "projection"]].merge(box, on="id", how="left")
    f["difference"] = f["actual"] - f["projection"]
    games = schedule[schedule["date"] == day]
    starts = {t: g.start for g in games.itertuples() for t in (g.home, g.away)}

    def note(team, actual) -> str:
        if pd.notna(actual):
            return PLAYED
        if team not in starts:
            return NO_GAME
        return NOT_FINAL if starts[team] > now - espn.GAME_SECONDS else DID_NOT_PLAY

    f["note"] = [note(t, a) for t, a in zip(f["team"], f["actual"])]
    return f.sort_values("projection", ascending=False).reset_index(drop=True)
