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

from .injuries import news_word

BASE = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/{season}"
INJURIES = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
POINTS_DEFAULTS = "/segments/0/leaguedefaults/2"
EASTERN = ZoneInfo("America/New_York")
TIMEOUT = 30
PAGE_SIZE = 250
GAME_SECONDS = 4 * 3600   # a box score is only used once the game is surely over

POSITIONS = {1: "PG", 2: "SG", 3: "SF", 4: "PF", 5: "C"}
SLOTS = {0: "PG", 1: "SG", 2: "SF", 3: "PF", 4: "C"}
BENCH, INJURED = 12, 13   # lineup slots that don't score
TEAMS = {
    0: "FA", 1: "ATL", 2: "BOS", 3: "NOP", 4: "CHI", 5: "CLE", 6: "DAL", 7: "DEN",
    8: "DET", 9: "GSW", 10: "HOU", 11: "IND", 12: "LAC", 13: "LAL", 14: "MIA",
    15: "MIL", 16: "MIN", 17: "BKN", 18: "NYK", 19: "ORL", 20: "PHI", 21: "PHX",
    22: "POR", 23: "SAC", 24: "SAS", 25: "OKC", 26: "UTA", 27: "WAS", 28: "TOR",
    29: "MEM", 30: "CHA",
}
# ESPN's stat ids
PTS, BLK, STL, AST, OREB, REB, TO = "0", "1", "2", "3", "4", "6", "11"
FGM, FGA, FTM, FTA, TPM, START, MIN, GP = "13", "14", "15", "16", "17", "41", "40", "42"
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
class Spot:
    id: int
    slot: int
    droppable: bool = True


@dataclass(frozen=True)
class Team:
    name: str
    spots: tuple[Spot, ...]

    @property
    def active(self) -> list[Spot]:
        """Everyone not on injured reserve."""
        return [s for s in self.spots if s.slot != INJURED]


@dataclass(frozen=True)
class Matchup:
    teams: tuple[int, ...]       # one team means a week off
    scores: tuple[float, ...]    # so far


@dataclass(frozen=True)
class League:
    name: str
    scoring: dict[str, float]
    status: dict[int, str]   # player id -> FREEAGENT or WAIVERS
    teams: dict[int, Team] = field(default_factory=dict)
    slots: dict[int, int] = field(default_factory=dict)   # lineup slot -> how many
    last_period: int | None = None   # the ESPN day the fantasy season ends
    adds_a_day: float | None = None  # how many adds a matchup allows for each of its days
    adds_a_matchup: int | None = None   # or for all of it. None means no limit
    adds_used: dict[int, int] = field(default_factory=dict)   # team -> adds this matchup
    matchups: tuple[Matchup, ...] = ()   # the ones being played now
    matchup_began: int | None = None     # the ESPN day they started
    matchup_weeks: int = 1

    def adds_allowed(self, days: int) -> int | None:
        if self.adds_a_day is not None:
            return int(self.adds_a_day * days)
        return self.adds_a_matchup

    @property
    def starters(self) -> dict[int, int]:
        return {s: n for s, n in self.slots.items() if s not in (BENCH, INJURED) and n > 0}

    @property
    def roster_size(self) -> int:
        """Without injured reserve."""
        return sum(n for s, n in self.slots.items() if s != INJURED)


@dataclass(frozen=True)
class NbaData:
    """Public data only, so every visitor can share one copy. Never change it in place."""
    season: int
    schedule: pd.DataFrame
    players: pd.DataFrame
    logs: pd.DataFrame    # one row per player per finished game
    stats: pd.DataFrame   # the full box score for each row of logs
    last_season: pd.DataFrame   # last season's totals for each player, indexed by id
    loaded_at: float


def current_season(today: dt.date) -> int:
    """ESPN names a season after the year it ends in."""
    return today.year + 1 if today.month >= 8 else today.year


def _get(season: int, path: str, view: str | list[str], login: Login | None = None,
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


def fetch_injuries() -> dict[int, dict]:
    """Injury news by player id. It's a bonus, so the app carries on without it."""
    try:
        r = requests.get(INJURIES, params={}, headers={}, cookies={}, timeout=TIMEOUT,
                         allow_redirects=False)
        news = {}
        for item in (i for team in r.json()["injuries"] for i in team["injuries"]):
            links = " ".join(x.get("href", "") for x in item["athlete"].get("links", []))
            if found := re.search(r"/id/(\d+)", links):
                date = (item.get("details") or {}).get("returnDate")
                news[int(found[1])] = {
                    "word": news_word(item.get("shortComment", "")),
                    "returns": dt.date.fromisoformat(date) if date else None}
        return news
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return {}


def fetch_nba(season: int, now: float | None = None) -> NbaData:
    now = now or time.time()
    schedule = fetch_schedule(season)
    games = schedule.set_index("gid").to_dict("index")
    players, logs, stats, last = {}, [], [], {}
    injuries = fetch_injuries()
    for entry in _all_players(season, POINTS_DEFAULTS):
        p = entry["player"]
        pid, pos = p["id"], p.get("defaultPositionId")
        if pos not in POSITIONS or pid in players:
            continue
        players[pid] = {
            "id": pid, "name": p["fullName"], "pos": pos,
            "eligible": [SLOTS[s] for s in p.get("eligibleSlots", []) if s in SLOTS]
                        or [POSITIONS[pos]],
            "slots": tuple(p.get("eligibleSlots", [])),
            **injuries.get(pid, {"word": "", "returns": None}),
            "team": p.get("proTeamId", 0), "injury": p.get("injuryStatus") or "ACTIVE",
            "rostered": p.get("ownership", {}).get("percentOwned", 0.0)}
        seen = set()
        for x in p.get("stats", []):
            box, gid = x.get("stats") or {}, str(x.get("externalId"))
            g = games.get(gid)
            # split 0 = a whole season's totals
            if (x.get("seasonId") == season - 1 and x.get("statSplitTypeId") == 0
                    and x.get("statSourceId") == 0 and box.get(MIN, 0) > 0):
                last[pid] = box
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
                         "home": team == g["home"], "min": box[MIN], "start": float(box.get(START, 0) > 0),
                         "pts": box.get(PTS, 0),
                         "poss": (box.get(FGA, 0) + 0.44 * box.get(FTA, 0)
                                  - box.get(OREB, 0) + box.get(TO, 0))})
            stats.append(box)
    if not players:
        raise EspnError("ESPN returned no players. Try again shortly.")
    columns = ["id", "name", "pos", "gid", "period", "date", "team", "opp", "home",
               "min", "start", "pts", "poss"]
    return NbaData(season, schedule, pd.DataFrame(list(players.values())),
                   pd.DataFrame(logs, columns=columns),
                   pd.DataFrame(stats).fillna(0).astype("float32"),
                   pd.DataFrame.from_dict(last, orient="index").fillna(0), now)


def _matchups(schedule: list[dict], current) -> tuple[tuple[Matchup, ...], int | None]:
    """The current matchups and the ESPN day they began."""
    found, days = [], []
    for m in schedule:
        sides = [m[s] for s in ("home", "away") if s in m]
        if m.get("matchupPeriodId") != current or not sides:
            continue
        # The live score is only there during a matchup, and counts games being played now.
        found.append(Matchup(tuple(s["teamId"] for s in sides), tuple(
            float(max(s.get("totalPoints") or 0, s.get("totalPointsLive") or 0)) for s in sides)))
        days += [int(d) for s in sides for d in s.get("pointsByScoringPeriod") or {}]
    return tuple(found), min(days, default=None)


def fetch_league(season: int, login: Login) -> League:
    path = f"/segments/0/leagues/{login.league_id}"
    about = _get(season, path, "mSettings", login)
    settings = about["settings"]
    rules = settings["scoringSettings"]
    if "POINTS" not in rules.get("scoringType", ""):
        raise EspnError("This is a category league. The app only works with points leagues.")
    scoring = {str(i["statId"]): float(i.get("points", 0)) for i in rules["scoringItems"]}
    status = {e["id"]: e.get("status", "FREEAGENT") for e in _all_players(
        season, path, login, filterStatus={"value": ["FREEAGENT", "WAIVERS"]})
        if e.get("status") in ("FREEAGENT", "WAIVERS")}
    rosters = _get(season, path, ["mTeam", "mRoster"], login).get("teams", [])
    teams = {t["id"]: Team(t.get("name") or f"Team {t['id']}", tuple(
        Spot(e["playerId"], e["lineupSlotId"],
             e.get("playerPoolEntry", {}).get("player", {}).get("droppable", True))
        for e in t.get("roster", {}).get("entries", [])))
        for t in rosters}
    moves = settings.get("acquisitionSettings", {})
    limit, daily = moves.get("matchupAcquisitionLimit"), moves.get("matchupLimitPerScoringPeriod")
    limit = limit if limit is not None and limit >= 0 else None
    current = about.get("status", {}).get("currentMatchupPeriod")
    matchup = str(current)
    try:
        schedule = _get(season, path, "mMatchupScore", login).get("schedule", [])
    except EspnError:
        schedule = []     # only the win chances need it, so everything else still works
    matchups, began = _matchups(schedule, current)
    weeks = settings.get("scheduleSettings", {}).get("matchupPeriods", {}).get(matchup, [1])
    used = {t["id"]: t.get("transactionCounter", {}).get("matchupAcquisitionTotals", {})
            .get(matchup, 0) for t in rosters}
    slots = settings.get("rosterSettings", {}).get("lineupSlotCounts", {})
    return League(settings.get("name") or "Your league", scoring, status, teams,
                  {int(s): n for s, n in slots.items()},
                  about.get("status", {}).get("finalScoringPeriod"), limit if daily else None,
                  int(limit) if limit is not None and not daily else None, used, matchups, began, len(weeks))


def _points(stats: pd.DataFrame, scoring: dict[str, float]):
    used = [s for s in scoring if s in stats]
    return stats[used].to_numpy(dtype=float) @ [scoring[s] for s in used]


def score_last_season(nba: NbaData, scoring: dict[str, float]) -> dict[int, tuple]:
    """Each player's games, minutes and fantasy points last season."""
    s = nba.last_season
    if s.empty or GP not in s:
        return {}
    return dict(zip(s.index, zip(s[GP], s[MIN], _points(s, scoring))))


def score(nba: NbaData, scoring: dict[str, float]) -> pd.DataFrame:
    """Game logs in date order, with fantasy points under the given scoring rules."""
    points = _points(nba.stats, scoring)
    return nba.logs.assign(fp=points).sort_values(["period", "gid"]).reset_index(drop=True)
