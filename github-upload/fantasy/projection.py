"""The projection formula. No Streamlit and no web calls in here.

Two steps, so sliders stay instant:
  1. SeasonState replays games in order and measures raw ingredients ("features").
  2. project() turns features into projections using adjustable Settings.

Projection = Baseline x Star boost x Team strength x Defense
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import pandas as pd

ROTATION_MINUTES = 15
STAR_MINUTES = 28
STARS_PER_TEAM = 2
MIN_GAMES = 5
WINDOWS = {"season": None, "l15": 15, "l7": 7}


@dataclass(frozen=True)
class Settings:
    w_season: float = 0.50
    w_l15: float = 0.30
    w_l7: float = 0.20
    star_strength: float = 0.60
    same_pos_bonus: float = 0.25
    team_strength: float = 0.40
    position_share: float = 0.60   # the rest is overall defensive rating
    position_pull: float = 60      # games; higher trusts position numbers less
    hot_cold: float = 0.15
    context_min: float = 0.85
    context_max: float = 1.25

    @property
    def weights(self) -> dict[str, float]:
        """Baseline weights, rescaled so they always add up to 100%."""
        raw = {"season": self.w_season, "l15": self.w_l15, "l7": self.w_l7}
        total = sum(raw.values())
        return {k: v / total for k, v in raw.items()} if total else {
            "season": 1.0, "l15": 0.0, "l7": 0.0}


@dataclass
class Absence:
    id: int
    share: float   # of the team's rotation fantasy points
    star: bool
    pos: int


class SeasonState:
    """What was known before a given day. Add days in order with absorb()."""

    def __init__(self) -> None:
        self.history: dict[int, list[dict]] = defaultdict(list)
        self.last_team: dict[int, int] = {}
        self.pos: dict[int, int] = {}
        self.allowed = defaultdict(lambda: [0.0, 0])    # (team, pos) -> fpts, games
        self.rating = defaultdict(lambda: [0.0, 0.0])   # team -> points, possessions

    def rosters(self, team_of: dict[int, int] | None = None) -> dict[int, dict]:
        """Rotation players per team: {team: {id: (avg fpts, avg minutes)}}."""
        team_of = self.last_team if team_of is None else team_of
        out: dict[int, dict] = defaultdict(dict)
        for pid, games in self.history.items():
            if len(games) < MIN_GAMES or not team_of.get(pid):
                continue
            minutes = sum(g["min"] for g in games) / len(games)
            if minutes >= ROTATION_MINUTES:
                out[team_of[pid]][pid] = (sum(g["fp"] for g in games) / len(games), minutes)
        return out

    def absences(self, roster: dict, is_out) -> list[Absence]:
        total = sum(fp for fp, _ in roster.values())
        if total <= 0:
            return []
        eligible = [p for p in roster if roster[p][1] >= STAR_MINUTES]
        stars = set(sorted(eligible, key=lambda p: -roster[p][0])[:STARS_PER_TEAM])
        return [Absence(p, roster[p][0] / total, p in stars, self.pos[p])
                for p in roster if is_out(p)]

    @staticmethod
    def missing(absences: list[Absence], pos: int, skip: int | None = None) -> np.ndarray:
        """[star share, star share at this position, other rotation share]"""
        stars = [a for a in absences if a.star and a.id != skip]
        return np.array([sum(a.share for a in stars),
                         sum(a.share for a in stars if a.pos == pos),
                         sum(a.share for a in absences if not a.star and a.id != skip)],
                        dtype=float)

    def league_defense(self) -> tuple[dict[int, float], float]:
        """League averages: fpts allowed per game by position, points per possession."""
        fpts, games = defaultdict(float), defaultdict(int)
        for (_, pos), (f, n) in self.allowed.items():
            fpts[pos] += f
            games[pos] += n
        points = sum(v[0] for v in self.rating.values())
        poss = sum(v[1] for v in self.rating.values())
        return {p: fpts[p] / games[p] for p in fpts if games[p]}, points / poss if poss else 0.0

    def features(self, pid: int, pos: int, opp: int, absences: list[Absence],
                 league: tuple[dict, float]) -> dict | None:
        games = self.history.get(pid)
        if not games:
            return None
        fp = np.array([g["fp"] for g in games], dtype=float)
        miss = np.array([g["missing"] for g in games], dtype=float)
        now = self.missing(absences, pos, skip=pid)
        row = {"gp": len(games), "mpg": float(np.mean([g["min"] for g in games])),
               "star_now": now[0], "same_now": now[1], "rest_now": now[2]}
        for name, size in WINDOWS.items():
            part = slice(None) if size is None else slice(-size, None)
            row[name] = float(fp[part].mean())
            star, same, rest = miss[part].mean(axis=0)
            row |= {f"star_{name}": star, f"same_{name}": same, f"rest_{name}": rest}

        by_pos, league_ppp = league
        f, n = self.allowed.get((opp, pos), (0.0, 0))
        row["pos_raw"] = f / n / by_pos[pos] if n and by_pos.get(pos) else 1.0
        row["pos_games"] = n
        pts, poss = self.rating.get(opp, (0.0, 0.0))
        row["overall_def"] = pts / poss / league_ppp if poss and league_ppp else 1.0
        row["def_rating"] = 100 * pts / poss if poss else np.nan
        row["league_rating"] = 100 * league_ppp
        return row

    def absorb(self, day: pd.DataFrame, rosters: dict | None = None) -> None:
        """Add one day's finished games."""
        rosters = self.rosters() if rosters is None else rosters
        added = []
        for (_, team), rows in day.groupby(["gid", "team"]):
            played = set(rows["id"])
            absent = self.absences(rosters.get(team, {}), lambda p: p not in played)
            added += [(r, self.missing(absent, r.pos)) for r in rows.itertuples()]
        for r, missing in added:
            self.history[r.id].append(
                {"fp": r.fp, "min": r.min, "missing": missing, "date": r.date, "opp": r.opp})
            self.last_team[r.id] = r.team
            self.pos[r.id] = r.pos
        for (_, defender), rows in day.groupby(["gid", "opp"]):
            self.rating[defender][0] += rows["pts"].sum()
            self.rating[defender][1] += rows["poss"].sum()
            by_pos = rows.groupby("pos")["fp"].sum()
            for pos in range(1, 6):
                self.allowed[defender, pos][0] += float(by_pos.get(pos, 0.0))
                self.allowed[defender, pos][1] += 1


def build_state(logs: pd.DataFrame, before_period: int) -> SeasonState:
    """Season state using only games played before the given ESPN day."""
    state = SeasonState()
    for _, day in logs[logs["period"] < before_period].groupby("period"):
        state.absorb(day)
    return state


def project(features: pd.DataFrame, s: Settings = Settings()) -> pd.DataFrame:
    """Add every step of the formula, plus the final projection."""
    f = features.copy()
    w = s.weights

    def usual(kind: str) -> pd.Series:
        return sum(w[k] * f[f"{kind}_{k}"] for k in WINDOWS)

    f["baseline"] = sum(w[k] * f[k] for k in WINDOWS)
    f["star_gap"] = (f["star_now"] - usual("star")
                     + s.same_pos_bonus * (f["same_now"] - usual("same")))
    f["rest_gap"] = f["rest_now"] - usual("rest")
    f["star_boost"] = 1 + s.star_strength * f["star_gap"]
    f["team_factor"] = 1 + s.team_strength * f["rest_gap"]
    uncapped = f["star_boost"] * f["team_factor"]
    f["context"] = uncapped.clip(s.context_min, s.context_max)
    f["capped"] = (uncapped - f["context"]).abs() > 1e-9

    trust = f["pos_games"] / (f["pos_games"] + s.position_pull).clip(lower=1e-9)
    f["position_def"] = 1 + (f["pos_raw"] - 1) * trust
    f["defense"] = (s.position_share * f["position_def"]
                    + (1 - s.position_share) * f["overall_def"])
    f["projection"] = f["baseline"] * f["context"] * f["defense"]

    trend = np.where(f["season"] > 0, f["l7"] / f["season"].where(f["season"] > 0, 1) - 1, 0.0)
    f["trend"] = trend
    # the tiny allowance keeps exactly +/-15% on the hot/cold side despite float rounding
    f["tag"] = np.select([trend >= s.hot_cold - 1e-9, trend <= -s.hot_cold + 1e-9],
                         ["Hot", "Cold"], "Steady")
    return f


OUT_STATUSES = {"OUT", "INJURY_RESERVE", "SUSPENSION"}


def slate(state: SeasonState, players: pd.DataFrame, games: pd.DataFrame,
          day_to_day_out: bool = False) -> tuple[pd.DataFrame, dict[int, list[Absence]]]:
    """Features for everyone playing on one day, and who is out on each team."""
    out_statuses = OUT_STATUSES | ({"DAY_TO_DAY"} if day_to_day_out else set())
    out_ids = set(players.loc[players["injury"].isin(out_statuses), "id"])
    rosters = state.rosters(dict(zip(players["id"], players["team"])))
    opponent = {**dict(zip(games["home"], games["away"])),
                **dict(zip(games["away"], games["home"]))}
    home = set(games["home"])
    absent = {t: state.absences(rosters.get(t, {}), out_ids.__contains__) for t in opponent}
    league = state.league_defense()
    rows = []
    for p in players[players["team"].isin(opponent)].itertuples():
        if p.id in out_ids:
            continue
        opp = opponent[p.team]
        feats = state.features(p.id, p.pos, opp, absent[p.team], league)
        if feats:
            rows.append({"id": p.id, "name": p.name, "pos": p.pos, "eligible": p.eligible,
                         "team": p.team, "opp": opp, "at_home": p.team in home,
                         "injury": p.injury, "rostered": p.rostered,
                         "league_status": p.league_status, **feats})
    return pd.DataFrame(rows), absent
