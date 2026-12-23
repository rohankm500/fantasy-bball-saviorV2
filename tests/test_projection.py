"""Formula steps checked against examples worked out by hand."""
import datetime as dt

import pandas as pd
import pytest

from fantasy import backtest, espn
from fantasy.projection import LEARNED, TERMS, Settings, project, slate, track

BASE = dict(swing=5.0, gp=20, season=20.0, l15=22.0, l7=25.0, pos_raw=1.0, pos_games=60, overall_def=1.0,
            **{f"{k}_{w}": 0.0 for k in ("star", "same", "rest")
               for w in ("now", "season", "l15", "l7")})


def one(settings=Settings(), **changes):
    return project(pd.DataFrame([BASE | changes]), settings).iloc[0]


def test_baseline_is_50_30_20():
    assert one()["projection"] == pytest.approx(0.5 * 20 + 0.3 * 22 + 0.2 * 25)


@pytest.mark.parametrize("l7,tag", [(23, "Hot"), (22.9, "Steady"), (17.1, "Steady"), (17, "Cold")])
def test_form_tag(l7, tag):
    assert one(l7=l7)["tag"] == tag


def test_new_star_absence_boosts_and_same_position_gets_more():
    # 20% of production missing x 60% = +12%; at the same position a quarter more = +15%
    assert one(star_now=0.2)["whos_out"] == pytest.approx(1.12)
    assert one(star_now=0.2, same_now=0.2)["whos_out"] == pytest.approx(1.15)


def test_long_absence_is_not_counted_twice():
    assert one(star_now=0.2, star_season=0.2, star_l15=0.2, star_l7=0.2)["whos_out"] == 1


def test_team_strength_goes_both_ways():
    assert one(rest_now=0.1)["team_factor"] == pytest.approx(1.04)
    assert one(rest_season=0.1, rest_l15=0.1, rest_l7=0.1)["team_factor"] == pytest.approx(0.96)


def test_whos_out_has_limits():
    assert one(star_now=0.9)["whos_out"] == 1.25
    assert one(star_season=1, star_l15=1, star_l7=1)["whos_out"] == 0.85


def test_defense_is_60_40():
    # 60 games = half trust, so +20% to the position counts as +10%
    r = one(pos_raw=1.2, overall_def=1.05)
    assert r["defense"] == pytest.approx(0.6 * 1.10 + 0.4 * 1.05)


def test_weights_are_rescaled():
    assert Settings(w_season=1, w_l15=1, w_l7=0).weights == {"season": .5, "l15": .5, "l7": 0}
    assert Settings(w_season=0, w_l15=0, w_l7=0).weights["season"] == 1


def small_season():
    """Team 1 beats up on team 2 for six days."""
    rows = [dict(id=pid, name=str(pid), pos=pos, gid=str(d), period=d,
                 date=dt.date(2026, 1, d), team=team, opp=3 - team, min=30.0, pts=pts,
                 poss=20.0, fp=float(fp))
            for d in range(1, 7)
            for pid, pos, team, pts, fp in [(10, 1, 1, 24, 40), (11, 2, 1, 20, 30),
                                            (12, 3, 1, 16, 10), (20, 1, 2, 10, 20)]]
    return pd.DataFrame(rows)


def test_tracker_measures_defense_and_shares():
    t = track(small_season(), 7)
    by_pos, per_poss = t.league_average()
    assert by_pos[1] == 30                                   # PGs average 40 and 20
    assert per_poss * 100 == pytest.approx(87.5)             # 420 points on 480 possessions
    row = t.ingredients(10, 1, 2, [], (by_pos, per_poss))
    assert row["pos_raw"] == pytest.approx(40 / 30)
    assert row["def_rating"] == pytest.approx(100)           # 60 points on 60 possessions a day
    assert {a.id: (a.share, a.star) for a in t.rosters()[1]} == {
        10: (.5, True), 11: (.375, True), 12: (.125, False)}


def test_slate_boosts_teammates_of_an_injured_star():
    players = pd.DataFrame([dict(id=i, name=str(i), pos=p, team=t, injury="OUT" if i == 10
                                 else "ACTIVE") for i, p, t in [(10, 1, 1), (11, 2, 1), (20, 1, 2)]])
    rows, absent = slate(track(small_season(), 7), players, pd.DataFrame([dict(home=1, away=2)]))
    assert set(rows["id"]) == {11, 20}
    assert [a.id for a in absent[1]] == [10]
    f = project(rows).set_index("id")
    assert f.loc[11, "whos_out"] > 1 and f.loc[20, "whos_out"] == 1


LEARNED_ROW = BASE | dict(rate=1.0, mpg=20.0, recent_min=30.0, opp_fpts=1.0, home=False,
                          returning=0.0)


def learned(**changes):
    return project(pd.DataFrame([LEARNED_ROW | changes]), Settings(learned=True)).iloc[0]


def test_learned_formula_adds_up_weighted_ingredients(monkeypatch):
    monkeypatch.setitem(LEARNED, "weights", {
        "season_minutes": .2, "recent_minutes": .6, "last_15": .1, "star_out": .5,
        "opponent": 1, "home": .04, "returning": -.2})
    plain = .2 * 20 + .6 * 30 + .1 * 22               # 24.2; usual output is 25
    assert learned()["projection"] == pytest.approx(plain)
    assert learned(star_now=.2)["projection"] == pytest.approx(plain + .5 * .2 * 25)
    assert learned(star_now=.2, star_l15=.2)["projection"] == pytest.approx(plain)
    assert learned(opp_fpts=1.1)["projection"] == pytest.approx(plain + 2.5)
    r = learned(home=True, returning=1.0)
    assert r["projection"] == pytest.approx(plain + 1 - 5)
    assert r["with_opponent"] + r["from_home"] + r["from_returning"] == r["projection"]


def test_range_widens_with_the_swings(monkeypatch):
    monkeypatch.setitem(LEARNED, "range", {"low": {"projection": .1, "swing": -1.0},
                                           "high": {"projection": -.1, "swing": 1.2}})
    r = one()                                         # projects 21.6, and swing is (21.6 x 5)^.5
    assert r["low"] == pytest.approx(21.6 * 1.1 - 108 ** .5)
    assert r["high"] == pytest.approx(21.6 * .9 + 1.2 * 108 ** .5)
    wild = one(swing=10.0)
    assert wild["low"] < r["low"] < r["projection"] < r["high"] < wild["high"]


def test_saved_range_surrounds_the_projection():
    for size in (5.0, 20.0, 60.0):
        r = one(season=size, l15=size, l7=size, swing=6.0)
        assert r["low"] < r["projection"] < r["high"]


def test_rate_leans_on_last_season():
    fresh, known = track(small_season(), 7), track(small_season(), 7, {10: (70, 2000, 4000.0)})
    assert known.rate(10) == pytest.approx((240 + 300 * 2) / (180 + 300))
    assert fresh.rate(10) == pytest.approx((240 + 100 * 600 / 720) / (180 + 100))


def test_swing_follows_the_scoring_rules():
    logs = small_season()
    logs.loc[logs["period"] == 6, "fp"] += 6          # every player beats their average by 6
    double = logs.assign(fp=logs["fp"] * 2)
    swing = lambda x: (lambda t: t.ingredients(10, 1, 2, [], t.league_average()))(track(x, 7))["swing"]
    assert swing(logs) == pytest.approx(4 * 36 / 100)
    assert swing(double) == pytest.approx(2 * swing(logs))


def test_recent_minutes_opponent_and_time_off():
    logs = small_season()
    logs.loc[(logs["id"] == 10) & (logs["period"] == 6), "min"] = 10.0
    late = logs[logs["period"] == 6].assign(period=20, date=dt.date(2026, 1, 20), gid="20")
    t = track(pd.concat([logs, late[late["id"] != 10]]), 21)
    league = t.league_average()
    away, steady = t.ingredients(10, 1, 2, [], league), t.ingredients(11, 2, 2, [], league)
    assert away["returning"] == 1 and steady["returning"] == 0
    assert away["recent_min"] < away["mpg"] < 30
    assert steady["opp_fpts"] > 1 > t.ingredients(20, 1, 1, [], league)["opp_fpts"]


def test_backtest_never_sees_the_future(fake):
    logs = espn.score(espn.fetch_nba(fake.season), espn.DEFAULT_SCORING)
    cutoff = 15
    changed = logs.assign(fp=logs["fp"].where(logs["period"] < cutoff, 999.0))
    a, b = backtest.replay(logs), backtest.replay(changed)
    keep = lambda f: f[f["period"] <= cutoff].drop(columns="actual").reset_index(drop=True)
    assert len(keep(a)) > 50
    pd.testing.assert_frame_equal(keep(a), keep(b))
    assert len(backtest.compare(a, Settings())) == 5
    assert set(LEARNED["weights"]) <= set(TERMS)
