"""A made-up mini NBA season that answers like ESPN does."""
import datetime as dt
import json
import random

from fantasy import espn

COOKIES = {"espn_s2": "secret-s2", "SWID": "{SECRET-SWID}"}
DAYS = 24


class Reply:
    def __init__(self, data=None, status=200):
        self.data, self.status_code = data, status

    def json(self):
        if self.data is None:
            raise ValueError
        return self.data


class FakeEspn:
    """Leagues: 111 public, 222 private, 333 categories. Anything else doesn't exist."""

    def __init__(self):
        rng = random.Random(1)
        self.calls, self.down = [], False
        today = dt.datetime.now(espn.EASTERN).replace(hour=12, minute=0, second=0, microsecond=0)
        self.season = espn.current_season(today.date())
        self.games = []
        for d in range(DAYS + 3):   # day DAYS is today, then two days to come
            start = today - dt.timedelta(days=DAYS - d)
            order = [1, 2, 3, 4]
            rng.shuffle(order)
            pairs = (order[:2], order[2:]) if d <= DAYS else (order[:2],)   # later: one game
            for home, away in pairs:
                self.games.append({"id": 1000 + len(self.games), "scoringPeriodId": d + 1,
                                   "date": int(start.timestamp() * 1000),
                                   "homeProTeamId": home, "awayProTeamId": away})
        self.players = []
        for team in (1, 2, 3, 4):
            for n in range(9):
                pid = team * 100 + n
                stats = []
                for g in self.games:
                    if team not in (g["homeProTeamId"], g["awayProTeamId"]):
                        continue
                    if g["scoringPeriodId"] > DAYS + 1 or (
                            n == 0 and team == 1 and g["scoringPeriodId"] > DAYS):
                        continue
                    pts = max(0, 28 - 2 * n + rng.randint(-5, 5))
                    stats.append({"seasonId": self.season, "statSplitTypeId": 5, "statSourceId": 0,
                                  "externalId": str(g["id"]), "proTeamId": team, "stats": {
                                      "0": pts, "3": 5, "4": 1, "6": 6, "11": 2, "13": pts // 2,
                                      "14": pts, "15": 2, "16": 3, "40": 34 - 2 * n}})
                if n != 8:   # the last player on each team is a rookie
                    minutes = 60 * (34 - 2 * n)
                    stats.append({"seasonId": self.season - 1, "statSplitTypeId": 0,
                                  "statSourceId": 0, "stats": {
                                      "0": minutes / 2, "40": minutes, "42": 60}})
                self.players.append({"id": pid, "status": "ONTEAM" if n < 3 else "FREEAGENT",
                                     "player": {
                    "id": pid, "fullName": f"Player {pid}", "defaultPositionId": n % 5 + 1,
                    "eligibleSlots": [n % 5, 11], "proTeamId": team,
                    "injuryStatus": "OUT" if pid == 100 else "ACTIVE",
                    "ownership": {"percentOwned": 95 - 10 * n}, "stats": stats}})

    def get(self, url, params, headers, cookies, timeout, allow_redirects):
        self.calls.append({"url": url, "params": params, "cookies": cookies,
                           "redirects": allow_redirects})
        if self.down:
            raise espn.requests.ConnectionError("down")
        if params["view"] == "proTeamSchedules_wl":
            days = {}
            for g in self.games:
                days.setdefault(str(g["scoringPeriodId"]), []).append(g)
            return Reply({"settings": {"proTeams": [{"proGamesByScoringPeriod": days}]}})
        league = url.rsplit("/leagues/", 1)[1] if "/leagues/" in url else None
        if league and league not in ("111", "222", "333"):
            return Reply(status=400 if len(league) > 10 else 404)
        if league == "222" and cookies != COOKIES:
            return Reply(status=401)
        if params["view"] == "mSettings":
            kind = "H2H_CATEGORY" if league == "333" else "H2H_POINTS"
            return Reply({"settings": {"name": f"League {league}", "scoringSettings": {
                "scoringType": kind, "scoringItems": [{"statId": 0, "points": 2.0}]}}})
        f = json.loads(headers["X-Fantasy-Filter"])["players"]
        want = f.get("filterStatus", {}).get("value")
        found = [p for p in self.players if not want or p["status"] in want]
        if league == "222":
            found = [p for p in found if p["id"] == 205]
        return Reply({"players": found[f["offset"]:f["offset"] + f["limit"]]})
