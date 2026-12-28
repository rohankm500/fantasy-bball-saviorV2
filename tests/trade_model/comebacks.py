"""How much do players give after missing nearly all season so far?

Finds players in past seasons who came back from a long absence with under MIN_GAMES played, and
compares the rest of their season with last season's average. The COMEBACK numbers in
fantasy/projection.py come from here.

    python tests/trade_model/comebacks.py
"""
import importlib.util
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
_spec = importlib.util.spec_from_file_location("trade_train", HERE / "train.py")
trade_train = importlib.util.module_from_spec(_spec)
sys.modules["trade_train"] = trade_train
_spec.loader.exec_module(trade_train)

from fantasy.projection import (COMEBACK, COMEBACK_GAME, HEALTHY, LAST_SEASON_GAMES,  # noqa: E402
                                LAST_SEASON_WORTH, MIN_GAMES, TRADE, Tracker)

SEASONS = range(2022, 2027)
CURRENT = 2027
MISSED = 5          # team games in a row
GAMES_LEFT = 20     # enough to judge the rest of the season by
WARM_UP = 10        # days of games before anyone counts as late
GOOD = 22           # points a game, about what gets someone rostered


def comebacks(season: int) -> pd.DataFrame:
    """Every such return in a season, and every tenth day of healthy players to compare."""
    nba, logs, last = trade_train.history(season, CURRENT)
    end = trade_train.last_day(nba, logs)
    dates = {t: sorted(set(g["date"])) for t, g in logs.groupby("team")}
    played = {p: g[g["date"] <= end] for p, g in logs.groupby("id")}
    tracker, rows = Tracker(last), []
    for n, (_, day) in enumerate(logs.groupby("period")):
        date = day["date"].iloc[0]
        if date > end:
            break
        for r in day.itertuples() if n >= WARM_UP else ():
            games = tracker.games.get(r.id, [])
            gp, _, points = last.get(r.id, (0, 0, 0))
            left = sum(date <= d <= end for d in dates[r.team])
            missed = sum(d < date and (not games or d > games[-1]["date"]) for d in dates[r.team])
            back = len(games) < MIN_GAMES and missed >= MISSED and gp >= LAST_SEASON_GAMES
            healthy = len(games) >= MIN_GAMES and missed == 0 and n % 10 == 0
            if left < GAMES_LEFT or not (back or healthy):
                continue
            later = played[r.id].loc[played[r.id]["date"] >= date, "fp"]
            now = [g["fp"] for g in games]
            rows.append({"season": season, "id": r.id, "back": back, "games": len(now),
                         "now": sum(now), "last": points / gp if back else np.mean(now),
                         "per_team_game": later.sum() / left, "per_game": later.mean()})
        tracker.add_day(day)
    return pd.DataFrame(rows)


def scale(x: pd.Series, y: pd.Series) -> float:
    return float((x * y).sum() / (x ** 2).sum())


def miss(rows: pd.DataFrame, guess: pd.Series, real: str) -> float:
    """Typical miss when each season's scale comes only from the other seasons."""
    errors = []
    for s in rows["season"].unique():
        test = rows["season"] == s
        errors += list(rows.loc[test, real]
                       - scale(guess[~test], rows.loc[~test, real]) * guess[test])
    return float(np.sqrt(np.mean(np.square(errors))))


def main() -> None:
    with ProcessPoolExecutor(4) as pool:
        rows = pd.concat(pool.map(comebacks, SEASONS), ignore_index=True)
    rows = rows[rows["last"] >= GOOD]
    back, healthy = rows[rows["back"]], rows[~rows["back"]]
    print(f"{len(back)} comebacks, {back['id'].nunique()} players, {len(SEASONS)} seasons")
    print(f"Healthy players give {scale(healthy['last'], healthy['per_team_game']):.2f} of their "
          f"average per team game (the app uses {HEALTHY})")
    old = np.sqrt(np.mean((back["per_team_game"] - TRADE["usual"] * back["last"]) ** 2))
    print(f"Going by last season alone, unmarked: missed by {old:.2f}")
    for worth in (3, LAST_SEASON_WORTH, 8, 20):
        mixed = (worth * back["last"] + back["now"]) / (worth + back["games"])
        print(f"Last season worth {worth:2d} games: {scale(mixed, back['per_team_game']):.2f} per "
              f"team game (missed by {miss(back, mixed, 'per_team_game'):.2f}), "
              f"{scale(mixed, back['per_game']):.2f} per game played")
    print(f"The app uses {LAST_SEASON_WORTH} games, {COMEBACK} and {COMEBACK_GAME}")


if __name__ == "__main__":
    main()
