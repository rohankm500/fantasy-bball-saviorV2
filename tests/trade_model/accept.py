"""Learns which trades are good for you and likely to get accepted, in made-up leagues.

    python tests/trade_model/accept.py          test, and write accept_results.md
    python tests/trade_model/accept.py --save   also give the winning rules to the app

How it works
1. Go back to dates in past seasons and draft made-up leagues of real players, hurt ones included.
   Nobody kept old injury reports, so a good player who has missed a few games in a row counts as
   out, with a guess at the return date that's off by about as much as ESPN's might be.
2. Make up the other managers. Each judges an offer one way: by season average, total points, the
   last few games, or what their team needs over the next two weeks. Some are pickier than others.
3. Look at every fair trade a team could offer. Its score is the points a week it really gained,
   from the games that followed, times the chance those managers say yes.
4. Try many rules for choosing offers. Pick the best on earlier seasons, then test it once on the
   last finished season, which had no part in choosing.

The managers are made up, so this can't say how often real people accept.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from itertools import product
from pathlib import Path

import numpy as np
from scipy.stats import norm

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("trade_train", HERE / "train.py")
trade_train = importlib.util.module_from_spec(_spec)
sys.modules["trade_train"] = trade_train
_spec.loader.exec_module(trade_train)

from fantasy import espn, trade_finder  # noqa: E402
from fantasy.injuries import chance  # noqa: E402
from fantasy.projection import LAST_SEASON_GAMES, LATELY, MIN_GAMES, Tracker  # noqa: E402
from fantasy.team import Planner  # noqa: E402

RULES_FILE = trade_train.ROOT / "fantasy" / "trade_accept.json"
RESULTS = HERE / "accept_results.md"
LEAGUES, MANAGERS = 4, 2          # per day of a season, and teams in each that look for trades
OUT_AFTER = 3                     # team games missed in a row before someone counts as hurt
GOOD = 20                         # points a game. Below that, not playing isn't news
RETURN_ERROR = 0.35               # how far off a return date usually is, as a share of the wait
SHOWN = 5                         # offers a manager would see
WIDEST = (0.75, 1.80)             # fairness, before any cuts, of the trades looked at
KINDS = ("average", "total", "recent", "needs")
PICKY = {"easygoing": 0.0, "normal": 0.10, "picky": 0.25}   # how far ahead they want to come out
UNSURE = 0.20                     # how much two people looking at the same trade disagree
CUTS = tuple(product((0.0, .25, .5), (0.0, .25, .5), (0.0, .15, .25, .5)))   # streak, missed, hurt team
LONGER = 0.10       # more off when that team has been hurt for a while
LIMITS = tuple(product((.85, .95, 1.05, 1.15), (0.0, 5.0, 10.0, 20.0, 1e9)))   # fairness, they lose
START = (.95, 5.0, .25, .25, .15)     # the rules the app started with


@dataclass
class League:
    """One team's possible trades. Arrays have one row for each trade."""
    season: int
    job: tuple
    gives: np.ndarray       # player rows, -1 for nobody
    gets: np.ndarray
    you: np.ndarray
    them: np.ndarray
    soon: np.ndarray
    team: np.ndarray
    many_out: np.ndarray
    yes: np.ndarray         # one column for each of PICKY
    above: dict[float, np.ndarray]   # each player's value for each streak setting, before cuts
    share: np.ndarray       # of the season they've played
    hurt_there: np.ndarray  # hurt, on another team with a lot of players out
    hurt_longer: np.ndarray   # and that team has been hurt for a while


def setup(season: int, current: int, day: int, league: int) -> dict:
    """A made-up league as it looked on one day, with everything a manager would know."""
    nba, logs, last = trade_train.history(season, current)
    end, rng = trade_train.last_day(nba, logs), random.Random(1000 * season + 10 * day + league)
    periods = sorted(logs["period"].unique())
    start = logs.loc[logs["period"] == periods[day], "date"].iloc[0]
    tracker = Tracker(last)
    for _, rows in logs[logs["date"] < start].groupby("period"):
        tracker.add_day(rows)
    before = trade_train.team_dates(nba.schedule, nba.schedule["date"].min(),
                                    start - dt.timedelta(1))
    ahead = trade_train.team_dates(nba.schedule, start, end)
    later = logs[logs["date"] >= start].groupby("id")["date"].min().to_dict()
    first_team = logs.groupby("id")["team"].first().to_dict()
    slots = dict(zip(nba.players["id"], nba.players["slots"]))
    points, looks, typical, back, team_of = {}, {}, {}, {}, {}
    for pid in set(tracker.games) | {p for p in last if p in first_team}:
        if pid not in slots:
            continue
        games, team = tracker.games.get(pid, []), tracker.team.get(pid, first_team.get(pid))
        gp, _, fp = last.get(pid, (0, 0, 0))
        usual = fp / gp if gp >= LAST_SEASON_GAMES else 0.0
        good = max(tracker.average(pid) if len(games) >= MIN_GAMES else 0.0, usual) >= GOOD
        away = sum(not games or d > games[-1]["date"] for d in before[team])
        if away >= OUT_AFTER:
            if not good:
                continue
            wait = ((later[pid] - start).days if pid in later else (end - start).days + 30)
            back[pid] = start + dt.timedelta(max(1, round(
                wait * float(np.exp(rng.gauss(0, RETURN_ERROR))))))
        elif len(games) < MIN_GAMES:
            continue
        hurt, team_of[pid] = pid in back or good, team
        points[pid], typical[pid] = tracker.trade_points(pid, hurt), tracker.typical(pid, hurt)
        looks[pid] = {s: tracker.looks_like(pid, hurt, s) for s in {c[0] for c in CUTS}}
    pool = [p for p in points if typical[p] > 0]
    rosters = trade_train.draft(pool, typical, rng)

    def days(per_game: dict[int, float]) -> dict:
        found = defaultdict(dict)
        for p in pool:
            for d in ahead[team_of[p]]:
                found[d][p] = per_game[p] * (chance("OUT", "", back[p], d, start)
                                             if p in back else 1.0)
        return dict(found)
    rostered = set().union(*rosters)
    free = sorted(set(pool) - rostered, key=typical.get, reverse=True)[:30]
    return {"tracker": tracker, "rosters": rosters, "free": free, "back": back, "slots": slots,
            "planner": Planner(days(points), slots, trade_train.SLOTS), "looks": looks,
            "planner_for": lambda s: Planner(days({p: looks[p][s] for p in pool}), slots,
                                             trade_train.SLOTS),
            "typical": typical, "rng": rng, "last": last, "start": start, "end": end,
            "logs": logs, "team_of": team_of, "pool": pool}


def opinions(x: dict) -> dict[str, dict[int, float]]:
    """What each kind of manager thinks a player is worth over a free agent, in points a game."""
    tracker, found = x["tracker"], {k: {} for k in KINDS[:3]}
    span = max((x["end"] - x["start"]).days, 1)
    for p in x["pool"]:
        games = tracker.games.get(p, [])
        gp, _, fp = x["last"].get(p, (0, 0, 0))
        usual = fp / gp if gp >= LAST_SEASON_GAMES else 0.0
        average = tracker.average(p) if len(games) >= MIN_GAMES else usual or tracker.average(p)
        out = min(1.0, (x["back"][p] - x["start"]).days / span) if p in x["back"] else 0.0
        found["average"][p] = average, 1 - out
        found["total"][p] = tracker.so_far(p) / max(tracker.team_games[x["team_of"][p]], 1), 1 - out
        recent = [g["fp"] for g in games[-LATELY:]]
        # Someone who judges by the last few games has half forgotten a player who's out.
        found["recent"][p] = (sum(recent) / len(recent) if len(recent) >= MIN_GAMES else average,
                              (1 - out) * (.5 if p in x["back"] else 1.0))
    worth = {}
    for kind, players in found.items():
        best = sorted((players[p][0] for p in x["free"]), reverse=True)[:10]
        floor = sum(best) / len(best)
        worth[kind] = {p: max(0.0, a - floor) * share for p, (a, share) in players.items()}
    return worth


def look(job: tuple[int, int, int, int]) -> list[League]:
    """Every trade a few teams could offer, how it would really look, and what they'd say."""
    season, current, day, league = job
    x = setup(season, current, day, league)
    planner, rosters, free, tracker = x["planner"], x["rosters"], x["free"], x["tracker"]
    everyone = sorted(set().union(*rosters))
    row = {p: n for n, p in enumerate(everyone)}
    streaks = sorted({c[0] for c in CUTS})
    above = {}
    for s in streaks:
        values = trade_finder.trade_values(x["planner_for"](s), everyone, free,
                                           {p: x["looks"][p][s] for p in x["pool"]})
        above[s] = np.array([values[p] for p in everyone] + [0.0])
    plain = dict(zip(everyone, above[0.0]))
    worth = opinions(x)
    least = {k: .05 * max(v[p] for p in everyone) for k, v in worth.items()}
    days = sorted(planner.days)
    quick = Planner({d: planner.days[d] for d in days[::max(1, len(days) // trade_finder.SAMPLE_DAYS)]},
                    planner.fits, planner.slots)
    near = trade_finder.first_days(planner, trade_finder.SOON)
    out = [sum(p in x["back"] for p in r) for r in rosters]
    share = np.array([tracker.share_played(p) for p in everyone] + [1.0])
    price = lambda ids: sum(plain[p] for p in ids)  # noqa: E731
    sides = [trade_finder.Side(quick, r, free, full=planner) for r in rosters]
    soon = [trade_finder.Side(near, r, free) for r in rosters]
    weekly = {p: planner.alone(p) / (max(len(days), 1) / 7) for p in everyone}
    found = []
    for me in x["rng"].sample(range(len(rosters)), MANAGERS):
        mine = [(g, price(g)) for g in trade_finder.groups(rosters[me])]
        rows = []
        for team, roster in enumerate(rosters):
            if team == me:
                continue
            for gets in trade_finder.groups(roster):
                cost = price(gets)
                if max(plain[p] for p in gets) < trade_finder.MIN_TARGET:
                    continue
                for gives, paid in mine:
                    if not WIDEST[0] <= paid / cost <= WIDEST[1]:
                        continue
                    if len(gives) == len(gets) == 2 and min(
                            plain[p] for p in gives | gets) < trade_finder.MIN_TARGET:
                        continue
                    you = sides[me].change(gives, gets, False)
                    if you < trade_finder.MIN_GAIN:
                        continue
                    now = soon[team].change(gets, gives, False)
                    ratios = [np.log((sum(worth[k][p] for p in gives) + least[k])
                                     / (sum(worth[k][p] for p in gets) + least[k]))
                              for k in KINDS[:3]]
                    ratios.append(now / max(sum(weekly[p] for p in gets), 1.0))
                    rows.append(([row[p] for p in gives], [row[p] for p in gets], you,
                                 sides[team].change(gets, gives, False), now, team, ratios))
        if not rows:
            continue
        pad = lambda n: np.array([(r[n] + [-1])[:2] for r in rows])  # noqa: E731
        ratios = np.array([r[6] for r in rows])
        yes = np.stack([norm.cdf((ratios - p) / UNSURE).mean(axis=1) for p in PICKY.values()], 1)
        there = {t for t in range(len(rosters)) if t != me and out[t] >= trade_finder.MANY_OUT}
        longer = {t for t in there if sum(
            tracker.days_out(p, x["start"]) >= trade_finder.A_WHILE
            for p in rosters[t] if p in x["back"]) >= trade_finder.MANY_OUT}
        hurt_on = lambda teams: np.array([  # noqa: E731
            p in x["back"] and any(p in rosters[t] for t in teams) for p in everyone] + [False])
        team = np.array([r[5] for r in rows])
        found.append(League(
            season, (*job, me), pad(0), pad(1), *(np.array([r[n] for r in rows]) for n in (2, 3, 4)),
            team, np.isin(team, list(there)), yes, above, share,
            hurt_on(there), hurt_on(longer)))
    return found


def fairness(x: League, cuts: tuple) -> np.ndarray:
    streak, missed, hurt_team = cuts
    off = hurt_team * x.hurt_there + LONGER * x.hurt_longer * (hurt_team > 0)
    value = x.above[streak] * (1 - missed * (1 - x.share)) * (1 - off)
    return value[x.gives].sum(1) / np.maximum(value[x.gets].sum(1), 1e-9)


def features(x: League, fair: np.ndarray) -> np.ndarray:
    return np.stack([np.ones(len(fair)), np.log(np.maximum(fair, .05)), x.them, x.soon], 1)


def learn_yes(leagues: list[League], cuts: tuple) -> np.ndarray:
    """A short formula for the chance of a yes, from the things the app can see."""
    xs, ys = [], []
    for x in leagues:
        xs.append(features(x, fairness(x, cuts))[::10])
        ys.append(x.yes.mean(1)[::10])
    a, y = np.concatenate(xs), np.concatenate(ys)
    w = np.zeros(4)
    for _ in range(25):      # Newton's method for a logistic curve
        p = 1 / (1 + np.exp(-np.clip(a @ w, -30, 30)))
        w += np.linalg.solve((a.T * (p * (1 - p))) @ a + 1e-6 * np.eye(4), a.T @ (y - p))
    return w


def shown(x: League, rules: tuple, weights: np.ndarray | None) -> list[int]:
    """The offers these rules would show: the best few, at most two from any team."""
    fair, they_lose = fairness(x, rules[2:]), rules[1]
    fine = (fair >= rules[0]) & (fair <= trade_finder.MOST_FAIR) & (
        (x.them >= -they_lose) | (x.many_out & (x.soon >= trade_finder.MIN_GAIN)))
    score = x.you.copy()
    if weights is not None:
        score = score / (1 + np.exp(-np.clip(features(x, fair) @ weights, -30, 30)))
    picks, teams, targets = [], defaultdict(int), set()
    for n in np.argsort(-np.where(fine, score, -1)):
        if not fine[n] or len(picks) == SHOWN:
            break
        target = max(x.gets[n], key=lambda p: x.above[0.0][p])
        if teams[x.team[n]] < 2 and target not in targets:
            teams[x.team[n]] += 1
            targets.add(target)
            picks.append(int(n))
    return picks


def really(job: tuple[tuple, list[tuple]]) -> dict[tuple, tuple[float, float]]:
    """What trades really did for both teams, from the games that followed."""
    (season, current, day, league, me), trades = job
    x = setup(season, current, day, league)
    everyone = sorted(set().union(*x["rosters"]))
    actual = trade_train.Actual(x["logs"], x["start"], x["end"], x["slots"], x["typical"])
    sides, found = {}, {}
    for team, gives, gets in trades:
        out, into = (frozenset(everyone[n] for n in ids if n >= 0) for ids in (gives, gets))
        change = []
        for t, a, b in ((me, out, into), (team, into, out)):
            if t not in sides:
                sides[t] = trade_finder.Side(x["planner"], x["rosters"][t], x["free"])
            after, *_ = sides[t].after(a, b)
            change.append(actual.points(after) - actual.points(sides[t].roster))
        found[team, gives, gets] = tuple(change)
    return found


def key(x: League, n: int) -> tuple:
    return int(x.team[n]), tuple(map(int, x.gives[n])), tuple(map(int, x.gets[n]))


def grade(leagues: list[League], real: dict, picks: dict) -> dict[str, float]:
    """Averages over every offer shown. A league with nothing to show scores 0."""
    rows = [(x.job[:3], *real[x.job][key(x, n)], *x.yes[n], x.you[n]) for x in leagues
            for n in picks[x.job]]
    if not rows:
        return {"score": 0.0, **{k: 0.0 for k in PICKY}, "you": 0.0, "them": 0.0, "helped": 0.0,
                "yes": 0.0, "offers": 0.0, "promised": 0.0}
    a = np.array([r[1:] for r in rows])
    empty = len(rows) / (SHOWN * len(leagues))
    by_kind = {k: float((a[:, 0] * a[:, 2 + n]).mean()) * min(1.0, 2 * empty)
               for n, k in enumerate(PICKY)}
    return {"score": float(np.mean(list(by_kind.values()))), **by_kind,
            "you": float(a[:, 0].mean()), "them": float(a[:, 1].mean()),
            "helped": float((a[:, 0] > 0).mean()), "yes": float(a[:, 2:5].mean()),
            "offers": len(rows) / len(leagues), "promised": float(a[:, 5].mean())}


def main() -> None:
    args = argparse.ArgumentParser(description="Learn which trades get accepted.")
    args.add_argument("--save", action="store_true", help="give the rules to the app if they win")
    save = args.parse_args().save
    today = dt.datetime.now(espn.EASTERN).date()
    current = espn.current_season(today)
    seasons = list(range(current - trade_train.formula_model.TRAIN_SEASONS, current))
    test, label = seasons[-1], trade_train.formula_model.label
    jobs = [(s, current, d, k) for s in seasons for d in trade_train.TEST_DAYS
            for k in range(LEAGUES)]
    with ProcessPoolExecutor(4) as pool:
        print("Looking at every trade…", flush=True)
        leagues = [x for found in pool.map(look, jobs) for x in found]
        learn, final = ([x for x in leagues if (x.season == test) == last] for last in (False, True))
        print(f"{sum(len(x.you) for x in leagues):,} trades in {len(leagues)} teams' lists. "
              "Choosing offers…", flush=True)
        weights = {c: learn_yes(learn, c) for c in CUTS}
        options = [(*limits, *cuts) for cuts in CUTS for limits in LIMITS]
        biggest = (.85, 1e9, 0.0, 0.0, 0.0)
        picks = {r: {x.job: shown(x, r, weights[r[2:]]) for x in learn} for r in options}
        need = defaultdict(set)
        for chosen in picks.values():
            for x in learn:
                need[x.job] |= {key(x, n) for n in chosen[x.job]}
        real = dict(zip(need, pool.map(really, [(j, sorted(t)) for j, t in need.items()])))
        graded = {r: grade(learn, real, picks[r]) for r in options}
        best = max(options, key=lambda r: graded[r]["score"])
        # Only now look at the last season.
        rules = {"Biggest win for you": (biggest, None), "Starting rules": (START, weights[START[2:]]),
                 "Learned rules": (best, weights[best[2:]])}
        picks = {name: {x.job: shown(x, r, w) for x in final} for name, (r, w) in rules.items()}
        need = defaultdict(set)
        for chosen in picks.values():
            for x in final:
                need[x.job] |= {key(x, n) for n in chosen[x.job]}
        real |= dict(zip(need, pool.map(really, [(j, sorted(t)) for j, t in need.items()])))
    tested = {name: grade(final, real, p) for name, p in picks.items()}
    start, won = tested["Starting rules"], tested["Learned rules"]
    wins = best != START and all(won[k] > start[k] for k in ("score", *PICKY))
    use, w = (best, weights[best[2:]]) if wins else (START, weights[START[2:]])

    def describe(r: tuple) -> str:
        lose = "any loss for them" if r[1] > 1e6 else f"they lose {r[1]:.0f} at most"
        return (f"at least {r[0]:.0%} fair, {lose}, streaks count {r[2]:.0%}, up to {r[3]:.0%} off "
                f"for missed games, {r[4]:.0%} off hurt players on hurting teams"
                + (f" ({r[4] + LONGER:.0%} if it's been a while)" if r[4] else ""))
    a, y, f = (np.concatenate(v) for v in zip(*(
        (features(x, fairness(x, use[2:])), x.yes.mean(1), x.you) for x in final)))
    guess = 1 / (1 + np.exp(-np.clip(a @ w, -30, 30)))
    lines = [
        "# Which trades get accepted?", "", f"Made by `accept.py` on {today}. Don't edit by hand.", "",
        "**The managers are made up.** What each trade gained comes from real games, but the chance "
        "of a yes is only as good as the guesses about how people judge trades.", "",
        f"Rules were chosen on {label(seasons[0])} to {label(seasons[-2])}, then tested once on "
        f"{label(test)}. Every number is points a week, averaged over the offers shown.", "",
        f"## {label(test)}", "",
        "| Rules | Offers a team | Promised | You really gained | Helped you | They really changed | "
        "Say yes | Gain × yes |", "|---|---|---|---|---|---|---|---|",
        *(f"| {n} | {g['offers']:.1f} | {g['promised']:+.1f} | {g['you']:+.1f} | {g['helped']:.0%} | "
          f"{g['them']:+.1f} | {g['yes']:.0%} | {g['score']:+.2f} |" for n, g in tested.items()), "",
        "Gain × yes, by how picky the managers are:", "",
        "| Rules | " + " | ".join(k.capitalize() for k in PICKY) + " |", "|---|---|---|---|",
        *(f"| {n} | " + " | ".join(f"{g[k]:+.2f}" for k in PICKY) + " |" for n, g in tested.items()),
        "", *(f"- **{n}:** {describe(r)}." for n, (r, _) in rules.items()), "",
        f"**The app uses the {'learned' if wins else 'starting'} rules**"
        + ("." if wins else ", because the learned ones didn't beat them for every kind of manager."),
        "", "## Best rules on the earlier seasons", "",
        "| Fair | They lose | Streaks | Missed games | Hurting teams | You | Say yes | Gain × yes |",
        "|---|---|---|---|---|---|---|---|",
        *(f"| {r[0]:.0%} | {'any' if r[1] > 1e6 else f'{r[1]:.0f}'} | {r[2]:.0%} | {r[3]:.0%} | "
          f"{r[4]:.0%} | {graded[r]['you']:+.1f} | {graded[r]['yes']:.0%} | {graded[r]['score']:+.2f} |"
          for r in sorted(options, key=lambda r: -graded[r]["score"])[:8]), "",
        f"Starting rules: {graded[START]['score']:+.2f}.", "",
        "## The chance of a yes", "",
        f"The app's short formula misses the made-up managers' answers by {np.abs(guess - y).mean():.0%} "
        f"on average in {label(test)}.", "",
        "| Label | Trades | The managers would say yes |", "|---|---|---|",
        *(f"| {name} | {m.sum():,} | {y[m].mean():.0%} |" for name, m in (
            ("Likely yes", guess >= trade_finder.LIKELY),
            ("Maybe", (guess < trade_finder.LIKELY) & (guess >= trade_finder.MAYBE)),
            ("Long shot", guess < trade_finder.MAYBE)) if m.any()), ""]
    text = "\n".join(lines)
    RESULTS.write_text(text)
    print(text)
    if save:
        rule = dict(zip(("fairness", "they_lose", "streak", "missed", "hurt_team"), use))
        rule["they_lose"] = min(rule["they_lose"], 1000.0)
        rule["hurt_longer"] = round(rule["hurt_team"] + LONGER * (rule["hurt_team"] > 0), 2)
        rule["yes"] = {k: round(float(v), 4) for k, v in zip(("base", "fairness", "them", "soon"), w)}
        assert set(rule) == set(asdict(trade_finder.RULES))
        RULES_FILE.write_text(json.dumps({"made_on": str(today), "learned": wins, "rules": rule},
                                         indent=2) + "\n")
        print(f"Saved to {RULES_FILE.relative_to(trade_train.ROOT)}.")


if __name__ == "__main__":
    main()
