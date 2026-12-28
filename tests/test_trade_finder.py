import datetime as dt

import pytest

from fantasy.team import Planner
from fantasy.trade_finder import (FORMULA, MIN_GAIN, MOST_FAIR, STEP, Checkup, Offer, Rules, Side,
                                  chance_of_yes, checkup, find, groups, hurt_discount, ladder,
                                  needs, price_cut, starts, trade_values)

LINEUP = {"lineup": 1.0, "points": 0.0}
YES = {"base": 0.0, "fairness": 3.0, "them": 0.0, "soon": 0.01}
RULES = Rules(fairness=.95, they_lose=5.0, streak=.25, missed=.25, hurt_team=.15,
              hurt_longer=.25, yes=YES)
ANYTHING = Rules(fairness=.85, they_lose=1e9, streak=0, missed=0, hurt_team=0,
                 hurt_longer=0, yes=YES)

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


def everything(found):
    return found.small + found.both


def test_value_drops_for_missed_games():
    p = season(POINTS, FITS)
    before = trade_values(p, MINE | THEIRS, FREE, POINTS)
    after = trade_values(p, MINE | THEIRS, FREE, POINTS, {3: price_cut(0.0, .25)})
    assert after[3] == pytest.approx(.75 * before[3]) and after[1] == before[1]
    assert price_cut(1.0, .25) == 1 and price_cut(.5, .25) == pytest.approx(.875)


def test_trades_between_teams_that_need_each_other():
    p = season(POINTS, FITS)
    # Only two guards fit a lineup, so swapping a guard for a center helps both.
    me = Side(p, MINE, [], LINEUP)
    assert me.change(frozenset({3}), frozenset({13})) == pytest.approx(36 * 7)
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    found = find(p, MINE, {2: THEIRS}, FREE, v, rules=RULES)
    assert found.both
    for idea in everything(found):
        assert idea.target in THEIRS and 1 <= len(idea.offers) <= 3
        for o in idea.offers:
            assert o.gives <= MINE and o.gets <= THEIRS and o.you >= MIN_GAIN
            paid, got = (sum(v[x] for x in side) for side in (o.gives, o.gets))
            assert o.fairness == pytest.approx(paid / got)
    assert all(3 not in o.gives for i in everything(
        find(p, MINE, {2: THEIRS}, FREE, v, keep=[3], rules=RULES)) for o in i.offers)


def test_each_section_keeps_its_limits():
    p = season(POINTS, FITS)
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    for weights in (None, LINEUP):
        me, them = (Side(p, r, FREE, weights) for r in (MINE, THEIRS))
        found = find(p, MINE, {2: THEIRS}, FREE, v, weights=weights, rules=RULES)
        for ideas, low, high in ((found.small, -5, MIN_GAIN), (found.both, MIN_GAIN, 1e9)):
            assert [i.offers[0].score for i in ideas] == sorted(
                (i.offers[0].score for i in ideas), reverse=True)
            for o in (o for i in ideas for o in i.offers):
                assert o.you == pytest.approx(me.change(o.gives, o.gets))
                assert o.them == pytest.approx(them.change(o.gets, o.gives))
                assert o.you >= MIN_GAIN and o.fairness >= .95 and low <= o.them <= high
        small, both = ({(o.gives, o.gets) for i in ideas for o in i.offers}
                       for ideas in (found.small, found.both))
        assert not small & both


def test_offers_include_everyone_you_want_to_trade():
    p = season(POINTS, FITS)
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    me, worth = Side(p, MINE, FREE), lambda ids: sum(v[q] for q in ids)
    for want in ([3], [2], [2, 3]):
        found = find(p, MINE, {2: THEIRS}, FREE, v, offering=want, rules=ANYTHING)
        ideas = everything(found)
        assert all(set(want) <= o.gives and o.you >= MIN_GAIN for i in ideas for o in i.offers)
        # Whatever is worth the most to send has to be there.
        fair = [(g, t) for g in groups(MINE, min(len(want) + 1, 3), frozenset(want))
                for t in groups(THEIRS) if worth(t) > 0 and .85 <= worth(g) / worth(t) <= MOST_FAIR]
        them, soon = Side(p, THEIRS, FREE), Side(p, THEIRS, FREE)
        best = max((me.change(g, t) * chance_of_yes(worth(g) / worth(t), them.change(t, g),
                                                    soon.change(t, g), YES)
                    for g, t in fair if me.change(g, t) >= MIN_GAIN), default=0)
        assert max((i.offers[0].score for i in ideas), default=0) == pytest.approx(best)
    assert all(2 not in o.gives for i in everything(
        find(p, MINE, {2: THEIRS}, FREE, v, [2], offering=[3], rules=RULES)) for o in i.offers)


def test_offers_get_everyone_you_want():
    p = season(POINTS, FITS)
    others = {2: {11, 12}, 3: {13}}
    v = trade_values(p, MINE | THEIRS, FREE, POINTS)
    for want, teams in (({11}, {2}), ({11, 12}, {2}), ({13}, {3}), ({12, 13}, {2, 3})):
        for any_price in (False, True):
            ideas = everything(find(p, MINE, others, FREE, v, wanting=want, rules=RULES,
                                    any_price=any_price))
            assert {i.team for i in ideas} <= teams                    # nobody else has them
            assert ideas or not any_price
            for i in ideas:
                assert i.target in want
                assert all(want & others[i.team] <= o.gets for o in i.offers)
                assert any_price or all(o.you >= MIN_GAIN for o in i.offers)
    both = everything(find(p, MINE, others, FREE, v, wanting={11}, offering={2}, rules=RULES,
                           any_price=True))
    assert both and all(2 in o.gives and 11 in o.gets for i in both for o in i.offers)


# Everyone fits everywhere, so only points matter. Players 11 to 13 are on the other team.
ANYWHERE = dict.fromkeys([1, 2, 3, 11, 12, 13, 90, 91], (11,))


def hurt_star(star_value, days=70, back=21):
    """Player 11 is a star who's out for three weeks. Their other two players are out as well."""
    points = {1: 30, 2: 29, 3: 28, 11: 45, 12: 20, 13: 20, 90: 18, 91: 17}
    start = dt.date(2026, 1, 1)
    p = Planner({start + dt.timedelta(n): {q: 0.0 if q in (11, 12, 13) and n < back else float(x)
                                           for q, x in points.items()} for n in range(days)},
                ANYWHERE, {11: 3})
    values = {1: 30, 2: 28, 3: 26, 11: star_value, 12: 2, 13: 2}
    return p, values


def test_a_team_with_many_out_will_sell_a_hurt_star():
    p, v = hurt_star(29)
    deal = lambda found: [o for i in found.small for o in i.offers if 11 in o.gets]  # noqa: E731
    offers = deal(find(p, MINE, {2: THEIRS}, FREE, v, many_out=[2], rules=RULES))
    assert offers                                   # no hot streak needed, just a healthy player
    for o in offers:
        assert o.soon >= MIN_GAIN > o.them and o.you >= MIN_GAIN and o.you_soon < 0
    # The same team without the injury trouble has no reason to give up that much.
    assert not deal(find(p, MINE, {2: THEIRS}, FREE, v, rules=RULES))


def test_hurt_players_are_cheaper_on_a_hurting_team():
    assert hurt_discount([60, 60], RULES) == 0                    # two out is normal
    assert hurt_discount([3, 20, 60], RULES) == .15               # one of them just got hurt
    assert hurt_discount([14, 20, 60, 2], RULES) == .25           # three have been out a while


def test_the_duren_trade():
    """A star with 3 games this season and a role player, for two healthy starters."""
    points = {1: 32, 2: 30, 3: 28, 11: 33.5, 12: 35, 13: 25, 90: 27, 91: 27}
    p = season(points, ANYWHERE, 70)
    values = trade_values(p, MINE | THEIRS, FREE, points, {1: price_cut(3 / 32, .25)})
    assert 0 < values[1] < trade_values(p, MINE | THEIRS, FREE, points)[1]
    bad = frozenset({1, 2}), frozenset({11, 12})
    assert sum(values[q] for q in bad[0]) / sum(values[q] for q in bad[1]) < .8
    found = find(p, MINE, {2: THEIRS}, FREE, values, rules=RULES)
    assert bad not in [(o.gives, o.gets) for i in everything(found) for o in i.offers]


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
    for found in (find(p, {1, 11, 2}, {2: {12, 13, 3}}, FREE, v, keep=[1, 11, 2]),
                  find(p, MINE, {2: set()}, FREE, v)):
        assert found.small == found.both == []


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


def offer(you, fairness, them=0.0, yes=1.0):
    return Offer(frozenset({1}), frozenset({11}), you, fairness, them, yes=yes)


def test_offers_get_fairer_and_you_always_gain():
    steps = ladder([offer(20, .96), offer(18, 1.0), offer(12, 1.07), offer(6, 1.2), offer(25, 1.3,
                                                                                         yes=.1)])
    assert [o.you for o in steps] == [20, 12, 6]          # the 25 has little chance of a yes
    assert all(b.fairness - a.fairness >= STEP - 1e-9 for a, b in zip(steps, steps[1:]))
    assert ladder([]) == () and len(ladder([offer(20, .96)])) == 1      # one good offer is enough
    assert [o.you for o in ladder([offer(20, 1.0, them=2), offer(9, 1.2, them=1)])] == [20]


def test_chance_of_yes():
    fair = chance_of_yes(1.0, 0, 0, YES)
    assert fair == .5 and chance_of_yes(1.2, 0, 0, YES) > fair > chance_of_yes(.8, 0, 0, YES)
    assert chance_of_yes(1.0, 0, 30, YES) > fair and 0 <= chance_of_yes(0, -1e9, 0, YES) < .01
    assert [offer(1, 1, yes=y).answer for y in (.9, .4, .1)] == ["Likely yes", "Maybe", "Long shot"]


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
