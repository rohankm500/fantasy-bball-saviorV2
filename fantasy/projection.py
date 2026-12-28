"""The projection formulas. No web calls and no page code in here.

Learned formula: each of the TERMS times a weight, added up. The weights were learned from past
seasons by tests/formula_model/train.py and are saved in learned_formula.json.

Original formula: Projection = Baseline x Who's out x Defense

Tracker reads past games and measures the ingredients. project() combines them, so trying
another formula never needs the games to be read again.
"""
from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .injuries import COUNTS_AS_OUT, chance

ROTATION_MINUTES = 15   # a teammate's absence only matters if they play this much
STAR_MINUTES = 28
STARS_PER_TEAM = 2
MIN_GAMES = 5
WINDOWS = {"season": 0, "l15": 15, "l7": 7}   # 0 = every game
RECENT_HALF_LIFE = 2     # in recent minutes, a game counts half as much as one 2 games later
LAST_SEASON_GAMES = 15   # last season only counts if they played this much
LAST_SEASON_MINUTES = 300   # and then it counts like this many minutes of this season
NEW_PLAYER_MINUTES = 100    # without a last season, ease toward the league average instead
OPPONENT_CAUTION = 15    # games before an opponent's points allowed are half trusted
TYPICAL_RECENT = 0.30     # share of recent minutes in a player's typical game (see typical)
EARLY_DAYS = 14          # days into a season before "hardly played" means something
# Coming back from a long injury with under MIN_GAMES this season. tests/trade_model/comebacks.py
# measured these from players who came back in past seasons.
LAST_SEASON_WORTH = 5    # last season's average counts as this many of this season's games
COMEBACK_GAME = 0.91     # how much of that they give in the games they play
COMEBACK = 0.64          # and per team game, because they also miss more
LONG_OUT = 1 / 3         # someone hurt who has played less of the season than this is still judged
#                          partly by last season, when it comes to how they look to other managers
LATELY = 7               # games in a hot or cold streak
STREAK = 0.15            # how far from their average those games have to be
STEADY_MINUTES = 3.0     # a streak without a bigger change in minutes than this probably won't last
AWAY_DAYS = 8            # returning: last played this long before the team's latest game
TRADE = json.loads((Path(__file__).parent / "trade_formula.json").read_text())
LEARNED = json.loads((Path(__file__).parent / "learned_formula.json").read_text())
TERMS = {                # what the learned formula may use; terms() works them out
    "season_minutes": "Points per minute × season minutes",
    "recent_minutes": "Points per minute × recent minutes",
    "last_15": "Average of last 15 games",
    "last_7": "Average of last 7 games",
    "star_out": "A star teammate is newly out",
    "star_out_same_position": "Extra if that star plays the same position",
    "others_out": "Other rotation teammates newly out",
    "opponent": "Fantasy points the opponent allows",
    "home": "Playing at home",
    "returning": "First game after time off",
    "new_starter": "Started last game, more than usual",
}


TRADE_TERMS = {          # what a trade formula may use; Tracker.trade_terms() works them out
    "season_minutes": "Points per minute × season minutes",
    "recent_minutes": "Points per minute × recent minutes",
    "season_average": "Season average",
    "last_15": "Average of last 15 games",
    "last_season": "Last season's average",
    "games_missed": "Points lost to the share of games missed",
}


@dataclass(frozen=True)
class Settings:
    learned: bool = False          # use the learned formula; only hot_cold below still matters
    w_season: float = 0.50
    w_l15: float = 0.30
    w_l7: float = 0.20
    star_strength: float = 0.60    # share of a missing star's output teammates pick up
    same_position: float = 0.25    # extra for teammates at the star's position
    team_strength: float = 0.40    # the same idea for the rest of the rotation
    position_share: float = 0.60   # of defense; the rest is overall defensive rating
    position_caution: float = 60   # games before position numbers are half trusted
    hot_cold: float = 0.15
    lowest: float = 0.85           # limits on the "who's out" effect
    highest: float = 1.25

    @property
    def weights(self) -> dict[str, float]:
        """Baseline weights, rescaled to add up to 1."""
        raw = {"season": self.w_season, "l15": self.w_l15, "l7": self.w_l7}
        total = sum(raw.values())
        return {k: v / total for k, v in raw.items()} if total else {
            "season": 1.0, "l15": 0.0, "l7": 0.0}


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


class Tracker:
    """What was known after the games added so far. Add days in order."""

    def __init__(self, last_season: dict[int, tuple] | None = None) -> None:
        self.last_season = last_season or {}   # player -> games, minutes, fantasy points
        self.days = 0                          # with games, so far
        self.total = [0.0, 0.0]                # league fantasy points and minutes
        self.team_games: dict[int, int] = defaultdict(int)
        self.last_day: dict[int, object] = {}  # team -> date of its latest game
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
                    league: tuple[dict[int, float], float], team: int | None = None,
                    ) -> dict | None:
        games = self.games.get(pid)
        if not games:
            return None
        row = {"gp": len(games), "mpg": sum(g["min"] for g in games) / len(games)}
        row["star_now"], row["same_now"], row["rest_now"] = missing(absences, pos, pid)
        for name, size in WINDOWS.items():
            part = games[-size:]
            row[name] = sum(g["fp"] for g in part) / len(part)
            for i, kind in enumerate(("star", "same", "rest")):
                row[f"{kind}_{name}"] = sum(g["missing"][i] for g in part) / len(part)
        by_pos, per_poss = league
        fpts, n = self.allowed.get((opp, pos), (0.0, 0))
        row["pos_raw"] = fpts / n / by_pos[pos] if n and by_pos.get(pos, 0) > 0 else 1.0
        row["pos_games"] = n
        points, poss = self.defense.get(opp, (0.0, 0.0))
        row["overall_def"] = points / poss / per_poss if poss > 0 and per_poss > 0 else 1.0
        row["def_rating"], row["league_rating"] = row["overall_def"] * per_poss * 100, per_poss * 100

        row["rate"] = self.rate(pid)
        row["recent_min"] = self.recent_minutes(games)
        allowed = sum(self.allowed.get((opp, p), (0.0, 0))[0] for p in by_pos)
        usual = sum(by_pos.values())
        row["opp_fpts"] = (1 + (allowed / n / usual - 1) * n / (n + OPPONENT_CAUTION)
                           if n and usual > 0 else 1.0)
        latest = self.last_day.get(self.team[pid] if team is None else team, games[-1]["date"])
        row["returning"] = float((latest - games[-1]["date"]).days >= AWAY_DAYS)
        row["new_starter"] = games[-1]["start"] - sum(g["start"] for g in games) / len(games)
        return row

    def typical(self, pid: int, hurt: bool = False) -> float:
        """A normal game from here on, against an average team. In past seasons this was closer
        to a player's rest-of-season average than their season average was. Early on, last season
        stands in. Players who've been hurt nearly all season are marked down from that. A healthy
        player who still hasn't played much just isn't in the rotation."""
        games = self.games.get(pid, [])
        if len(games) >= MIN_GAMES:
            season = sum(g["min"] for g in games) / len(games)
            minutes = (1 - TYPICAL_RECENT) * season + TYPICAL_RECENT * self.recent_minutes(games)
            return self.rate(pid) * minutes
        if hurt and (comeback := self.comeback(pid)) is not None:
            return COMEBACK_GAME * comeback
        gp, _, points = self.last_season.get(pid, (0, 0, 0))
        if gp >= LAST_SEASON_GAMES and self.days < EARLY_DAYS:
            return points / gp
        return sum(g["fp"] for g in games) / len(games) if games else 0.0

    def comeback(self, pid: int) -> float | None:
        """Last season's average mixed with this season's few games, before it's marked down. None
        if they've played enough this season to go by that, or not enough last season."""
        games = self.games.get(pid, [])
        return None if len(games) >= MIN_GAMES else self.mixed(pid)

    def mixed(self, pid: int) -> float | None:
        """This season's games and last season's average together. None without a last season."""
        games = self.games.get(pid, [])
        gp, _, points = self.last_season.get(pid, (0, 0, 0))
        if gp < LAST_SEASON_GAMES:
            return None
        return ((LAST_SEASON_WORTH * points / gp + sum(g["fp"] for g in games))
                / (LAST_SEASON_WORTH + len(games)))

    def trade_points(self, pid: int, hurt: bool = False) -> float:
        """What a player should give you per team game for the rest of the season. It's lower than
        a typical game, because everyone misses some."""
        if hurt and (comeback := self.comeback(pid)) is not None:
            return COMEBACK * comeback
        if len(self.games.get(pid, [])) < MIN_GAMES:
            return self.typical(pid, hurt) * TRADE["usual"]
        found = self.trade_terms(pid)
        return max(0.0, sum(w * found[k] for k, w in TRADE["players"].items()))

    def looks_like(self, pid: int, hurt: bool = False, streak_counts: float = 0.0) -> float:
        """What other managers expect in a game they play: the season average, moved a little by a
        streak that probably won't last. Someone who's been hurt most of the season is judged
        partly by last season, less what players coming back usually lose."""
        games = self.games.get(pid, [])
        if (hurt and (len(games) < MIN_GAMES or self.share_played(pid) < LONG_OUT)
                and (mixed := self.mixed(pid)) is not None):
            return COMEBACK_GAME * mixed
        if len(games) < MIN_GAMES:
            return self.typical(pid, hurt)
        return self.average(pid) * (1 + streak_counts * self.streak(pid))

    def average(self, pid: int) -> float:
        games = self.games.get(pid, [])
        return self.so_far(pid) / len(games) if games else 0.0

    def so_far(self, pid: int) -> float:
        """Every fantasy point they've scored this season."""
        return sum(g["fp"] for g in self.games.get(pid, []))

    def share_played(self, pid: int) -> float:
        """The share of their team's games they've played."""
        if not self.days:
            return 1.0
        games = len(self.games.get(pid, []))
        return games / max(games, self.team_games[self.team[pid]]) if games else 0.0

    def days_out(self, pid: int, today: dt.date) -> int:
        """Days since they last played. A big number if they haven't played this season."""
        games = self.games.get(pid, [])
        return (today - games[-1]["date"]).days if games else 999

    def streak(self, pid: int) -> float:
        """How far above or below their average they've been lately, as a share of it. 0 unless
        it's a real streak in about the same minutes, which is the kind that usually fades."""
        games = self.games.get(pid, [])
        average = self.average(pid)
        if len(games) < 2 * LATELY or average <= 0:
            return 0.0
        last = games[-LATELY:]
        change = sum(g["fp"] for g in last) / LATELY / average - 1
        minutes = sum(g["min"] for g in last) / LATELY - sum(g["min"] for g in games) / len(games)
        if abs(change) < STREAK or minutes * (1 if change > 0 else -1) >= STEADY_MINUTES:
            return 0.0
        return change

    def trade_terms(self, pid: int) -> dict[str, float]:
        """What a trade formula can use to guess a player's rest of the season, all in points."""
        games, rate = self.games[pid], self.rate(pid)
        average = sum(g["fp"] for g in games) / len(games)
        season = rate * sum(g["min"] for g in games) / len(games)
        gp, _, points = self.last_season.get(pid, (0, 0, 0))
        played = len(games) / max(len(games), self.team_games[self.team[pid]])
        last = games[-15:]
        return {"season_minutes": season, "recent_minutes": rate * self.recent_minutes(games),
                "season_average": average, "last_15": sum(g["fp"] for g in last) / len(last),
                "last_season": points / gp if gp >= LAST_SEASON_GAMES else season,
                "games_missed": season * (1 - played)}

    @staticmethod
    def recent_minutes(games: list[dict]) -> float:
        ages = 0.5 ** (np.arange(len(games))[::-1] / RECENT_HALF_LIFE)
        return float(ages @ [g["min"] for g in games] / ages.sum())

    def rate(self, pid: int) -> float:
        """Fantasy points per minute, steadied by last season or the league average."""
        games = self.games[pid]
        points, minutes = sum(g["fp"] for g in games), sum(g["min"] for g in games)
        gp, last_minutes, last_points = self.last_season.get(pid, (0, 0, 0))
        if gp >= LAST_SEASON_GAMES and last_minutes > 0:
            usual, weight = last_points / last_minutes, LAST_SEASON_MINUTES
        else:
            usual, weight = self.total[0] / self.total[1], NEW_PLAYER_MINUTES
        return (points + weight * usual) / (minutes + weight)

    def add_day(self, day: pd.DataFrame) -> None:
        self.days += 1
        for team in day["team"].unique():
            self.team_games[team] += 1
        rosters, new = self.rosters(), []
        for (_, team), rows in day.groupby(["gid", "team"]):
            played = set(rows["id"])
            absent = [a for a in rosters.get(team, []) if a.id not in played]
            new += [(r, missing(absent, r.pos, r.id)) for r in rows.itertuples()]
        for r, gone in new:
            self.games[r.id].append({"fp": r.fp, "min": r.min, "missing": gone,
                                     "date": r.date, "opp": r.opp, "start": r.start})
            self.team[r.id], self.pos[r.id] = r.team, r.pos
            self.last_day[r.team] = r.date
            self.total[0] += r.fp
            self.total[1] += r.min
        for (_, opp), rows in day.groupby(["gid", "opp"]):
            self.defense[opp][0] += rows["pts"].sum()
            self.defense[opp][1] += rows["poss"].sum()
            by_pos = rows.groupby("pos")["fp"].sum()
            for pos in range(1, 6):
                self.allowed[opp, pos][0] += float(by_pos.get(pos, 0.0))
                self.allowed[opp, pos][1] += 1


def track(logs: pd.DataFrame, before_period: int,
          last_season: dict[int, tuple] | None = None) -> Tracker:
    """Everything known before the given ESPN day."""
    tracker = Tracker(last_season)
    for _, day in logs[logs["period"] < before_period].groupby("period"):
        tracker.add_day(day)
    return tracker


def slate(tracker: Tracker, players: pd.DataFrame, games: pd.DataFrame,
          today: dt.date | None = None) -> tuple[pd.DataFrame, dict[int, list[Absence]]]:
    """Ingredients for everyone who might play on one day, and who is out on each team."""
    date = games["date"].iloc[0]
    chances = {p["id"]: chance(p["injury"], p.get("word", ""), p.get("returns"), date,
                               today or date) for p in players.to_dict("records")}
    out_ids = {pid for pid, c in chances.items() if c < COUNTS_AS_OUT}
    rosters = tracker.rosters(dict(zip(players["id"], players["team"])))
    opponent = dict(zip(games["home"], games["away"])) | dict(zip(games["away"], games["home"]))
    absent = {t: [a for a in rosters.get(t, []) if a.id in out_ids] for t in opponent}
    league, home, rows = tracker.league_average(), set(games["home"]), []
    for p in players[players["team"].isin(opponent)].to_dict("records"):
        if not chances[p["id"]]:
            continue
        opp = opponent[p["team"]]
        found = tracker.ingredients(p["id"], p["pos"], opp, absent[p["team"]], league,
                                    p["team"])
        if found:
            rows.append({**p, "opp": opp, "home": p["team"] in home,
                         "chance": chances[p["id"]], **found})
    return pd.DataFrame(rows), absent


def upcoming(tracker: Tracker, players: pd.DataFrame, games: pd.DataFrame,
             s: Settings = Settings(), today: dt.date | None = None) -> pd.DataFrame:
    """A projection for each player in each of the games, in date order. Injured players come
    back when ESPN expects them to."""
    today = today or games["date"].min()
    days = []
    for date, day in games.groupby("date"):
        rows, _ = slate(tracker, players, day, today)
        if not rows.empty:
            days.append(rows[rows["gp"] >= MIN_GAMES].assign(date=date))
    if not days or not sum(map(len, days)):
        return pd.DataFrame()
    f = pd.concat(days, ignore_index=True)
    f.loc[f.duplicated("id"), "returning"] = 0.0   # only the first game back is a comeback
    return project(f, s)


def terms(f: pd.DataFrame) -> pd.DataFrame:
    """The learned formula's ingredients, all in fantasy points, so any scoring rules work."""
    usual = f["rate"] * (f["recent_min"] + f["mpg"]) / 2
    return pd.DataFrame({
        "season_minutes": f["rate"] * f["mpg"],
        "recent_minutes": f["rate"] * f["recent_min"],
        "last_15": f["l15"],
        "last_7": f["l7"],
        "star_out": usual * (f["star_now"] - f["star_l15"]),
        "star_out_same_position": usual * (f["same_now"] - f["same_l15"]),
        "others_out": usual * (f["rest_now"] - f["rest_l15"]),
        "opponent": usual * (f["opp_fpts"] - 1),
        "home": usual * f["home"].astype(float),
        "returning": usual * f["returning"],
        "new_starter": usual * f["new_starter"],
    })[list(TERMS)]


def _learned(f: pd.DataFrame, weights: dict[str, float]) -> pd.DataFrame:
    """The same steps as the original formula, so the page can show either one."""
    t = terms(f)
    part = pd.DataFrame({k: weights.get(k, 0.0) * t[k] for k in t})
    f["from_minutes"] = part["season_minutes"] + part["recent_minutes"]
    f["from_form"] = part["last_15"] + part["last_7"]
    f["from_starting"] = part["new_starter"]
    f["baseline"] = f["from_minutes"] + f["from_form"] + f["from_starting"]
    f["with_out"] = f["baseline"] + part[["star_out", "star_out_same_position",
                                          "others_out"]].sum(axis=1)
    f["with_opponent"] = f["with_out"] + part["opponent"]
    f["from_home"], f["from_returning"] = part["home"], part["returning"]
    f["projection"] = f["with_opponent"] + f["from_home"] + f["from_returning"]
    usable = f["baseline"] > 0
    base = f["baseline"].where(usable, 1)
    f["whos_out"] = (f["with_out"] / base).where(usable, 1.0)
    f["defense"] = (1 + part["opponent"] / base).where(usable, 1.0)
    return f


def project(rows: pd.DataFrame, s: Settings = Settings()) -> pd.DataFrame:
    """Add each step of the formula, the projection if they play, and what to expect once the
    chance they sit out is counted."""
    f = rows.copy()
    f = _learned(f, LEARNED["weights"]) if s.learned else _original(f, s)
    f["expected"] = f["projection"] * (f["chance"] if "chance" in f else 1.0)
    usable = f["season"] > 0
    f["trend"] = (f["l7"] / f["season"].where(usable, 1) - 1).where(usable, 0.0)
    f["tag"] = np.select([f["trend"] >= s.hot_cold - 1e-9, f["trend"] <= -s.hot_cold + 1e-9],
                         ["Hot", "Cold"], "Steady")
    return f


def _original(f: pd.DataFrame, s: Settings) -> pd.DataFrame:
    w = s.weights

    def change(kind: str) -> pd.Series:
        """Missing now, compared with the games the baseline is built from."""
        return f[f"{kind}_now"] - sum(w[k] * f[f"{kind}_{k}"] for k in WINDOWS)

    f["baseline"] = sum(w[k] * f[k] for k in WINDOWS)
    f["star_boost"] = 1 + s.star_strength * (change("star") + s.same_position * change("same"))
    f["team_factor"] = 1 + s.team_strength * change("rest")
    f["whos_out"] = (f["star_boost"] * f["team_factor"]).clip(s.lowest, s.highest)

    trust = f["pos_games"] / (f["pos_games"] + s.position_caution).clip(lower=1)
    f["position_def"] = 1 + (f["pos_raw"] - 1) * trust
    f["defense"] = (s.position_share * f["position_def"]
                    + (1 - s.position_share) * f["overall_def"])
    f["with_out"] = f["baseline"] * f["whos_out"]
    f["projection"] = f["with_out"] * f["defense"]
    return f
