"""Learns the app's projection formula from past NBA seasons.

    python tests/formula_model/train.py          test a new formula and write results.md
    python tests/formula_model/train.py --save   also give it to the app, if it wins

How it works
1. Replay past seasons day by day, so each game is described only by what was known before it.
2. Learn the weight for each ingredient that gives the smallest average miss. Drop ingredients
   that don't help. This is judged on seasons later than the ones it learned from.
3. Learn final weights from every finished season, then check them on the current season, which
   had no part in steps 1 and 2.
4. Learn the 80% range: the low and high ends that 10% of games fall below and above.
5. Train a stronger model (decision trees) on the same games. It can't be written as a formula,
   but it shows how much accuracy the formula is leaving behind.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from fantasy import backtest, espn  # noqa: E402
from fantasy.projection import TERMS, project, range_parts, terms  # noqa: E402

FORMULA_FILE = ROOT / "fantasy" / "learned_formula.json"
DATA = HERE / "data"
TRAIN_SEASONS = 5
CHECK_SEASONS = 3        # how many finished seasons to judge ingredients on
WORTH_KEEPING = 0.001    # an ingredient must lower the average miss by this much
PICKUP_LIMIT = 25        # season averages under this are typical of free agents
ENOUGH_GAMES = 1000
RANGE_GROUPS = [(-99, 15), (15, 25), (25, 40), (40, 999)]
NOT_FEATURES = {"id", "period", "actual"}
# A different style of league, to check that the weights carry over.
OTHER_SCORING = {espn.PTS: 1, espn.REB: 1.2, espn.AST: 1.5, espn.STL: 3, espn.BLK: 3, espn.TO: -1}


def download(season: int, current: int) -> espn.NbaData:
    """Finished seasons never change, so they are kept on disk."""
    file = DATA / f"{season}.pkl"
    if season < current and file.exists():
        return pickle.loads(file.read_bytes())
    nba = espn.fetch_nba(season)
    if season < current:
        DATA.mkdir(exist_ok=True)
        file.write_bytes(pickle.dumps(nba))
    return nba


def totals(nba: espn.NbaData, scoring: dict) -> dict[int, tuple]:
    """Games, minutes and fantasy points. ESPN only sends these for the season just before
    the current one, so for older seasons they are added up from the games."""
    g = espn.score(nba, scoring).groupby("id").agg(gp=("fp", "size"), m=("min", "sum"),
                                                   fp=("fp", "sum"))
    return dict(zip(g.index, zip(g["gp"], g["m"], g["fp"])))


def load(job: tuple[int, int, dict]) -> pd.DataFrame:
    season, current, scoring = job
    nba, before = download(season, current), download(season - 1, current)
    rows = backtest.replay(espn.score(nba, scoring), totals(before, scoring))
    return rows.drop(columns="home").assign(home_game=rows["home"], **terms(rows))


def learn(rows: pd.DataFrame, names: list[str]) -> pd.Series:
    """Weights with the smallest average miss: least squares, repeated with big misses
    counted less each time until it settles."""
    x, y = rows[names].to_numpy(), rows["actual"].to_numpy()
    w, pull = np.zeros(len(names)), np.ones(len(y))
    for _ in range(100):
        pulled = x.T * pull
        new = np.linalg.solve(pulled @ x, pulled @ y)
        done, w = np.abs(new - w).max() < 1e-4, new
        if done:
            break
        pull = 1 / np.maximum(np.abs(y - x @ w), 0.1)
    return pd.Series(w, names)


def apply(rows: pd.DataFrame, weights: pd.Series) -> np.ndarray:
    return rows[list(weights.index)].to_numpy() @ weights.to_numpy()


def learn_range(rows: pd.DataFrame, weights: pd.Series) -> dict[str, dict[str, float]]:
    """How far below and above the projection the 80% range should reach."""
    guess = pd.Series(apply(rows, weights), rows.index)
    parts = range_parts(rows, guess)
    x, y = parts.to_numpy(), (rows["actual"] - guess).to_numpy()
    out = {}
    for end, share in (("low", 0.1), ("high", 0.9)):
        w, pull = np.zeros(x.shape[1]), np.ones(len(y))
        for _ in range(300):
            pulled = x.T * pull
            new = np.linalg.solve(pulled @ x, pulled @ y)
            done, w = np.abs(new - w).max() < 1e-4, new
            if done:
                break
            off = y - x @ w
            pull = np.where(off > 0, share, 1 - share) / np.maximum(np.abs(off), 0.05)
        out[end] = dict(zip(parts, w))
    return out


def covered(rows: pd.DataFrame, guess, spread: dict) -> pd.Series:
    guess = pd.Series(np.asarray(guess), rows.index)
    parts = range_parts(rows, guess)
    low, high = (guess + sum(spread[e][k] * parts[k] for k in parts) for e in ("low", "high"))
    return rows["actual"].between(low, high)


def range_report(rows: pd.DataFrame, train: pd.DataFrame, names: list[str], name: str) -> str:
    """A table row: how often the real score landed in the range, overall and by projection."""
    weights = learn(train, names)
    spread, guess = learn_range(train, weights), apply(rows, weights)
    hit = covered(rows, guess, spread)
    groups = [hit[(guess >= a) & (guess < b)].mean() for a, b in RANGE_GROUPS]
    original = covered(rows, project(rows.assign(home=rows["home_game"]))["projection"], spread)
    return f"| {name} | {hit.mean():.0%} | " + " | ".join(
        f"{g:.0%}" for g in groups) + f" | {original.mean():.0%} |"


def miss(rows: pd.DataFrame, guess) -> float:
    return float(np.abs(np.asarray(guess) - rows["actual"].to_numpy()).mean())


def choose(games: dict[int, pd.DataFrame], checks: list[int]) -> list[str]:
    """Drop the least useful ingredient until every one left earns its place."""
    def judge(names: list[str]) -> float:
        return float(np.mean([miss(games[c], apply(games[c], learn(before(games, c), names)))
                              for c in checks]))
    names = list(TERMS)
    best = judge(names)
    while len(names) > 1:
        scores = {n: judge([m for m in names if m != n]) for n in names}
        weakest = min(scores, key=scores.get)
        print(f"  {len(names)} ingredients, miss {best:.4f}. "
              f"Without {weakest}: {scores[weakest]:.4f}")
        if scores[weakest] > best + WORTH_KEEPING:
            break
        names.remove(weakest)
        best = scores[weakest]
    return names


def before(games: dict[int, pd.DataFrame], season: int) -> pd.DataFrame:
    return pd.concat([f for s, f in games.items() if s < season])


def trees(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    def table(f):
        return f.drop(columns=list(NOT_FEATURES)).astype(float)
    model = HistGradientBoostingRegressor(
        loss="absolute_error", max_iter=250, learning_rate=0.04, max_leaf_nodes=15,
        min_samples_leaf=150, l2_regularization=5, max_features=0.5, random_state=0)
    return model.fit(table(train), train["actual"]).predict(table(test))


def top_five(rows: pd.DataFrame, guess) -> float:
    """What the five best-looking pickups each day really scored, on average."""
    f = rows.assign(guess=np.asarray(guess))[rows["season"] < PICKUP_LIMIT]
    f = f[f.groupby("period")["id"].transform("size") >= 20]
    best = f.sort_values("guess", ascending=False).groupby("period").head(5)
    return float(best.groupby("period")["actual"].mean().mean())


def report(games: dict[int, pd.DataFrame], season: int, names: list[str]) -> list[dict]:
    train, test = before(games, season), games[season]
    guesses = {"Season average": test["season"], "Original formula": project(test)["projection"],
               "Learned formula": apply(test, learn(train, names)),
               "Decision trees": trees(train, test)}
    return [{"season": season, "version": k, "miss": miss(test, g),
             "pickups": miss(test[test["season"] < PICKUP_LIMIT],
                             np.asarray(g)[test["season"] < PICKUP_LIMIT]),
             "top5": top_five(test, g)} for k, g in guesses.items()]


def label(season: int) -> str:
    return f"{season - 1}-{season % 100:02d}"


def main() -> None:
    args = argparse.ArgumentParser(description="Learn the projection formula.")
    args.add_argument("--save", action="store_true", help="give the formula to the app if it wins")
    save = args.parse_args().save

    today = dt.datetime.now(espn.EASTERN).date()
    current = espn.current_season(today)
    done = list(range(current - TRAIN_SEASONS, current))
    with ProcessPoolExecutor(4) as pool:
        print("Getting past seasons from ESPN…")
        list(pool.map(download, range(done[0] - 1, current), [current] * (TRAIN_SEASONS + 1)))
        print("Replaying them…")
        standard = pool.map(load, [(s, current, espn.DEFAULT_SCORING) for s in [*done, current]])
        other = pool.submit(load, (current - 1, current, OTHER_SCORING))
        games, other = dict(zip([*done, current], standard)), other.result()

    finished = {s: games[s] for s in done}
    checks = done[-CHECK_SEASONS:]
    print("Choosing ingredients…", flush=True)
    names = choose(finished, checks)
    weights = learn(pd.concat(finished.values()), names)
    tested = checks + ([current] if len(games[current]) >= ENOUGH_GAMES else [])
    print("Testing, and training the trees to compare…", flush=True)
    table = pd.DataFrame([r for season in tested for r in report(games, season, names)])

    by = table.pivot(index="season", columns="version", values="miss")
    wins = bool((by["Learned formula"] < by["Original formula"]).all())
    everything = pd.concat(finished.values())
    spread = learn_range(everything, weights)
    carried = learn(before(finished, current - 1), names)
    lines = [
        "# Results", "", f"Made by `train.py` on {today}. Don't edit by hand.", "",
        "Each season was predicted by a model that only learned from earlier seasons."
        + (f" {label(current)} (so far) also had no part in choosing the ingredients."
           if current in tested else ""), "",
        "- **Average miss:** fantasy points away from the real result. Lower is better.",
        f"- **Pickups:** the same, for players averaging under {PICKUP_LIMIT}.",
        "- **Top 5:** what the five highest-projected pickups each day really scored. "
        "Higher is better.", "",
        "| Season | Version | Average miss | Pickups | Top 5 |", "|---|---|---|---|---|",
        *(f"| {label(r.season)} | {r.version} | {r.miss:.2f} | {r.pickups:.2f} | {r.top5:.1f} |"
          for r in table.itertuples()), "",
        "## The formula", "",
        f"Learned from {label(done[0])} to {label(done[-1])}: {len(pd.concat(finished.values())):,} "
        "games. Multiply each ingredient by its weight and add them up.", "",
        "| Ingredient | Weight |", "|---|---|", *(f"| {TERMS[k]} | {v:.3f} |" for k, v in weights.items()),
        "", "## The 80% range", "",
        "How often the real score landed inside the range, which should be 80%. Each season used a "
        "range learned from earlier seasons.", "",
        "| Season | All | Under 15 projected | 15 to 25 | 25 to 40 | 40+ | With the original formula |",
        "|---|---|---|---|---|---|---|",
        *(range_report(games[s], before(games, s), names, label(s)) for s in tested),
        range_report(other, before(finished, current - 1), names,
                     f"{label(current - 1)}, other scoring"), "",
        "Low end = projection " + " ".join(f"{v:+.3f} × {k}" for k, v in spread["low"].items())
        + ". High end = projection " + " ".join(f"{v:+.3f} × {k}" for k, v in spread["high"].items())
        + ". Swing is the square root of the projection times how much scores jump around under the "
        "league's scoring rules.",
        "", "## Other scoring rules", "",
        f"The same weights on {label(current - 1)} with different scoring (no shooting stats, fewer "
        f"points for steals and blocks): original formula {miss(other, project(other)['projection']):.2f}, "
        f"learned formula {miss(other, apply(other, carried)):.2f}. "
        "The weights came from standard scoring and earlier seasons.", ""]
    (HERE / "results.md").write_text("\n".join(lines))
    print("\n".join(lines))
    if not wins:
        print("Not saved: it didn't beat the original formula in every season.")
    elif save:
        FORMULA_FILE.write_text(json.dumps(
            {"trained_on": [done[0], done[-1]],
             "weights": {k: round(float(v), 4) for k, v in weights.items()},
             "range": {end: {k: round(float(v), 4) for k, v in w.items()}
                       for end, w in spread.items()}}, indent=2) + "\n")
        print(f"Saved to {FORMULA_FILE.relative_to(ROOT)}. The app uses it from now on.")
    else:
        print("Run again with --save to give this formula to the app.")


if __name__ == "__main__":
    main()
