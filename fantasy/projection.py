"""The projection formula. No web calls and no page code in here.

    Projection = Recent minutes x Points per minute x (Who's out + Defense)

Tracker reads past games and measures the ingredients. project() combines them using the
adjustable Settings, so moving a slider never needs the games to be read again.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

ROTATION_MINUTES = 15   # a teammate's absence only matters if they play this much
STAR_MINUTES = 28
STARS_PER_TEAM = 2
MIN_GAMES = 5
MINUTES_KEEP = (50, 60, 70, 80, 90, 100)   # choices for Settings.minutes_keep, in percent
USUAL_HALF_LIFE = 10    # games, for how much of the team is usually missing
TRIM = 0.95             # pickups land a little under minutes x rate, so take a bit off
POSITION_CAUTION = 60   # games before position numbers are half trusted
OUT = {"OUT", "INJURY_RESERVE", "SUSPENSION"}


@dataclass(frozen=True)
class Settings:
    minutes_keep: int = 70         # each older game counts this % as much as the next one
    rate_minutes: float = 200      # minutes of last season's scoring rate mixed into this one's
    star_strength: float = 0.70    # share of a missing star's output teammates pick up
    same_position: float = 0.60    # extra for teammates at the star's position
    team_strength: float = 0.80    # the same idea for the rest of the rotation
    position_strength: float = 0.70   # how much points allowed to the position count
    overall_strength: float = 1.00    # how much overall defensive rating counts
    hot_cold: float = 0.15
    lowest: float = 0.70           # safety limits on the "who's out" effect
    highest: float = 1.50


@dataclass(frozen=True)
class LastSeason:
    """Fantasy points per minute last season, for players with enough games."""
    rates: dict[int, float] = field(default_factory=dict)
    typical: float | None = None   # for everyone else; None = this season's league rate


@dataclass(frozen=True)
class Absence:
    id: int
    share: float   # of the rotation's usual fantasy points
    star: bool
    pos: int


def missing(absences: list[Absence], pos: int, skip: int) -> tuple[float, float, float]:
    """Share missing from: stars, stars at this position, everyone else in the rotation."""
    others = [a for a in absences if a.id != skip]
    return (sum(a.share for a in others if a.star),
            sum(a.share for a in others if a.star and a.pos == pos),
            sum(a.share for a in others if not a.star))


def fading(values: list[float], keep: float) -> float:
    """Average where each older game counts `keep` times as much as the next one."""
    w = keep ** np.arange(len(values))[::-1]
    return float(w @ np.asarray(values, dtype=float) / w.sum())


class Tracker:
    """What was known after the games added so far. Add days in order."""

    def __init__(self, last: LastSeason = LastSeason()) -> None:
        self.last = last
        self.total = [0.0, 0.0]   # fantasy points and minutes, league-wide
        self.games: dict[int, list[dict]] = defaultdict(list)   # player -> their games
        self.team: dict[int, int] = {}
        self.pos: dict[int, int] = {}
        self.allowed = defaultdict(lambda: [0.0, 0])    # (team, position) -> fpts, games
        self.defense = defaultdict(lambda: [0.0, 0.0])  # team -> points, possessions

    def rosters(self, team_of: dict[int, int] | None = None) -> dict[int, list[Absence]]:
        """Each team's rotation, as what would be lost if that player sat out."""
        teams: dict[int, list] = defaultdict(list)
        for pid, team in (self.team if team_of is None else team_of).items():
            games = self.games.get(pid, [])
            if team and len(games) >= MIN_GAMES:
                minutes = sum(g["min"] for g in games) / len(games)
                if minutes >= ROTATION_MINUTES:
                    teams[team].append((sum(g["fp"] for g in games) / len(games), minutes, pid))
        out = {}
        for team, rotation in teams.items():
            rotation.sort(reverse=True)
            total = sum(max(fp, 0) for fp, _, _ in rotation)
            stars = [p for _, m, p in rotation if m >= STAR_MINUTES][:STARS_PER_TEAM]
            out[team] = [Absence(p, max(fp, 0) / total if total else 0.0, p in stars, self.pos[p])
                         for fp, _, p in rotation]
        return out

    def league_average(self) -> tuple[dict[int, float], float]:
        """Fantasy points allowed per game by position, and points per possession."""
        fpts, games = defaultdict(float), defaultdict(int)
        for (_, pos), (f, n) in self.allowed.items():
            fpts[pos] += f
            games[pos] += n
        points, poss = (sum(d[i] for d in self.defense.values()) for i in (0, 1))
        return {p: fpts[p] / games[p] for p in fpts}, points / poss if poss else 0.0

    def ingredients(self, pid: int, pos: int, opp: int, absences: list[Absence],
                    league: tuple[dict[int, float], float]) -> dict | None:
        games = self.games.get(pid)
        if not games:
            return None
        minutes, points = [g["min"] for g in games], [g["fp"] for g in games]
        row = {"gp": len(games), "mpg": sum(minutes) / len(games), "sum_fp": sum(points),
               "sum_min": sum(minutes), "season": sum(points) / len(games),
               "l7": sum(points[-7:]) / len(points[-7:])}
        for keep in MINUTES_KEEP:
            row[f"min_{keep}"] = fading(minutes, keep / 100)
        typical = self.last.typical
        if typical is None:
            typical = self.total[0] / self.total[1] if self.total[1] else 0.0
        row["last_rate"] = self.last.rates.get(pid, typical)
        row["has_last"] = pid in self.last.rates
        row["star_now"], row["same_now"], row["rest_now"] = missing(absences, pos, pid)
        for i, kind in enumerate(("star", "same", "rest")):
            row[f"{kind}_usual"] = fading([g["missing"][i] for g in games],
                                          0.5 ** (1 / USUAL_HALF_LIFE))
        by_pos, per_poss = league
        fpts, n = self.allowed.get((opp, pos), (0.0, 0))
        row["pos_raw"] = fpts / n / by_pos[pos] if n and by_pos.get(pos, 0) > 0 else 1.0
        row["pos_games"] = n
        points, poss = self.defense.get(opp, (0.0, 0.0))
        row["overall_def"] = points / poss / per_poss if poss > 0 and per_poss > 0 else 1.0
        row["def_rating"], row["league_rating"] = row["overall_def"] * per_poss * 100, per_poss * 100
        return row

    def add_day(self, day: pd.DataFrame) -> None:
        rosters, new = self.rosters(), []
        for (_, team), rows in day.groupby(["gid", "team"]):
            played = set(rows["id"])
            absent = [a for a in rosters.get(team, []) if a.id not in played]
            new += [(r, missing(absent, r.pos, r.id)) for r in rows.itertuples()]
        for r, gone in new:
            self.games[r.id].append({"fp": r.fp, "min": r.min, "missing": gone,
                                     "date": r.date, "opp": r.opp})
            self.team[r.id], self.pos[r.id] = r.team, r.pos
            self.total[0] += r.fp
            self.total[1] += r.min
        for (_, opp), rows in day.groupby(["gid", "opp"]):
            self.defense[opp][0] += rows["pts"].sum()
            self.defense[opp][1] += rows["poss"].sum()
            by_pos = rows.groupby("pos")["fp"].sum()
            for pos in range(1, 6):
                self.allowed[opp, pos][0] += float(by_pos.get(pos, 0.0))
                self.allowed[opp, pos][1] += 1


def track(logs: pd.DataFrame, before_period: int, last: LastSeason = LastSeason()) -> Tracker:
    """Everything known before the given ESPN day."""
    tracker = Tracker(last)
    for _, day in logs[logs["period"] < before_period].groupby("period"):
        tracker.add_day(day)
    return tracker


def slate(tracker: Tracker, players: pd.DataFrame, games: pd.DataFrame,
          ) -> tuple[pd.DataFrame, dict[int, list[Absence]]]:
    """Ingredients for everyone available on one day, and who is out on each team."""
    out_ids = set(players.loc[players["injury"].isin(OUT), "id"])
    rosters = tracker.rosters(dict(zip(players["id"], players["team"])))
    opponent = dict(zip(games["home"], games["away"])) | dict(zip(games["away"], games["home"]))
    absent = {t: [a for a in rosters.get(t, []) if a.id in out_ids] for t in opponent}
    league, home, rows = tracker.league_average(), set(games["home"]), []
    for p in players[players["team"].isin(opponent)].to_dict("records"):
        if p["id"] in out_ids:
            continue
        opp = opponent[p["team"]]
        found = tracker.ingredients(p["id"], p["pos"], opp, absent[p["team"]], league)
        if found:
            rows.append({**p, "opp": opp, "at_home": p["team"] in home, **found})
    return pd.DataFrame(rows), absent


def project(rows: pd.DataFrame, s: Settings = Settings()) -> pd.DataFrame:
    """Add each step of the formula and the final projection."""
    f = rows.copy()
    f["minutes"] = f[f"min_{s.minutes_keep}"]
    f["rate"] = ((f["sum_fp"] + s.rate_minutes * f["last_rate"])
                 / (f["sum_min"] + s.rate_minutes))
    f["baseline"] = f["minutes"] * f["rate"] * TRIM

    # Missing now, compared with what's been usual lately.
    star, same, rest = (f[f"{k}_now"] - f[f"{k}_usual"] for k in ("star", "same", "rest"))
    f["star_change"] = 1 + s.star_strength * star + s.same_position * same
    f["team_change"] = 1 + s.team_strength * rest
    f["whos_out"] = (f["star_change"] + f["team_change"] - 1).clip(s.lowest, s.highest)

    trust = f["pos_games"] / (f["pos_games"] + POSITION_CAUTION)
    f["position_def"] = 1 + s.position_strength * (f["pos_raw"] - 1) * trust
    f["rating_def"] = 1 + s.overall_strength * (f["overall_def"] - 1)
    f["defense"] = f["position_def"] + f["rating_def"] - 1
    f["with_out"] = f["baseline"] * f["whos_out"]
    f["projection"] = f["baseline"] * (f["whos_out"] + f["defense"] - 1)

    usable = f["season"] > 0
    f["trend"] = (f["l7"] / f["season"].where(usable, 1) - 1).where(usable, 0.0)
    f["tag"] = np.select([f["trend"] >= s.hot_cold - 1e-9, f["trend"] <= -s.hot_cold + 1e-9],
                         ["Hot", "Cold"], "Steady")
    return f


def matchup(tracker: Tracker, players: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Ingredients for every game in the schedule given: one row per player per game.

    Later games assume today's injury list still holds.
    """
    days = []
    for (date, _), day in games.groupby(["date", "period"]):
        rows, _ = slate(tracker, players, day)
        days.append(rows.assign(date=date))
    return pd.concat(days, ignore_index=True) if days else pd.DataFrame()
