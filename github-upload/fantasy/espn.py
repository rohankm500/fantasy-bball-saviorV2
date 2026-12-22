"""Everything that talks to ESPN lives here, so a feed change only breaks one file.

These are the same unofficial feeds ESPN's fantasy site uses.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

import pandas as pd
import requests

BASE = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/{season}"
DEFAULT_POINTS_LEAGUE = "/segments/0/leaguedefaults/2"
EASTERN = ZoneInfo("America/New_York")
TIMEOUT = 30
GAME_LENGTH_SECONDS = 4 * 3600  # a game's stats are only used once it is surely over

POSITIONS = {1: "PG", 2: "SG", 3: "SF", 4: "PF", 5: "C"}
SLOT_POSITIONS = {0: "PG", 1: "SG", 2: "SF", 3: "PF", 4: "C"}
TEAMS = {
    0: "FA", 1: "ATL", 2: "BOS", 3: "NOP", 4: "CHI", 5: "CLE", 6: "DAL", 7: "DEN",
    8: "DET", 9: "GSW", 10: "HOU", 11: "IND", 12: "LAC", 13: "LAL", 14: "MIA",
    15: "MIL", 16: "MIN", 17: "BKN", 18: "NYK", 19: "ORL", 20: "PHI", 21: "PHX",
    22: "POR", 23: "SAC", 24: "SAS", 25: "OKC", 26: "UTA", 27: "WAS", 28: "TOR",
    29: "MEM", 30: "CHA",
}
# ESPN stat ids
PTS, BLK, STL, AST, OREB, REB, TO = "0", "1", "2", "3", "4", "6", "11"
FGM, FGA, FTM, FTA, TPM, MIN = "13", "14", "15", "16", "17", "40"
DEFAULT_SCORING = {
    PTS: 1, REB: 1, AST: 2, STL: 4, BLK: 4, TO: -2,
    FGM: 2, FGA: -1, FTM: 1, FTA: -1, TPM: 1,
}


class EspnError(Exception):
    """A problem worth showing to the user, in plain words."""


@dataclass
class LeagueLogin:
    league_id: str
    espn_s2: str = field(default="", repr=False)
    swid: str = field(default="", repr=False)


def current_season(today: dt.date) -> int:
    """ESPN names a season by the year it ends in."""
    return today.year + 1 if today.month >= 8 else today.year


def fantasy_points(stats: dict, scoring: dict = DEFAULT_SCORING) -> float:
    return float(sum(stats.get(k, 0) * v for k, v in scoring.items()))


def possessions(stats: dict) -> float:
    return (stats.get(FGA, 0) + 0.44 * stats.get(FTA, 0)
            - stats.get(OREB, 0) + stats.get(TO, 0))


def _get(url: str, params: dict, login: LeagueLogin | None = None,
         player_filter: dict | None = None) -> dict:
    headers = {"X-Fantasy-Filter": json.dumps(player_filter)} if player_filter else {}
    cookies = {}
    if login and login.espn_s2 and login.swid:
        cookies = {"espn_s2": login.espn_s2, "SWID": login.swid}
    try:
        r = requests.get(url, params=params, headers=headers, cookies=cookies, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise EspnError(f"Couldn't reach ESPN ({type(e).__name__}). "
                        "Check your connection and try again.") from None
    if login and r.status_code in (401, 403):
        raise EspnError("ESPN says this league is private. Add or refresh espn_s2 and "
                        "SWID in .streamlit/secrets.toml.")
    if login and r.status_code == 404:
        raise EspnError("ESPN can't find that league for this season. Check league_id.")
    if not r.ok:
        raise EspnError(f"ESPN returned an error (HTTP {r.status_code}). Try again shortly.")
    try:
        return r.json()
    except ValueError:
        raise EspnError("ESPN sent a reply the app couldn't read.") from None


def fetch_schedule(season: int) -> pd.DataFrame:
    """One row per game: gid, period (ESPN's day number), date (US Eastern), home, away."""
    data = _get(BASE.format(season=season), {"view": "proTeamSchedules_wl"})
    games = {}
    for team in data["settings"]["proTeams"]:
        for day in team.get("proGamesByScoringPeriod", {}).values():
            for g in day:
                games[str(g["id"])] = g
    if not games:
        raise EspnError("ESPN has no NBA schedule for this season yet.")
    return pd.DataFrame([{
        "gid": gid, "period": g["scoringPeriodId"], "start": g["date"] / 1000,
        "date": dt.datetime.fromtimestamp(g["date"] / 1000, EASTERN).date(),
        "home": g["homeProTeamId"], "away": g["awayProTeamId"],
    } for gid, g in games.items()]).sort_values(["period", "gid"]).reset_index(drop=True)


def fetch_league_settings(season: int, login: LeagueLogin) -> tuple[str, dict]:
    """Return (league name, scoring). Only points leagues are supported."""
    url = BASE.format(season=season) + f"/segments/0/leagues/{login.league_id}"
    settings = _get(url, {"view": "mSettings"}, login)["settings"]
    rules = settings["scoringSettings"]
    if "POINTS" not in rules.get("scoringType", ""):
        raise EspnError("This league scores by categories. The app needs a points league.")
    scoring = {str(i["statId"]): i.get("points", 0) for i in rules["scoringItems"]}
    return settings.get("name", "Your league"), scoring


def fetch_players(season: int, login: LeagueLogin | None = None) -> list[dict]:
    path = f"/segments/0/leagues/{login.league_id}" if login else DEFAULT_POINTS_LEAGUE
    data = _get(
        BASE.format(season=season) + path, {"view": "kona_player_info"}, login,
        {"players": {"limit": 1500, "sortPercOwned": {"sortPriority": 1, "sortAsc": False}}})
    if not data.get("players"):
        raise EspnError("ESPN returned no players.")
    return data["players"]


def build_tables(raw: list[dict], schedule: pd.DataFrame, season: int,
                 scoring: dict = DEFAULT_SCORING, now: float | None = None,
                 ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Turn ESPN's player feed into (players, logs). Logs hold finished games only."""
    now = now or time.time()
    games = schedule.set_index("gid").to_dict("index")
    players, logs = [], []
    for entry in raw:
        p = entry["player"]
        pos = p.get("defaultPositionId")
        if pos not in POSITIONS:
            continue
        players.append({
            "id": p["id"], "name": p["fullName"], "pos": pos,
            "eligible": [SLOT_POSITIONS[s] for s in p.get("eligibleSlots", [])
                         if s in SLOT_POSITIONS] or [POSITIONS[pos]],
            "team": p.get("proTeamId", 0),
            "injury": p.get("injuryStatus") or "ACTIVE",
            "rostered": p.get("ownership", {}).get("percentOwned", 0.0),
            "league_status": entry.get("status", ""),
        })
        for x in p.get("stats", []):
            s = x.get("stats") or {}
            g = games.get(x.get("externalId"))
            if (x["seasonId"] != season or x["statSplitTypeId"] != 5
                    or x["statSourceId"] != 0 or s.get(MIN, 0) <= 0 or g is None
                    or g["start"] > now - GAME_LENGTH_SECONDS
                    or x["proTeamId"] not in (g["home"], g["away"])):
                continue
            team = x["proTeamId"]
            # ESPN's own total already uses the league's rules, bonuses included.
            fp = x.get("appliedTotal")
            logs.append({
                "id": p["id"], "name": p["fullName"], "pos": pos, "gid": x["externalId"],
                "period": g["period"], "date": g["date"], "team": team,
                "opp": g["away"] if team == g["home"] else g["home"],
                "fp": float(fp) if fp is not None else fantasy_points(s, scoring),
                "min": s[MIN], "pts": s.get(PTS, 0), "poss": possessions(s),
            })
    columns = ["id", "name", "pos", "gid", "period", "date", "team", "opp",
               "fp", "min", "pts", "poss"]
    logs_df = (pd.DataFrame(logs, columns=columns).drop_duplicates(["id", "gid"])
               .sort_values(["period", "gid"]).reset_index(drop=True))
    return pd.DataFrame(players).drop_duplicates("id").reset_index(drop=True), logs_df
