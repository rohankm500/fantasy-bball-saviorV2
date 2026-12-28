"""Learns the best formula for judging trades, and tests it on what really happened.

    python tests/trade_model/train.py          test a new formula and write results.md
    python tests/trade_model/train.py --save   also give it to the app, if it wins

How it works
1. Go back to dates in past seasons. Describe each player using only what was known then.
2. Players: learn the weights that best guess what a player gives you for the rest of the season,
   counting games they miss as zero.
3. Trades: draft made-up leagues of real players and make thousands of ordinary trades. Learn how
   much of the change in your best lineups, and in all your players' points, really shows up.
4. Test: let the app's own trade finder suggest trades, and score them with the real games that
   followed. The score is the points a week the new lineup really scored, minus what the old lineup
   really would have scored. Formulas are tested on seasons later than the ones they learned from.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests" / "formula_model")]

import train as formula_model  # noqa: E402
from fantasy import espn, trade_finder  # noqa: E402
from fantasy.projection import MIN_GAMES, TRADE_TERMS, TYPICAL_RECENT, Tracker  # noqa: E402
from fantasy.team import Planner, best_lineup  # noqa: E402

FORMULA_FILE = ROOT / "fantasy" / "trade_formula.json"
HISTORY = ROOT / "track_record" / "trade_tests"
# The league everything is tested in: 11 teams, 10 starters and 3 on the bench.
TEAMS, ROSTER = 11, 13
SLOTS = {0: 1, 1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1, 11: 3}
LEARN_DAYS = range(20, 121, 10)   # days of games into a season to learn about players from
TEST_DAYS = (30, 55, 80)          # and to make trades on
THIS_SEASON_DAYS = (20, 30)       # there's less of it, so earlier
ENOUGH_DAYS = 50                  # of games in the current season, before testing on it
LEARN_LEAGUES = 5                 # made-up leagues per day, to learn about trades from
TEST_LEAGUES = 3                  # and to suggest trades in
MANAGERS = 2                      # teams per test league that look for trades
RANDOM_TRADES = 130               # ordinary trades per league
WORTH_ROSTERING = 200             # learn from this many of the best players each day
RECENTLY = 10                     # days; there are no old injury reports, so skip anyone away longer
PLAYOFFS_END = 7                  # fantasy seasons finish about this many days early
CHECK_SEASONS = 3
WORTH_KEEPING = 0.002
LINEUP_ONLY = {"lineup": 1.0, "points": 0.0}
VERSIONS = {"original": "Original", "season_average": "Season average", "learned": "Learned formula"}


@lru_cache(maxsize=2)
def history(season: int, current: int) -> tuple:
    nba, before = (formula_model.download(s, current) for s in (season, season - 1))
    logs = espn.score(nba, espn.DEFAULT_SCORING)
    return nba, logs, formula_model.totals(before, espn.DEFAULT_SCORING)


def last_day(nba: espn.NbaData, logs: pd.DataFrame) -> dt.date:
    """The end of the fantasy season, or the latest finished games if it isn't over."""
    return min(nba.schedule["date"].max() - dt.timedelta(PLAYOFFS_END), logs["date"].max())


def team_dates(schedule: pd.DataFrame, start: dt.date, end: dt.date) -> dict[int, list]:
    dates = defaultdict(list)
    for g in schedule[(schedule["date"] >= start) & (schedule["date"] <= end)].itertuples():
        dates[g.home].append(g.date)
        dates[g.away].append(g.date)
    return dates


def snapshot(tracker: Tracker, logs: pd.DataFrame, nba: espn.NbaData, start: dt.date,
             end: dt.date) -> pd.DataFrame:
    """Everyone's trade terms on one day, and what they really gave per team game afterward."""
    later = logs[(logs["date"] >= start) & (logs["date"] <= end)].groupby("id")["fp"].sum()
    left = {t: len(d) for t, d in team_dates(nba.schedule, start, end).items()}
    rows = [{"id": pid, **tracker.trade_terms(pid),
             "real": later.get(pid, 0.0) / max(left.get(tracker.team[pid], 0), 1)}
            for pid, games in tracker.games.items() if len(games) >= MIN_GAMES
            and (start - games[-1]["date"]).days <= RECENTLY]
    f = pd.DataFrame(rows)
    f["current"] = ((1 - TYPICAL_RECENT) * f["season_minutes"]
                    + TYPICAL_RECENT * f["recent_minutes"])
    return f.sort_values("current", ascending=False).reset_index(drop=True)


def replay(job: tuple[int, int]) -> dict[int, pd.DataFrame]:
    """Snapshots through one season, by day of games."""
    season, current = job
    nba, logs, last = history(season, current)
    end = last_day(nba, logs)
    tracker, found = Tracker(last), {}
    for n, (_, day) in enumerate(logs.groupby("period")):
        if n in LEARN_DAYS or n in TEST_DAYS or n in THIS_SEASON_DAYS:
            found[n] = snapshot(tracker, logs, nba, day["date"].iloc[0], end).assign(
                season=season, day=n, start=day["date"].iloc[0])
        tracker.add_day(day)
    return found


def learning_rows(days: dict[int, pd.DataFrame]) -> pd.DataFrame:
    return pd.concat([f.head(WORTH_ROSTERING) for n, f in days.items() if n in LEARN_DAYS])


def learn(rows: pd.DataFrame, names: list[str]) -> pd.Series:
    """Plain least squares. Trades add players up over many games, so averages matter here, and
    a season lost to injury should count in full."""
    w, *_ = np.linalg.lstsq(rows[names].to_numpy(), rows["real"].to_numpy(), rcond=None)
    return pd.Series(w, names)


def error(rows: pd.DataFrame, guess) -> float:
    """Typical miss, with bigger misses counting more (root mean square)."""
    return float(np.sqrt(np.mean((np.asarray(guess) - rows["real"].to_numpy()) ** 2)))


def apply(rows: pd.DataFrame, weights: pd.Series) -> np.ndarray:
    return rows[list(weights.index)].to_numpy() @ weights.to_numpy()


def choose(seasons: dict[int, pd.DataFrame], checks: list[int]) -> list[str]:
    """Drop the least useful ingredient until every one left earns its place."""
    def judge(names):
        return float(np.mean([error(seasons[c], apply(seasons[c], learn(earlier(seasons, c), names)))
                              for c in checks]))
    names, best = list(TRADE_TERMS), judge(list(TRADE_TERMS))
    while len(names) > 1:
        scores = {n: judge([m for m in names if m != n]) for n in names}
        weakest = min(scores, key=scores.get)
        print(f"  {len(names)} ingredients, miss {best:.4f}. Without {weakest}: "
              f"{scores[weakest]:.4f}")
        if scores[weakest] > best + WORTH_KEEPING:
            break
        names.remove(weakest)
        best = scores[weakest]
    return names


def earlier(seasons: dict[int, pd.DataFrame], season: int) -> pd.DataFrame:
    return pd.concat([f for s, f in seasons.items() if s < season])


def trees(rows: pd.DataFrame) -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(
        max_iter=120, learning_rate=0.05, max_leaf_nodes=8, min_samples_leaf=100,
        l2_regularization=5, random_state=0).fit(rows[list(TRADE_TERMS)], rows["real"])


class Actual:
    """Points a week a roster really scored. Each day starts the best lineup of everyone who
    really played, going by what was expected of them, not by what they ended up scoring."""

    def __init__(self, logs: pd.DataFrame, start: dt.date, end: dt.date, fits: dict,
                 expected: dict[int, float]) -> None:
        self.fits, self.expected, self.known = fits, expected, {}
        self.days = defaultdict(dict)
        for r in logs[(logs["date"] >= start) & (logs["date"] <= end)].itertuples():
            self.days[r.date][r.id] = r.fp
        self.weeks = len(self.days) / 7

    def points(self, roster: set[int]) -> float:
        key = frozenset(roster)
        if key not in self.known:
            total = 0.0
            for played in self.days.values():
                here = {p: self.expected[p] for p in key if p in played and p in self.expected}
                total += sum(played[p] for p in best_lineup(here, self.fits, SLOTS))
            self.known[key] = total / self.weeks
        return self.known[key]


def draft(players: list[int], value: dict[int, float], rng: random.Random) -> list[set[int]]:
    """A snake draft where managers roughly agree on who's good."""
    board = sorted(players, key=lambda p: -value[p] * rng.gauss(1, 0.10))
    rosters: list[set[int]] = [set() for _ in range(TEAMS)]
    for n in range(ROSTER):
        for team in range(TEAMS) if n % 2 == 0 else reversed(range(TEAMS)):
            rosters[team].add(board.pop(0))
    return rosters


def make_trades(job: tuple) -> list[dict]:
    """One made-up league. Every formula sees the same rosters, and every trade is scored the
    same way. Without weights for the trade formula, this only makes ordinary trades."""
    season, current, league, f, weights = job
    nba, logs, _ = history(season, current)
    start, day = f["start"].iloc[0], int(f["day"].iloc[0])
    end = last_day(nba, logs)
    rng = random.Random(1000 * season + 10 * day + league)
    info = nba.players.set_index("id")
    f = f[f["id"].isin(info.index)]
    fits = {p: tuple(info.at[p, "slots"]) for p in f["id"]}
    team_on = logs[logs["date"] < start].groupby("id")["team"].last()
    dates = team_dates(nba.schedule, start, end)
    common = dict(zip(f["id"], f["current"]))
    rosters = draft(list(f["id"]), common, rng)
    rostered = set().union(*rosters)
    actual = Actual(logs, start, end, fits, common)

    def planner_for(column: str) -> tuple[Planner, dict[int, float]]:
        points = {p: max(float(v), 0.1) for p, v in zip(f["id"], f[column])}
        days = defaultdict(dict)
        for p in f["id"]:
            for d in dates[team_on[p]]:
                days[d][p] = points[p]
        return Planner(dict(days), fits, SLOTS), points

    free = sorted(set(f["id"]) - rostered, key=common.get, reverse=True)[:30]
    learned, _ = planner_for("learned")
    sides = [trade_finder.Side(learned, r, free, weights or LINEUP_ONLY) for r in rosters]
    base = {"season": season, "day": day, "league": league}

    def row(kind: str, side: trade_finder.Side, gives: frozenset, gets: frozenset, **more) -> dict:
        after, *_ = side.after(gives, gets, exact=kind != "ordinary")
        parts = side.parts(side.roster, after)
        return {**base, "kind": kind, **parts, **more,
                "guess": sum(side.weights[k] * v for k, v in parts.items()),
                "real": actual.points(after) - actual.points(side.roster)}

    out = []
    while len(out) < RANDOM_TRADES:
        a, b = rng.sample(range(TEAMS), 2)
        gives, gets = (frozenset(rng.sample(sorted(rosters[t]), rng.choice((1, 2)))) for t in (a, b))
        if 0.5 < sum(common[p] for p in gives) / sum(common[p] for p in gets) < 2:
            out.append(row("ordinary", sides[a], gives, gets, version="ordinary"))
    if not weights:
        return out

    looks, averages = planner_for("season_average")
    old, old_points = planner_for("current")
    fair = trade_finder.trade_values(looks, rostered, free, averages)    # how it looks to them
    setups = {"original": (old, LINEUP_ONLY,
                           trade_finder.trade_values(old, rostered, free, old_points)),
              "season_average": (looks, weights, fair), "learned": (learned, weights, fair)}
    for me in rng.sample(range(TEAMS), MANAGERS):
        others = {t: r for t, r in enumerate(rosters) if t != me}
        for version, (planner, w, values) in setups.items():
            side = trade_finder.Side(planner, rosters[me], free, w)
            found = trade_finder.find(planner, rosters[me], others, free, values, weights=w)
            for idea in found.small + found.both:
                out += [row("suggested", side, o.gives, o.gets, version=version, step=step)
                        for step, o in enumerate(idea.offers)]
    return out


def learn_trades(ordinary: pd.DataFrame) -> dict[str, float]:
    names = ["lineup", "points"]
    w, *_ = np.linalg.lstsq(ordinary[names].to_numpy(), ordinary["real"].to_numpy(), rcond=None)
    return dict(zip(names, map(float, w)))


def spread(f: pd.DataFrame, column: str) -> tuple[float, float]:
    """The average, and its standard error. Trades in one league share players, and leagues on
    one day share games, so each day of a season only counts once."""
    days = f.groupby(["season", "day"])[column].mean()
    return float(days.mean()), float(days.std() / len(days) ** 0.5) if len(days) > 1 else 0.0


def trade_table(f: pd.DataFrame) -> list[str]:
    lines = ["| Trades | Tried | Promised | Really gained | Helped |", "|---|---|---|---|---|"]
    for key, name in {**VERSIONS, "ordinary": "Random trades"}.items():
        g = f[f["version"] == key]
        real, unsure = spread(g, "real")
        promised = "–" if key == "ordinary" else f"{spread(g, 'guess')[0]:+.1f}"
        lines.append(f"| {name} | {len(g):,} | {promised} | {real:+.1f} ± {unsure:.1f} | "
                     f"{100 * (g['real'] > 0).mean():.0f}% |")
    return lines


def main() -> None:
    args = argparse.ArgumentParser(description="Learn the trade formula.")
    args.add_argument("--save", action="store_true", help="give the formula to the app if it wins")
    save = args.parse_args().save
    today = dt.datetime.now(espn.EASTERN).date()
    current = espn.current_season(today)
    done = list(range(current - formula_model.TRAIN_SEASONS, current))
    checks, label = done[-CHECK_SEASONS:], formula_model.label

    with ProcessPoolExecutor(4) as pool:
        print("Replaying seasons…", flush=True)
        list(pool.map(formula_model.download, [done[0] - 1, *done], [current] * (len(done) + 1)))
        days = dict(zip([*done, current], pool.map(replay, [(s, current) for s in [*done, current]])))
        rows = {s: learning_rows(days[s]) for s in done}
        print("Choosing what describes a player…", flush=True)
        names = choose(rows, checks)

        print("Making ordinary trades…", flush=True)
        jobs = []
        for s in done:      # each season's players are judged by weights from the other seasons
            w = learn(pd.concat([rows[o] for o in done if o != s]), names)
            for n in TEST_DAYS:
                f = days[s][n].assign(learned=lambda f, w=w: apply(f, w))
                jobs += [(s, current, k, f, None) for k in range(LEARN_LEAGUES)]
        ordinary = pd.DataFrame([r for out in pool.map(make_trades, jobs) for r in out])

        print("Suggesting trades and scoring them…", flush=True)
        jobs = []
        tests = {s: TEST_DAYS for s in checks}
        if len(history(current, current)[1]["period"].unique()) >= ENOUGH_DAYS:
            tests[current] = THIS_SEASON_DAYS
        for s, when in tests.items():
            w, t = learn(earlier(rows, s), names), learn_trades(ordinary[ordinary["season"] < s])
            for n in when:
                f = days[s][n].assign(learned=lambda f, w=w: apply(f, w))
                jobs += [(s, current, 100 + k, f, t) for k in range(TEST_LEAGUES)]
        trades = pd.DataFrame([r for out in pool.map(make_trades, jobs, chunksize=1) for r in out])

    past, now = trades[trades["season"] != current], trades[trades["season"] == current]
    weights, mix = learn(pd.concat(rows.values()), names), learn_trades(ordinary)
    usual = float(learn(pd.concat(rows.values()), ["current"]).iloc[0])
    players = []
    for c in checks:
        before, f = earlier(rows, c), rows[c]
        scaled = {k: apply(f, learn(before, [k])) for k in ("season_average", "current")}
        players.append((c, *(error(f, g) for g in (
            scaled["season_average"], scaled["current"], apply(f, learn(before, names)),
            trees(before).predict(f[list(TRADE_TERMS)])))))

    real = {v: spread(past[past["version"] == v], "real") for v in VERSIONS}
    by_season = past[past["version"] == "learned"].groupby("season")["real"].mean()
    wins = (real["learned"][0] > max(real["original"][0], 0) + real["learned"][1]
            and (by_season > 0).all() and all(p[3] < p[2] for p in players))
    disagree = ordinary[(ordinary["lineup"] > 5) & (ordinary["points"] < 0)]
    agree = ordinary[(ordinary["lineup"] > 5) & (ordinary["points"] > 5)]
    first, last = label(done[0]), label(done[-1])
    lines = [
        "# Results", "", f"Made by `train.py` on {today}. Don't edit by hand.", "",
        "Every number is fantasy points a week for your lineup: what it really scored after the "
        "trade, minus what your old lineup really would have scored. The trades are the ones the "
        "app would show, so they also had to look good enough to the other team.", "",
        "## Do the suggested trades work?", "",
        f"{label(checks[0])} to {label(checks[-1])}, each judged by formulas that only learned from "
        "earlier seasons.", "", *trade_table(past), "",
        "- **Original:** the app's first formula. It only counted lineup points and assumed "
        "everyone plays every game.",
        "- **Season average:** the learned mix below, but guessing with season averages.",
        "- **Random trades:** any two teams swapping one or two players of similar value.",
        "- The ± is the standard error. The true average is probably within about twice that.", "",
        "The learned formula by season: "
        + ", ".join(f"{label(s)} {v:+.1f}" for s, v in by_season.items()) + ".", ""]
    if len(now):
        lines += [f"### {label(current)} so far", "",
                  f"Trades made {THIS_SEASON_DAYS[0]} and {THIS_SEASON_DAYS[1]} game days in, scored "
                  "on the games since. Only two days, so this is a rough check.", "",
                  *trade_table(now), ""]
    lines += [
        "## The formula", "", f"Learned from {first} to {last}.", "",
        "**1. What a player gives you per team game,** counting missed games as zero:", "",
        "| Ingredient | Weight |", "|---|---|",
        *(f"| {TRADE_TERMS[k]} | {v:.3f} |" for k, v in weights.items()), "",
        "**2. What a trade gives you a week:**", "", "| Ingredient | Weight |", "|---|---|",
        f"| Change in your best lineups | {mix['lineup']:.3f} |",
        f"| Change in all your players' points | {mix['points']:.3f} |", "",
        "## What the trades showed", "", f"From {len(ordinary):,} ordinary trades:", "",
        f"- When the lineup got better but you gave up more points in total, you really gained "
        f"{spread(disagree, 'real')[0]:+.1f} ± {spread(disagree, 'real')[1]:.1f} ({len(disagree)} "
        "trades).",
        f"- When both got better, you really gained {spread(agree, 'real')[0]:+.1f} ± "
        f"{spread(agree, 'real')[1]:.1f} ({len(agree):,} trades).", "",
        "## Guessing a player's rest of the season", "",
        "The typical miss in points per team game, with big misses counting more. Lower is better. "
        "Every version is scaled for missed games.", "",
        "| Season | Season average | Original | Learned | Decision trees |", "|---|---|---|---|---|",
        *(f"| {label(c)} | {a:.2f} | {b:.2f} | {d:.2f} | {e:.2f} |" for c, a, b, d, e in players),
        ""]
    text = "\n".join(lines)
    (HERE / "results.md").write_text(text)
    HISTORY.mkdir(parents=True, exist_ok=True)
    (HISTORY / f"{today}.md").write_text(text)
    print(text)
    if not wins:
        print("Not saved: it didn't clearly beat the original.")
    elif save:
        FORMULA_FILE.write_text(json.dumps({
            "trained_on": [done[0], done[-1]], "trade": {k: round(v, 3) for k, v in mix.items()},
            "players": {k: round(float(v), 4) for k, v in weights.items()},
            "usual": round(usual, 3)}, indent=2) + "\n")
        print(f"Saved to {FORMULA_FILE.relative_to(ROOT)}. The app uses it from now on.")
    else:
        print("Run again with --save to give this formula to the app.")


if __name__ == "__main__":
    main()
