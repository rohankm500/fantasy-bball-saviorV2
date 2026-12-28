import datetime as dt

import pytest

from fantasy.team import Planner
from fantasy.trade_finder import (FORMULA, MIN_GAIN, MOST_FAIR, OPENING_FAIRNESS, STEP, Checkup,
                                  Offer, Side, checkup, find, groups, ladder, needs, starts,
                                  trade_values)

LINEUP = {"lineup": 1.0, "points": 0.0}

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
    me = Side(p, MINE, [], LINEUP)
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


def test_offers_include_everyone_you_want_to_trade():
    p = season(POINTS, FITS)
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    me, worth = Side(p, MINE, FREE), lambda ids: sum(v[q] for q in ids)
    for want in ([3], [2], [2, 3]):
        ideas = find(p, MINE, {2: THEIRS}, FREE, v, offering=want)
        assert all(set(want) <= o.gives and o.you >= MIN_GAIN for i in ideas for o in i.offers)
        gains = [i.offers[0].you for i in ideas]
        assert gains == sorted(gains, reverse=True)
        # The first offer has to be the best of every trade there is.
        fair = [(g, t) for g in groups(MINE, min(len(want) + 1, 3), frozenset(want))
                for t in groups(THEIRS) if worth(t) > 0
                and OPENING_FAIRNESS <= worth(g) / worth(t) <= MOST_FAIR]
        best = max((me.change(*trade) for trade in fair), default=0)
        assert (gains[0] if gains else 0) == pytest.approx(best if best >= MIN_GAIN else 0)
    assert all(2 not in o.gives for i in find(p, MINE, {2: THEIRS}, FREE, v, [2], offering=[3])
               for o in i.offers)


def test_offers_get_everyone_you_want():
    p = season(POINTS, FITS)
    others = {2: {11, 12}, 3: {13}}
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    me, worth = Side(p, MINE, FREE), lambda ids: sum(v[q] for q in ids)
    lowest = float("-inf")
    for want, teams in (({11}, {2}), ({11, 12}, {2}), ({13}, {3}), ({12, 13}, {2, 3})):
        ideas = find(p, MINE, others, FREE, v, wanting=want, least=lowest)
        assert {i.team for i in ideas} <= teams                    # nobody else has them
        for i in ideas:
            assert i.target in want
            assert all(want & others[i.team] <= o.gets for o in i.offers)
        for team in teams:
            need = frozenset(want & others[team])
            fair = [(g, t) for g in groups(MINE, 3) for t in groups(others[team], 2, need)
                    if worth(t) > 0 and OPENING_FAIRNESS <= worth(g) / worth(t) <= MOST_FAIR]
            best = max((me.change(*trade) for trade in fair), default=None)
            found = [i.offers[0].you for i in ideas if i.team == team]
            assert (max(found) if found else None) == (
                None if best is None else pytest.approx(best))
        # Without asking for the price, a deal has to help.
        assert all(o.you >= MIN_GAIN for i in find(p, MINE, others, FREE, v, wanting=want)
                   for o in i.offers)
    both = find(p, MINE, others, FREE, v, wanting={11}, offering={2}, least=lowest)
    assert all(2 in o.gives and 11 in o.gets for i in both for o in i.offers)


def test_both_teams_get_better():
    p = season(POINTS, FITS)
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    ideas = find(p, MINE, {2: THEIRS}, FREE, v, both=True, weights=LINEUP)
    assert ideas
    me, them = Side(p, MINE, FREE, LINEUP), Side(p, THEIRS, FREE, LINEUP)
    for o in (o for i in ideas for o in i.offers):
        assert o.you >= MIN_GAIN and o.them >= MIN_GAIN
        assert o.you == pytest.approx(me.change(o.gives, o.gets))
        assert o.them == pytest.approx(them.change(o.gets, o.gives))
    for i in find(p, MINE, {2: THEIRS}, FREE, v):       # each backup does more for them
        assert [o.them for o in i.offers] == sorted(o.them for o in i.offers)


def test_starts_and_needs():
    p = season(POINTS, FITS)
    assert starts(p, MINE, 1) == 1 and starts(p, MINE | {11}, 99) == 0
    check = Checkup(100, 5, 10, .60, .70, 30, 35, {0: 10, 1: 10, 2: 10, 3: 10, 4: 12})
    names = {1: "PG", 2: "SG", 3: "SF", 4: "PF", 5: "C"}
    assert needs(check, names) == ["better top players", "more depth", "help at C"]
    fine = Checkup(100, 5, 10, .70, .70, 35, 35, dict.fromkeys(range(5), 10))
    assert needs(fine, names) == []


def test_groups():
    assert set(groups({1, 2, 3})) == {frozenset(g) for g in ({1}, {2}, {3}, {1, 2}, {1, 3}, {2, 3})}
    assert set(groups({1, 2, 3}, 2, frozenset({1}))) == {
        frozenset({1}), frozenset({1, 2}), frozenset({1, 3})}
    assert groups({1, 2, 3}, 3, frozenset({1, 2, 3})) == [frozenset({1, 2, 3})]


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
    me = Side(season(points, FITS), MINE, [91], LINEUP)
    without_trade = 40 + 38 + 30
    assert me.before((91,)) == {1, 2, 91}
    assert me.change(frozenset({2, 3}), frozenset({12})) == pytest.approx(
        (40 + 38 + 30 - without_trade) * 7)


def offer(you, fairness):
    return Offer(frozenset({1}), frozenset({11}), you, fairness)


def test_offers_get_fairer_and_you_always_gain():
    steps = ladder([offer(20, .86), offer(18, .90), offer(12, .97), offer(6, 1.1), offer(40, .5),
                    offer(-2, 1.4), offer(25, 1.2)])
    assert [o.you for o in steps] == [20, 12, 6]
    assert steps[0].fairness >= OPENING_FAIRNESS
    assert all(b.fairness - a.fairness >= STEP - 1e-9 for a, b in zip(steps, steps[1:]))
    assert ladder([]) == ()
    steps = ladder([offer(20, .86), offer(12, .97), offer(25, 1.2), offer(9, 1.3)], best_first=True)
    assert [o.you for o in steps] == [25, 9]


def test_trade_formula_adds_lineup_and_points():
    # 13 can't crowd out anyone, but 3 was stuck on the bench: the lineup gains 36 a day, and the
    # roster's total points don't change.
    me = Side(season(POINTS, FITS), MINE, [], {"lineup": .5, "points": .25})
    assert me.parts(MINE, {1, 2, 13}) == pytest.approx({"lineup": 36 * 7, "points": 0})
    assert me.parts(MINE, {1, 2, 11}) == pytest.approx({"lineup": 40 * 7, "points": 4 * 7})
    assert me.change(frozenset({3}), frozenset({11})) == pytest.approx(.5 * 280 + .25 * 28)
    assert set(FORMULA["trade"]) == {"lineup", "points"}


def test_checkup():
    c = checkup(season(POINTS, FITS), 1, {1: MINE, 2: THEIRS | {90}}, POINTS)
    assert c.rank == 2 and c.teams == 2
    assert c.points == pytest.approx((40 + 38) * 7)
    assert c.filled == pytest.approx(2 / 3) and c.league_filled == pytest.approx((2 / 3 + 1) / 2)
    assert c.positions[4] > c.positions[0]      # a center would fill the empty spot
