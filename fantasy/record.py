"""Keeps score for real: saves each day's guesses before the games, then checks them.

    python -m fantasy.record

GitHub runs this every day (.github/workflows/daily.yml). It only uses public NBA data and ESPN's
standard scoring, so nothing about anyone's league is ever saved. A guess is never changed once
its game has started.
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import espn
from .injuries import OUT
from .projection import MIN_GAMES, ROTATION_MINUTES, Settings, project, slate, track

FOLDER = Path(__file__).resolve().parents[1] / "track_record"
PICKUP_LIMIT = 25     # season averages under this are typical of free agents
WAIT_DAYS = 3         # for a box score, before giving up on a game that wasn't played
VERSIONS = {"season_avg": "Season average", "original": "Original formula",
            "learned": "Learned formula"}


def guess(nba: espn.NbaData, now: float) -> pd.DataFrame:
    """A guess for every rotation player whose game today hasn't started."""
    today = dt.datetime.fromtimestamp(now, espn.EASTERN).date()
    games = nba.schedule[(nba.schedule["date"] == today) & (nba.schedule["start"] > now)]
    if games.empty:
        return pd.DataFrame()
    logs = espn.score(nba, espn.DEFAULT_SCORING)
    tracker = track(logs, int(games["period"].min()),
                    espn.score_last_season(nba, espn.DEFAULT_SCORING))
    rows, _ = slate(tracker, nba.players, games, today)
    if rows.empty:
        return rows
    rows = rows[(rows["gp"] >= MIN_GAMES) & (rows["mpg"] >= ROTATION_MINUTES)]
    if rows.empty:
        return rows
    gid = {t: g.gid for g in games.itertuples() for t in (g.home, g.away)}
    news = ["active" if p.injury not in OUT and p.injury != "DAY_TO_DAY" else
            "out" if p.injury in OUT else p.word or "day-to-day" for p in rows.itertuples()]
    saved = dt.datetime.fromtimestamp(now, dt.timezone.utc)
    return pd.DataFrame({
        "gid": rows["team"].map(gid), "id": rows["id"], "player": rows["name"],
        "team": rows["team"].map(espn.TEAMS), "opponent": rows["opp"].map(espn.TEAMS),
        "news": news, "chance": rows["chance"], "season_avg": rows["season"].round(2),
        "original": project(rows, Settings())["projection"].round(2),
        "learned": project(rows, Settings(learned=True))["projection"].round(2),
        "saved_at": f"{saved:%Y-%m-%d %H:%M} UTC"}).sort_values("learned", ascending=False)


def save_guesses(nba: espn.NbaData, now: float, folder: Path = FOLDER) -> int:
    """Later runs have fresher injury news, so they replace guesses for games still to come."""
    new = guess(nba, now)
    if new.empty:
        return 0
    today = dt.datetime.fromtimestamp(now, espn.EASTERN).date()
    file = folder / "guesses" / f"{today}.csv"
    file.parent.mkdir(parents=True, exist_ok=True)
    if file.exists():
        old = pd.read_csv(file, dtype={"gid": str})
        started = old[~old["gid"].isin(set(new["gid"]))]
        new = pd.concat([started, new]) if len(started) else new
    new.to_csv(file, index=False)
    return len(new)


def save_results(nba: espn.NbaData, now: float, folder: Path = FOLDER) -> list[str]:
    """What really happened, for every day of guesses that's over."""
    today = dt.datetime.fromtimestamp(now, espn.EASTERN).date()
    logs, done = espn.score(nba, espn.DEFAULT_SCORING), []
    played = {(r.gid, r.id): r for r in logs.itertuples()}
    finished = set(logs["gid"])
    for file in sorted((folder / "guesses").glob("*.csv")):
        result = folder / "results" / file.name
        date = dt.date.fromisoformat(file.stem)
        if result.exists() or date >= today or espn.current_season(date) != nba.season:
            continue
        guesses = pd.read_csv(file, dtype={"gid": str})
        if not set(guesses["gid"]) <= finished and (today - date).days < WAIT_DAYS:
            continue
        rows = [{"gid": g.gid, "id": g.id, "player": g.player,
                 "played": int((g.gid, g.id) in played),
                 "minutes": played[g.gid, g.id].min if (g.gid, g.id) in played else 0,
                 "points": round(played[g.gid, g.id].fp, 2) if (g.gid, g.id) in played else 0}
                for g in guesses.itertuples() if g.gid in finished]
        result.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(rows, columns=["gid", "id", "player", "played", "minutes", "points"]
                     ).to_csv(result, index=False)
        done.append(file.stem)
    return done


def load(folder: Path = FOLDER) -> pd.DataFrame:
    """Every guess that has a result, side by side."""
    days = []
    for result in sorted((folder / "results").glob("*.csv")):
        keys = {"gid": str}
        guesses = pd.read_csv(folder / "guesses" / result.name, dtype=keys)
        days.append(guesses.merge(pd.read_csv(result, dtype=keys).drop(columns="player"),
                                  on=["gid", "id"]).assign(date=result.stem))
    return pd.concat(days, ignore_index=True) if days else pd.DataFrame()


def scores(f: pd.DataFrame) -> pd.DataFrame:
    """How far off each version was for players who played, and what its five favorite pickups
    each day really scored. Someone who sat out scored zero, as they would for you."""
    played, pickups, out = f[f["played"] == 1], f[f["season_avg"] < PICKUP_LIMIT], []
    for column, label in VERSIONS.items():
        ranked = pickups.assign(expected=pickups[column] * pickups["chance"])
        top = ranked.sort_values("expected", ascending=False).groupby("date").head(5)
        out.append({"Version": label,
                    "Average miss": (played[column] - played["points"]).abs().mean(),
                    "Top 5 pickups scored": top.groupby("date")["points"].mean().mean()})
    return pd.DataFrame(out)


def injury_check(f: pd.DataFrame) -> pd.DataFrame:
    """How often players really played, for each kind of injury news."""
    g = f.groupby("news").agg(players=("id", "size"), said=("chance", "mean"),
                              played=("played", "mean"))
    return pd.DataFrame({"News": g.index, "Players": g["players"].to_numpy(),
                         "We said": 100 * g["said"].to_numpy(),
                         "Really played": 100 * g["played"].to_numpy()})


def markdown(f: pd.DataFrame) -> list[str]:
    lines = ["| " + " | ".join(f.columns) + " |", "|" + "---|" * len(f.columns)]
    for row in f.itertuples(index=False):
        lines.append("| " + " | ".join(
            ("–" if np.isnan(x) else f"{x:.1f}") if isinstance(x, float) else str(x)
            for x in row) + " |")
    return lines


def write_scoreboard(folder: Path = FOLDER) -> None:
    f = load(folder)
    lines = ["# Scoreboard", "", "Written by `python -m fantasy.record`. Don't edit by hand.", ""]
    if f.empty:
        lines.append("No finished days yet. This fills in the day after the first guesses.")
    else:
        days = f["date"].nunique()
        lines += [f"**{days} day{'s' if days != 1 else ''}**, {f['date'].min()} to "
                  f"{f['date'].max()}: {len(f):,} guesses.", "", *markdown(scores(f)), "",
                  "A lower miss is better. A higher top 5 is better.", "",
                  "## Injury news", "", *markdown(injury_check(f)), "", "## By day", "",
                  "| Day | Players | Season average miss | Learned formula miss |",
                  "|---|---|---|---|"]
        for date, d in sorted(f[f["played"] == 1].groupby("date"), reverse=True):
            miss = [(d[c] - d["points"]).abs().mean() for c in ("season_avg", "learned")]
            lines.append(f"| {date} | {len(d)} | {miss[0]:.1f} | {miss[1]:.1f} |")
    (folder / "scoreboard.md").write_text("\n".join(lines) + "\n")


def main() -> None:
    now = time.time()
    nba = espn.fetch_nba(espn.current_season(dt.datetime.now(espn.EASTERN).date()), now)
    print(f"Saved {save_guesses(nba, now)} guesses for today.")
    print(f"Checked: {', '.join(save_results(nba, now)) or 'nothing new'}.")
    write_scoreboard()


if __name__ == "__main__":
    main()
