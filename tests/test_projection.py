"""Formula steps checked against examples worked out by hand."""
import datetime as dt

import pandas as pd
import pytest

from fantasy import backtest, espn
from fantasy.projection import (MINUTES_KEEP, LastSeason, Settings, fading, matchup, project,
                                slate, track)

BASE = dict(gp=20, season=20.0, l7=20.0, sum_fp=400.0, sum_min=400.0, last_rate=1.0,
            pos_raw=1.0, pos_games=60, overall_def=1.0,
            **{f"min_{k}": 20.0 for k in MINUTES_KEEP},
            **{f"{k}_{w}": 0.0 for k in ("star", "same", "rest") for w in ("now", "usual")})


def one(settings=Settings(), **changes):
    return project(pd.DataFrame([BASE | changes]), settings).iloc[0]


def test_baseline_is_minutes_times_steadied_rate():
    # (400 points + 200 x 0.7) / (400 minutes + 200) = 0.9 a minute, for 30 minutes
    assert one(min_70=30.0, last_rate=0.7)["projection"] == pytest.approx(30 * 0.9 * 0.95)


def test_older_games_fade():
    assert fading([10, 20, 30], 0.5) == pytest.approx((10 * .25 + 20 * .5 + 30) / 1.75)
    assert fading([10, 20, 30], 1) == pytest.approx(20)


@pytest.mark.parametrize("l7,tag", [(23, "Hot"), (22.9, "Steady"), (17.1, "Steady"), (17, "Cold")])
def test_form_tag(l7, tag):
    assert one(l7=l7)["tag"] == tag


def test_new_star_absence_boosts_and_same_position_gets_more():
    assert one(star_now=0.2)["whos_out"] == pytest.approx(1.14)
    assert one(star_now=0.2, same_now=0.2)["whos_out"] == pytest.approx(1.26)


def test_long_absence_is_not_counted_twice():
    assert one(star_now=0.2, star_usual=0.2)["whos_out"] == 1


def test_team_strength_goes_both_ways():
    assert one(rest_now=0.1)["whos_out"] == pytest.approx(1.08)
    assert one(rest_usual=0.1)["whos_out"] == pytest.approx(0.92)


def test_whos_out_has_limits():
    assert one(star_now=0.9)["whos_out"] == 1.5
    assert one(star_usual=1)["whos_out"] == 0.7


def test_defense_adds_to_whos_out():
    # 60 games = half trust, so +20% to the position counts as +10%
    r = one(pos_raw=1.2, overall_def=1.05, star_now=0.2)
    assert r["defense"] == pytest.approx(1 + 0.7 * 0.10 + 1.0 * 0.05)
    assert r["projection"] == pytest.approx(19 * (1 + 0.14 + 0.12))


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


def test_backtest_never_sees_the_future(fake):
    logs = espn.score(espn.fetch_nba(fake.season), espn.DEFAULT_SCORING)
    cutoff = 15
    changed = logs.assign(fp=logs["fp"].where(logs["period"] < cutoff, 999.0))
    a, b = backtest.replay(logs), backtest.replay(changed)
    keep = lambda f: f[f["period"] <= cutoff].drop(columns="actual").reset_index(drop=True)
    assert len(keep(a)) > 50
    pd.testing.assert_frame_equal(keep(a), keep(b))
    assert len(backtest.compare(a, Settings())) == 5


def test_last_season_rate_and_fallback():
    t = track(small_season(), 7, LastSeason({10: 1.5}, 0.8))
    league = t.league_average()
    known, new = (t.ingredients(i, 1, 2, [], league) for i in (10, 20))
    assert (known["last_rate"], known["has_last"]) == (1.5, True)
    assert (new["last_rate"], new["has_last"]) == (0.8, False)
    # with nothing from last season: 600 points in 720 minutes
    nobody = track(small_season(), 7).ingredients(20, 1, 1, [], league)
    assert nobody["last_rate"] == pytest.approx(600 / 720)


def test_matchup_has_a_row_for_every_game():
    players = pd.DataFrame([dict(id=i, name=str(i), pos=p, team=t, injury="ACTIVE")
                            for i, p, t in [(10, 1, 1), (20, 1, 2)]])
    games = pd.DataFrame([dict(date=dt.date(2026, 1, d), period=d, home=1, away=2)
                          for d in (7, 9)])
    rows = matchup(track(small_season(), 7), players, games)
    assert rows.groupby("id")["date"].apply(list).to_dict() == {
        i: [dt.date(2026, 1, 7), dt.date(2026, 1, 9)] for i in (10, 20)}
