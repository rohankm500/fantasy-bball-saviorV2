import datetime as dt

import pytest

from fantasy.team import Planner
from fantasy.trade_finder import (MIN_GAIN, OPENING_ASK, OPENING_FAIRNESS, STEP, Offer, Side,
                                  checkup, find, ladder, trade_values)

G, C = (0, 11), (4, 11)     # a guard and a center, who both fit the one UTIL spot
SLOTS = {0: 1, 4: 1, 11: 1}


def season(points, fits, days=14):
    """Everyone plays every day."""
    return Planner({dt.date(2026, 1, 1) + dt.timedelta(n): dict(points) for n in range(days)},
                   fits, SLOTS)


# Team 1 has three guards and no center, team 2 has three centers and no guard.
POINTS = {1: 40, 2: 38, 3: 36, 11: 40, 12: 38, 13: 36, 90: 12, 91: 10}
FITS = {p: G for p in (1, 2, 3, 90)} | {p: C for p in (11, 12, 13, 91)}
MINE, THEIRS, FREE = {1, 2, 3}, {11, 12, 13}, [90, 91]


def test_values():
    p = season(POINTS, FITS)
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    assert v[1] == v[11] == 100                                   # the best is always 100
    assert v[3] == pytest.approx(100 * (36 - 11) / (40 - 11))     # over an average free agent
    hurt = Planner({d: {**x, 90: 0.0 if n < 13 else 50.0} for n, (d, x) in
                    enumerate(p.days.items())}, FITS, SLOTS)
    assert trade_values(hurt, MINE, FREE, {**POINTS, 90: 50})[3] < 100   # doesn't blow up the floor


def test_trades_between_teams_that_need_each_other():
    p = season(POINTS, FITS)
    # Only two guards fit a lineup, so swapping a guard for a center helps both.
    me = Side(p, MINE, [])
    assert me.change(frozenset({3}), frozenset({13})) == pytest.approx(36 * 7)
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    ideas = find(p, MINE, {2: THEIRS}, FREE, v)
    assert ideas
    for idea in ideas:
        assert idea.target in THEIRS and 2 <= len(idea.offers) <= 3
        for o in idea.offers:
            assert o.gives <= MINE and o.gets <= THEIRS and o.you >= MIN_GAIN
            paid, got = (sum(v[x] for x in side) for side in (o.gives, o.gets))
            assert o.fairness == pytest.approx(paid / got)
    assert all(3 not in o.gives for i in find(p, MINE, {2: THEIRS}, FREE, v, keep=[3])
               for o in i.offers)


def test_no_trade_when_nothing_helps():
    p = season(POINTS, FITS)
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    assert find(p, {1, 11, 2}, {2: {12, 13, 3}}, FREE, v, keep=[1, 11, 2]) == []
    assert find(p, MINE, {2: set()}, FREE, v) == []


def test_uneven_trades_keep_rosters_the_same_size():
    me = Side(season(POINTS, FITS), MINE, FREE)
    roster, added, dropped = me.after(frozenset({2, 3}), frozenset({11}))
    assert (roster, added, dropped) == ({1, 11, 90}, (90,), ())
    roster, added, dropped = me.after(frozenset({1}), frozenset({11, 12}))
    assert len(roster) == 3 and not added and set(dropped) <= {2, 3}


def test_a_pickup_fills_the_hole_the_trade_leaves():
    # Trading both centers for a guard leaves no center, so the worse free agent is the better fit.
    me = Side(season(POINTS | {90: 30, 91: 25}, FITS | {1: (0,), 3: (0,), 90: (0,)}),
              {1, 11, 12}, [90, 91])
    assert me.after(frozenset({11, 12}), frozenset({3}))[1] == (91,)


def test_no_credit_for_a_pickup_you_could_make_anyway():
    # Player 3 never plays and a free center is great. Trading 2 and 3 for 12 opens a spot for
    # that center, but dropping 3 for him does too.
    points = POINTS | {3: 1, 91: 30}
    me = Side(season(points, FITS), MINE, [91])
    without_trade = 40 + 38 + 30
    assert me.before((91,)) == without_trade * 14
    assert me.change(frozenset({2, 3}), frozenset({12})) == pytest.approx(
        (40 + 38 + 30 - without_trade) * 7)


def offer(you, them, fairness):
    return Offer(frozenset({1}), frozenset({11}), you, them, fairness)


def test_offers_get_fairer_and_you_always_gain():
    steps = ladder([offer(20, -3, .86), offer(18, -4, .95), offer(12, 2, .97), offer(11, 1, 1.0),
                    offer(6, 5, 1.1), offer(30, -20, .9), offer(40, 5, .5), offer(-2, 30, 1.4)])
    assert [(o.you, o.them) for o in steps] == [(20, -3), (12, 2), (6, 5)]
    assert steps[0].fairness >= OPENING_FAIRNESS and steps[0].them >= -OPENING_ASK
    assert all(b.fairness - a.fairness >= STEP - 1e-9 for a, b in zip(steps, steps[1:]))
    assert ladder([]) == ()


def test_checkup():
    c = checkup(season(POINTS, FITS), 1, {1: MINE, 2: THEIRS | {90}}, POINTS)
    assert c.rank == 2 and c.teams == 2
    assert c.points == pytest.approx((40 + 38) * 7)
    assert c.filled == pytest.approx(2 / 3) and c.league_filled == pytest.approx((2 / 3 + 1) / 2)
    assert c.positions[4] > c.positions[0]      # a center would fill the empty spot
