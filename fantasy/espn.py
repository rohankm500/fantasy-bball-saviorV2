"""Everything that talks to ESPN. These are the unofficial feeds its fantasy site uses,
so if ESPN changes something, this is the only file to fix."""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from .projection import LastSeason

BASE = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/{season}"
POINTS_DEFAULTS = "/segments/0/leaguedefaults/2"
EASTERN = ZoneInfo("America/New_York")
TIMEOUT = 30
PAGE_SIZE = 250
LAST_SEASON_GAMES = 15   # fewer than this last season isn't enough to go on
PICKUP_LIMIT = 50        # rostered in under this % of leagues = a typical free agent
GAME_SECONDS = 4 * 3600   # a box score is only used once the game is surely over

POSITIONS = {1: "PG", 2: "SG", 3: "SF", 4: "PF", 5: "C"}
SLOTS = {0: "PG", 1: "SG", 2: "SF", 3: "PF", 4: "C"}
TEAMS = {
    0: "FA", 1: "ATL", 2: "BOS", 3: "NOP", 4: "CHI", 5: "CLE", 6: "DAL", 7: "DEN",
    8: "DET", 9: "GSW", 10: "HOU", 11: "IND", 12: "LAC", 13: "LAL", 14: "MIA",
    15: "MIL", 16: "MIN", 17: "BKN", 18: "NYK", 19: "ORL", 20: "PHI", 21: "PHX",
    22: "POR", 23: "SAC", 24: "SAS", 25: "OKC", 26: "UTA", 27: "WAS", 28: "TOR",
    29: "MEM", 30: "CHA",
}
# ESPN's stat ids
PTS, BLK, STL, AST, OREB, REB, TO = "0", "1", "2", "3", "4", "6", "11"
FGM, FGA, FTM, FTA, TPM, MIN, GP = "13", "14", "15", "16", "17", "40", "42"
DEFAULT_SCORING = {PTS: 1, REB: 1, AST: 2, STL: 4, BLK: 4, TO: -2,
                   FGM: 2, FGA: -1, FTM: 1, FTA: -1, TPM: 1}


class EspnError(Exception):
    """A problem to show to the user, in plain words."""


@dataclass(frozen=True)
class Login:
    league_id: str
    espn_s2: str = field(default="", repr=False)   # repr=False keeps cookies out of logs
    swid: str = field(default="", repr=False)

    @classmethod
    def from_input(cls, league_id: str, espn_s2: str = "", swid: str = "") -> Login:
        league_id, espn_s2, swid = league_id.strip(), espn_s2.strip(), swid.strip()
        if not re.fullmatch(r"[0-9]{1,15}", league_id):
            raise EspnError("A league ID is just numbers. It's the part after leagueId= "
                            "in your league's web address.")
        if bool(espn_s2) != bool(swid):
            raise EspnError("Private leagues need both cookies: espn_s2 and SWID.")
        if not re.fullmatch(r"[\x21-\x3a\x3c-\x7e]*", espn_s2 + swid):
            raise EspnError("Those cookies have a space or symbol that doesn't belong. "
                            "Copy only the value.")
        if swid and not swid.startswith("{"):
            swid = "{" + swid + "}"
        return cls(league_id, espn_s2, swid)


@dataclass(frozen=True)
class League:
    name: str
    scoring: dict[str, float]
    status: dict[int, str]   # player id -> FREEAGENT or WAIVERS


@dataclass(frozen=True)
class NbaData:
    """Public data only, so every visitor can share one copy. Never change it in place."""
    season: int
    schedule: pd.DataFrame
    players: pd.DataFrame
    logs: pd.DataFrame    # one row per player per finished game
    stats: pd.DataFrame   # the full box score for each row of logs
    loaded_at: float
    last: pd.DataFrame    # last season's totals, indexed by player id


def current_season(today: dt.date) -> int:
    """ESPN names a season after the year it ends in."""
    return today.year + 1 if today.month >= 8 else today.year


def _get(season: int, path: str, view: str, login: Login | None = None,
         player_filter: dict | None = None) -> dict:
    headers = {"X-Fantasy-Filter": json.dumps({"players": player_filter})} if player_filter else {}
    cookies = {"espn_s2": login.espn_s2, "SWID": login.swid} if login and login.espn_s2 else {}
    try:
        # Redirects are off so league cookies can't be carried to another site.
        r = requests.get(BASE.format(season=season) + path, params={"view": view},
                         headers=headers, cookies=cookies, timeout=TIMEOUT,
                         allow_redirects=False)
    except requests.RequestException:
        raise EspnError("Couldn't reach ESPN. Try again in a minute.") from None
    if login and r.status_code in (401, 403):
        raise EspnError(
            "ESPN didn't accept those cookies. They may have expired, or belong to an account "
            "that isn't in this league. Copy fresh ones and try again." if cookies else
            "This league is private. Add your espn_s2 and SWID cookies to connect.")
    if login and r.status_code in (400, 404):
        raise EspnError("ESPN can't find that league this season. Check the league ID.")
    if r.status_code != 200:
        raise EspnError(f"ESPN is having trouble (error {r.status_code}). Try again shortly.")
    try:
        return r.json()
    except ValueError:
        raise EspnError("ESPN sent a reply this app couldn't read. Try again shortly.") from None


def _all_players(season: int, path: str, login: Login | None = None, **extra) -> Iterator[dict]:
    """Yield players a page at a time, so the full feed is never in memory at once."""
    offset = 0
    while True:
        page = _get(season, path, "kona_player_info", login, {
            "limit": PAGE_SIZE, "offset": offset,
            "sortPercOwned": {"sortPriority": 1, "sortAsc": False}, **extra}).get("players", [])
        yield from page
        if len(page) < PAGE_SIZE:
            return
        offset += PAGE_SIZE


def fetch_schedule(season: int) -> pd.DataFrame:
    data = _get(season, "", "proTeamSchedules_wl")
    games = {str(g["id"]): g for team in data["settings"]["proTeams"]
             for day in team.get("proGamesByScoringPeriod", {}).values() for g in day}
    if not games:
        raise EspnError("ESPN has no NBA schedule for this season yet.")
    return pd.DataFrame([{
        "gid": gid, "period": g["scoringPeriodId"], "start": g["date"] / 1000,
        "date": dt.datetime.fromtimestamp(g["date"] / 1000, EASTERN).date(),
        "home": g["homeProTeamId"], "away": g["awayProTeamId"],
    } for gid, g in games.items()]).sort_values(["period", "gid"]).reset_index(drop=True)


def fetch_nba(season: int, now: float | None = None) -> NbaData:
    now = now or time.time()
    schedule = fetch_schedule(season)
    games = schedule.set_index("gid").to_dict("index")
    players, logs, stats, last = {}, [], [], {}
    for entry in _all_players(season, POINTS_DEFAULTS):
        p = entry["player"]
        pid, pos = p["id"], p.get("defaultPositionId")
        if pos not in POSITIONS or pid in players:
            continue
        players[pid] = {
            "id": pid, "name": p["fullName"], "pos": pos,
            "eligible": [SLOTS[s] for s in p.get("eligibleSlots", []) if s in SLOTS]
                        or [POSITIONS[pos]],
            "team": p.get("proTeamId", 0), "injury": p.get("injuryStatus") or "ACTIVE",
            "rostered": p.get("ownership", {}).get("percentOwned", 0.0)}
        seen = set()
        for x in p.get("stats", []):
            box, gid = x.get("stats") or {}, str(x.get("externalId"))
            if (x.get("seasonId") == season - 1 and x.get("statSplitTypeId") == 0
                    and x.get("statSourceId") == 0 and box.get(MIN, 0) > 0
                    and box.get(GP, 0) >= LAST_SEASON_GAMES):
                last[pid] = box
            g = games.get(gid)
            # split 5 = a single game, source 0 = what really happened (not a projection)
            if (x.get("seasonId") != season or x.get("statSplitTypeId") != 5
                    or x.get("statSourceId") != 0 or not g or gid in seen
                    or box.get(MIN, 0) <= 0 or g["start"] > now - GAME_SECONDS):
                continue
            team = x.get("proTeamId")
            if team not in (g["home"], g["away"]):
                continue
            seen.add(gid)
            logs.append({"id": pid, "name": p["fullName"], "pos": pos, "gid": gid,
                         "period": g["period"], "date": g["date"], "team": team,
                         "opp": g["away"] if team == g["home"] else g["home"],
                         "min": box[MIN], "pts": box.get(PTS, 0),
                         "poss": (box.get(FGA, 0) + 0.44 * box.get(FTA, 0)
                                  - box.get(OREB, 0) + box.get(TO, 0))})
            stats.append(box)
    if not players:
        raise EspnError("ESPN returned no players. Try again shortly.")
    columns = ["id", "name", "pos", "gid", "period", "date", "team", "opp", "min", "pts", "poss"]
    return NbaData(season, schedule, pd.DataFrame(list(players.values())),
                   pd.DataFrame(logs, columns=columns),
                   pd.DataFrame(stats).fillna(0).astype("float32"), now,
                   pd.DataFrame.from_dict(last, orient="index").fillna(0))


def fetch_league(season: int, login: Login) -> League:
    path = f"/segments/0/leagues/{login.league_id}"
    settings = _get(season, path, "mSettings", login)["settings"]
    rules = settings["scoringSettings"]
    if "POINTS" not in rules.get("scoringType", ""):
        raise EspnError("This is a category league. The app only works with points leagues.")
    scoring = {str(i["statId"]): float(i.get("points", 0)) for i in rules["scoringItems"]}
    status = {e["id"]: e.get("status", "FREEAGENT") for e in _all_players(
        season, path, login, filterStatus={"value": ["FREEAGENT", "WAIVERS"]})
        if e.get("status") in ("FREEAGENT", "WAIVERS")}
    return League(settings.get("name") or "Your league", scoring, status)


def score(nba: NbaData, scoring: dict[str, float]) -> pd.DataFrame:
    """Game logs in date order, with fantasy points under the given scoring rules."""
    used = [s for s in scoring if s in nba.stats]
    points = nba.stats[used].to_numpy(dtype=float) @ [scoring[s] for s in used]
    return nba.logs.assign(fp=points).sort_values(["period", "gid"]).reset_index(drop=True)


def last_season(nba: NbaData, scoring: dict[str, float]) -> LastSeason:
    """Last season's fantasy points per minute under the given scoring rules."""
    if nba.last.empty:
        return LastSeason()
    used = [s for s in scoring if s in nba.last]
    points = nba.last[used].to_numpy(dtype=float) @ [scoring[s] for s in used]
    points, minutes = pd.Series(points, nba.last.index), nba.last[MIN]
    owned = nba.players.set_index("id")["rostered"].reindex(nba.last.index)
    pickups = owned < PICKUP_LIMIT
    typical = points[pickups].sum() / minutes[pickups].sum() if pickups.any() else None
    return LastSeason((points / minutes).to_dict(), typical)
