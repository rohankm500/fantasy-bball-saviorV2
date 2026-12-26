"""Lineups, moves and trades, checked against every possible answer or by hand."""
import datetime as dt
import itertools
import random

from fantasy.espn import League
from fantasy.team import OPEN_SPOT, Planner, best_lineup

DAY = dt.date(2026, 1, 1)


def brute_force(points, fits, slots):
    seats = [s for s, n in slots.items() for _ in range(n)]
    seats += [None] * len(points)                 # sitting on the bench
    return max(sum(points[p] for p, s in zip(points, seating) if s is not None)
               for seating in set(itertools.permutations(seats, len(points)))
               if all(s is None or s in fits[p] for p, s in zip(points, seating)))


def test_lineup_is_always_the_best_one():
    rng = random.Random(3)
    for _ in range(60):
        slots = {0: 1, 1: 1, 5: rng.randint(0, 1), 11: 1}
        points = {p: rng.randint(1, 40) for p in range(1, 6)}
        fits = {p: tuple(rng.sample([0, 1, 5, 11], rng.randint(1, 3))) for p in points}
        lineup = best_lineup(points, fits, slots)
        assert all(s in fits[p] for p, s in lineup.items())
        assert all(list(lineup.values()).count(s) <= n for s, n in slots.items())
        assert sum(points[p] for p in lineup) == brute_force(points, fits, slots)


def planner(**days):
    """One spot for a guard (0) and one for a center (4)."""
    fits = {1: (0,), 2: (4,), 3: (0,), 4: (4,), 5: (0,)}
    return Planner({DAY + dt.timedelta(int(d[1:])): p for d, p in days.items()}, fits, {0: 1, 4: 1})


def test_a_pickup_who_would_sit_on_the_bench_is_worth_nothing():
    p = planner(d0={1: 30, 2: 20, 3: 25})
    assert p.moves({1, 2}, [3], [OPEN_SPOT])[0].gain == 0
    p = planner(d0={1: 30, 2: 20}, d1={3: 25})      # but they play on a day you have nobody
    assert p.moves({1, 2}, [3], [OPEN_SPOT])[0].gain == 25


def test_moves_pick_the_right_drop_and_plans_dont_double_count():
    p = planner(d0={1: 31, 2: 20}, d1={2: 10, 3: 25, 5: 24})
    best = p.moves({1, 2}, [3], [1, 2])[0]
    assert (best.drop, best.gain) == (2, 25 - 30)     # dropping 1 costs even more
    plan = p.plan({1, 2}, [3, 5], [OPEN_SPOT], most=5, worth=1)
    assert [(m.add, m.gain) for m in plan] == [(3, 25)]   # 5 plays the same spot on the same day


def test_slots_used_by_started_games():
    p = Planner({DAY: {1: 30, 2: 20}}, {1: (0,), 2: (4,)}, {0: 1, 4: 1}, {DAY: {0: 0, 4: 1}})
    assert p.total({1, 2}) == 20


def test_uneven_trades_keep_rosters_the_same_size():
    p = planner(d0={1: 30, 2: 20, 3: 25, 4: 5, 5: 10})
    after, added, dropped = p.after_trade({1, 2}, {1, 2}, {3}, [4, 5])
    assert (after, added, dropped) == ({3, 4}, [4], [])   # 5 scores more, but would sit
    after, added, dropped = p.after_trade({1, 4}, {1}, {2, 3}, [])
    assert (after, added, dropped) == ({2, 3}, [], [4])


def test_roster_size_leaves_out_injured_reserve():
    league = League("x", {}, {}, {}, {0: 1, 7: 0, 11: 3, 12: 3, 13: 2})
    assert league.roster_size == 7 and league.starters == {0: 1, 11: 3}
