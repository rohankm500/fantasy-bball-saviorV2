"""Replay past days using only what was known before each one."""
from __future__ import annotations

import pandas as pd

from .projection import MIN_GAMES, ROTATION_MINUTES, SeasonState, Settings, project

VERSIONS = {
    "Season average only": "season",
    "Baseline": "baseline",
    "+ Star boost and team strength": "with_context",
    "+ Defense (full formula)": "projection",
}


def replay(logs: pd.DataFrame) -> pd.DataFrame:
    """Features and actual points for each rotation player's game."""
    state, rows = SeasonState(), []
    for period, day in logs.groupby("period"):
        rosters, league = state.rosters(), state.league_defense()
        for (_, team), played in day.groupby(["gid", "team"]):
            ids = set(played["id"])
            absent = state.absences(rosters.get(team, {}), lambda p: p not in ids)
            for r in played.itertuples():
                feats = state.features(r.id, r.pos, r.opp, absent, league)
                if feats and feats["gp"] >= MIN_GAMES and feats["mpg"] >= ROTATION_MINUTES:
                    rows.append({"period": period, "date": r.date, "id": r.id, "name": r.name,
                                 "team": r.team, "opp": r.opp, "actual": r.fp, **feats})
        state.absorb(day, rosters)
    return pd.DataFrame(rows)


def evaluate(features: pd.DataFrame, settings: Settings = Settings()) -> pd.DataFrame:
    f = project(features, settings)
    f["with_context"] = f["baseline"] * f["context"]
    return f[f["season"] > 5]


def summary(results: pd.DataFrame, top_n: int = 5) -> pd.DataFrame:
    rows = []
    for label, col in VERSIONS.items():
        miss = results[col] - results["actual"]
        top = results.sort_values(col, ascending=False).groupby("period").head(top_n)
        rows.append({"Version": label, "Average miss": miss.abs().mean(), "Bias": miss.mean(),
                     "Top picks: actual": top["actual"].mean(),
                     "Top picks: projected": top[col].mean()})
    return pd.DataFrame(rows)


def typical_ranges(results: pd.DataFrame, projections: pd.Series,
                   low: float = 0.25, high: float = 0.75) -> pd.DataFrame:
    """Where the middle half of games landed for past projections of similar size."""
    if len(results) < 100:
        return pd.DataFrame({"low": float("nan"), "high": float("nan")}, index=projections.index)
    past = results.sort_values("projection")
    error = (past["actual"] - past["projection"]).to_numpy()
    past_proj = past["projection"].to_numpy()
    k = max(50, min(400, len(past) // 5))
    bounds = []
    for p in projections:
        mid = past_proj.searchsorted(p)
        start = min(max(0, mid - k // 2), len(past) - k)
        near = pd.Series(error[start:start + k])
        bounds.append((max(0.0, p + near.quantile(low)), max(0.0, p + near.quantile(high))))
    return pd.DataFrame(bounds, columns=["low", "high"], index=projections.index)
