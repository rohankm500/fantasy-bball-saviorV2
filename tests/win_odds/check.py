"""Are the win chances honest?

Goes back to the start of each finished matchup in a real league, uses the rosters teams had that
day and only the games played before it, and compares the odds with who really won. It also measures
the spreads used in fantasy/win_odds.py. The league must be viewable to the public, and nothing
about it is saved.

    python tests/win_odds/check.py YOUR_LEAGUE_ID
"""
import datetime as dt
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fantasy import espn, win_odds  # noqa: E402
from fantasy.projection import Settings, track, upcoming  # noqa: E402

FIRST_WEEK = 3      # before this, there aren't enough games to project from
RUNS = 4000
# Old injury reports aren't available, so a player's chance comes from how many of their team's
# latest games they missed: none, one, two or three, or more. Measured by main().
CHANCE = (1.0, .72, .36, .20)


def matchups(season: int, login: espn.Login, skip: int = 0) -> list[dict]:
    """Every finished matchup: its days, and each team's real score. With skip, it's picked up that
    many days in, along with the score by then."""
    data = espn._get(season, f"/segments/0/leagues/{login.league_id}", "mMatchupScore", login)
    found = []
    for m in data["schedule"]:
        if "away" in m and m.get("winner") != "UNDECIDED":
            days = sorted(map(int, m["home"]["pointsByScoringPeriod"]))
            found.append({"week": m["matchupPeriodId"], "first": days[0] + skip, "last": days[-1],
                          "start": [sum(p for d, p in m[s]["pointsByScoringPeriod"].items()
                                        if int(d) < days[0] + skip) for s in ("home", "away")],
                          "teams": [m[s]["teamId"] for s in ("home", "away")],
                          "scores": [m[s]["totalPoints"] for s in ("home", "away")]})
    return found


def rosters(season: int, login: espn.Login, period: int) -> dict[int, set[int]]:
    path = f"/segments/0/leagues/{login.league_id}?scoringPeriodId={period}"
    for wait in (2, 5, 10, None):
        try:
            data = espn._get(season, path, "mRoster", login)
            break
        except espn.EspnError:
            if wait is None:
                raise
            time.sleep(wait)
    return {t["id"]: {e["playerId"] for e in t["roster"]["entries"]} for t in data["teams"]}


def project_week(nba: espn.NbaData, logs: pd.DataFrame, last: dict, first: int,
                 end: int) -> pd.DataFrame:
    """Every player's projections for the week, with how many games they'd just missed."""
    tracker = track(logs, first, last)
    players = nba.players.assign(injury="ACTIVE", word="", returns=None)
    players["team"] = [tracker.team.get(p, t) for p, t in zip(players["id"], players["team"])]
    s = nba.schedule
    f = upcoming(tracker, players, s[s["period"].between(first, end)], Settings(learned=True))
    before = logs[logs["period"] < first]
    dates = {t: sorted(set(d)) for t, d in before.groupby("team")["date"]}
    seen = {p: max(g["date"] for g in games) for p, games in tracker.games.items() if games}
    f["missed"] = [sum(d > seen[p] for d in dates[t]) for p, t in zip(f["id"], f["team"])]
    played = dict(zip(zip(logs["id"], logs["date"]), logs["fp"]))
    f["real"] = [played.get(k, np.nan) for k in zip(f["id"], f["date"])]
    return f.assign(first=first)


def chance(missed: int) -> float:
    return CHANCE[0 if missed == 0 else 1 if missed == 1 else 2 if missed <= 3 else 3]


def measure(f: pd.DataFrame) -> None:
    good = f[f["projection"] >= 18]
    groups = pd.cut(good["missed"], [-1, 0, 1, 3, 99], labels=["none", "1", "2-3", "4+"])
    print("Played, by games just missed:",
          good["real"].notna().groupby(groups, observed=True).mean().round(2).to_dict())
    k = good.dropna(subset="real").assign(miss=lambda x: x["real"] - x["projection"])
    share = [(z.sum() ** 2 - (z ** 2).sum()) / (len(z) * (len(z) - 1)) for z in
             ((g["miss"] / g["projection"]).to_numpy() for _, g in k.groupby(["id", "first"]))
             if len(z) > 1]
    week = max(np.mean(share), 0) ** .5
    bands = k.groupby(pd.cut(k["projection"], [18, 22, 26, 30, 35, 40, 70]), observed=True)
    size, spread = bands["projection"].mean(), bands["miss"].std()
    alone = np.sqrt(spread ** 2 - (week * size) ** 2)
    slope, base = np.polyfit(size, alone, 1, w=np.sqrt(bands.size()))
    print(f"A game's spread: {base:.1f} + {slope:.2f} x projection. All week: {week:.2f}. "
          f"Projections run {k['miss'].mean():+.1f} a game")


def replay(found: list[dict], f: pd.DataFrame, league: espn.League, fits: dict,
           teams: dict[int, dict], runs: int = RUNS) -> pd.DataFrame:
    rng, rows = np.random.default_rng(1), []
    for m in found:
        week = f[f["first"] == m["first"]]
        days = {d: {p: win_odds.Game(x, chance(n)) for p, x, n in
                    zip(g["id"], g["projection"], g["missed"])} for d, g in week.groupby("date")}
        a, b = (win_odds.play_out(so_far, teams[m["first"]][t], days, fits, league.starters, rng,
                                  runs) for t, so_far in zip(m["teams"], m["start"]))
        rows.append({"week": m["week"], "chance": win_odds.chance_to_win(a, b),
                     "won": float(m["scores"][0] > m["scores"][1]),
                     "guess_a": a.mean(), "guess_b": b.mean(), "sd": (a.std() + b.std()) / 2,
                     "real_a": m["scores"][0], "real_b": m["scores"][1]})
    return pd.DataFrame(rows)


def report(r: pd.DataFrame) -> None:
    guess = np.concatenate([r["guess_a"], r["guess_b"]])
    real = np.concatenate([r["real_a"], r["real_b"]])
    print(f"{len(r)} matchups. Teams were projected for {guess.mean():.0f} and scored "
          f"{real.mean():.0f}. Real scores missed by {(real - guess).std():.0f}; the simulation "
          f"expects {r['sd'].mean():.0f}")
    gap = (r["real_a"] - r["real_b"]) - (r["guess_a"] - r["guess_b"])
    print(f"The gap between two teams missed by {np.sqrt((gap ** 2).mean()):.0f}; the simulation "
          f"expects {r['sd'].mean() * 2 ** .5:.0f}")
    favorite = r["chance"].clip(lower=1 - r["chance"])
    right = np.where(r["chance"] >= .5, r["won"], 1 - r["won"])
    for low, high in ((.5, .6), (.6, .75), (.75, 1.01)):
        here = (favorite >= low) & (favorite < high)
        if here.any():
            print(f"Favorites given {low:.0%} to {min(high, 1):.0%}: {here.sum()} matchups, "
                  f"expected {favorite[here].mean():.0%}, won {right[here].mean():.0%}")
    print(f"All favorites: expected {favorite.mean():.0%}, won {right.mean():.0%}. "
          f"Score {np.mean((r['chance'] - r['won']) ** 2):.3f} (lower is better, a coin flip "
          "gets 0.250)")


def main() -> None:
    season = espn.current_season(dt.datetime.now(espn.EASTERN).date())
    login = espn.Login.from_input(sys.argv[1])
    nba, league = espn.fetch_nba(season), espn.fetch_league(season, login)
    logs, last = espn.score(nba, league.scoring), espn.score_last_season(nba, league.scoring)
    fits = dict(zip(nba.players["id"], nba.players["slots"]))
    for skip in (0, 3):
        found = [m for m in matchups(season, login, skip) if m["week"] >= FIRST_WEEK]
        weeks = sorted({(m["first"], m["last"]) for m in found})
        with ThreadPoolExecutor(2) as pool:
            teams = dict(zip([w[0] for w in weeks],
                             pool.map(lambda w: rosters(season, login, w[0]), weeks)))
        f = pd.concat([project_week(nba, logs, last, *w) for w in weeks])
        if not skip:
            measure(f)
        print(f"\nFrom day {skip + 1} of each matchup:")
        report(replay(found, f, league, fits, teams))


if __name__ == "__main__":
    main()
