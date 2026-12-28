"""Formula steps checked against examples worked out by hand."""
import datetime as dt

import pandas as pd
import pytest

from fantasy import backtest, espn
from fantasy.projection import (COMEBACK, COMEBACK_GAME, LEARNED, TERMS, TRADE,
                                TRADE_TERMS, Settings, Tracker, project, slate, track, upcoming)

BASE = dict(gp=20, season=20.0, l15=22.0, l7=25.0, pos_raw=1.0, pos_games=60, overall_def=1.0,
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
                 poss=20.0, fp=float(fp), start=1.0)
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
    rows, absent = slate(track(small_season(), 7), players, pd.DataFrame([
        dict(home=1, away=2, date=dt.date(2026, 1, 7))]))
    assert set(rows["id"]) == {11, 20}
    assert [a.id for a in absent[1]] == [10]
    f = project(rows).set_index("id")
    assert f.loc[11, "whos_out"] > 1 and f.loc[20, "whos_out"] == 1


LEARNED_ROW = BASE | dict(rate=1.0, mpg=20.0, recent_min=30.0, opp_fpts=1.0, home=False,
                          returning=0.0, new_starter=0.0)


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


def test_rate_leans_on_last_season():
    fresh, known = track(small_season(), 7), track(small_season(), 7, {10: (70, 2000, 4000.0)})
    assert known.rate(10) == pytest.approx((240 + 300 * 2) / (180 + 300))
    assert fresh.rate(10) == pytest.approx((240 + 100 * 600 / 720) / (180 + 100))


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


def test_upcoming_covers_every_game_and_one_comeback():
    logs = small_season()
    last = logs[(logs["period"] == 6) & (logs["id"] != 11)]
    late = last.assign(period=20, gid="20", date=dt.date(2026, 1, 20))
    tracker = track(pd.concat([logs, late]), 21)
    players = pd.DataFrame([dict(id=i, name=str(i), pos=p, team=t, injury="ACTIVE")
                            for i, p, t in [(10, 1, 1), (11, 2, 1), (20, 1, 2)]])
    games = pd.DataFrame([dict(home=1, away=2, date=dt.date(2026, 1, 21)),
                          dict(home=2, away=1, date=dt.date(2026, 1, 23)),
                          dict(home=1, away=5, date=dt.date(2026, 1, 25))])
    f = upcoming(tracker, players, games, Settings(learned=True))
    assert f.groupby("id").size().to_dict() == {10: 3, 11: 3, 20: 2}
    assert list(f.loc[f["id"] == 11, "returning"]) == [1, 0, 0]
    assert list(f.loc[f["id"] == 10, "home"]) == [True, False, True]


def test_backtest_never_sees_the_future(fake):
    logs = espn.score(espn.fetch_nba(fake.season), espn.DEFAULT_SCORING)
    cutoff = 15
    changed = logs.assign(fp=logs["fp"].where(logs["period"] < cutoff, 999.0))
    a, b = backtest.replay(logs), backtest.replay(changed)
    keep = lambda f: f[f["period"] <= cutoff].drop(columns="actual").reset_index(drop=True)
    assert len(keep(a)) > 50
    pd.testing.assert_frame_equal(keep(a), keep(b))
    assert set(LEARNED["weights"]) <= set(TERMS)


def test_typical_game():
    logs = small_season()
    t = track(logs, 7, {10: (70, 2000, 4000.0), 99: (50, 1500, 1000.0), 98: (3, 90, 90.0)})
    assert t.typical(10) == pytest.approx(t.rate(10) * 30)      # 30 minutes every game
    assert t.typical(99) == 20                                  # too early to say: last season
    t.days = 30
    assert t.typical(99) == 0 and t.typical(99, hurt=True) == pytest.approx(20 * COMEBACK_GAME)
    assert t.typical(98) == t.typical(97) == 0


def test_new_starters():
    logs = small_season()
    logs.loc[(logs["id"] == 12) & (logs["period"] < 6), "start"] = 0.0
    t = track(logs, 7)
    league = t.league_average()
    assert t.ingredients(12, 3, 2, [], league)["new_starter"] == pytest.approx(5 / 6)
    assert t.ingredients(10, 1, 2, [], league)["new_starter"] == 0


def test_trade_points(monkeypatch):
    logs = small_season()
    t = track(logs[(logs["id"] != 10) | (logs["period"] != 6)], 7, {99: (50, 1500, 1000.0)})
    x = t.trade_terms(10)
    assert x["season_average"] == x["last_15"] == 40
    assert x["last_season"] == x["season_minutes"] == pytest.approx(t.rate(10) * 30)
    assert x["games_missed"] == pytest.approx(x["season_minutes"] / 6)     # missed one of six
    monkeypatch.setitem(TRADE, "players", {"season_average": .5, "games_missed": -.3})
    assert t.trade_points(10) == pytest.approx(20 - .3 * x["games_missed"])
    assert t.trade_points(99) == pytest.approx(20 * TRADE["usual"])      # early in the season
    assert t.trade_points(99, hurt=True) == pytest.approx(20 * COMEBACK)
    assert t.looks_like(10) == 40 and t.looks_like(99, hurt=True) == pytest.approx(
        20 * COMEBACK_GAME)


def test_long_injuries_count_against_last_season():
    logs = small_season()
    t = track(logs[(logs["id"] != 10) | (logs["period"] <= 3)], 7, {10: (70, 2000, 4200.0)})
    n = len(t.games[10])
    assert 0 < n < 5
    mixed = (5 * 60 + 40 * n) / (5 + n)         # 60 a game last season, 40 in the few this season
    assert t.comeback(10) == pytest.approx(mixed) and 40 < mixed < 60
    assert t.trade_points(10, hurt=True) == pytest.approx(COMEBACK * mixed)
    assert t.looks_like(10, hurt=True) == t.typical(10, hurt=True) == pytest.approx(
        COMEBACK_GAME * mixed)
    assert t.so_far(10) == 40 * n and t.share_played(10) == pytest.approx(n / 6)
    assert t.comeback(11) is None               # has played enough to go by this season
    assert t.looks_like(11, hurt=True) == t.looks_like(11)


def streaky(last, minutes=30.0, games=21):
    t = Tracker({1: (70, 2000, 4200.0)})
    t.days = t.team_games[1] = games
    t.team[1] = 1
    t.games[1] = ([{"fp": 30.0, "min": 30.0}] * (games - 7) + [{"fp": last, "min": minutes}] * 7)
    return t


def test_days_out():
    t = track(small_season(), 7)
    last = t.games[10][-1]["date"]
    assert t.days_out(10, last + dt.timedelta(15)) == 15 and t.days_out(12345, last) > 100


def test_streaks_that_probably_wont_last():
    for last, sign in ((45.0, 1), (15.0, -1)):
        t = streaky(last)
        average = (30 * 14 + last * 7) / 21
        assert t.streak(1) == pytest.approx(last / average - 1) and t.streak(1) * sign > 0
        assert t.looks_like(1) == pytest.approx(average)
        assert t.looks_like(1, streak_counts=.25) == pytest.approx(average + .25 * (last - average))
        assert t.trade_points(1) == streaky(last).trade_points(1)
        moved = streaky(last, 30 + 6 * sign)            # playing time explains it, so it may last
        assert moved.streak(1) == 0 and moved.looks_like(1, streak_counts=.25) == pytest.approx(
            average)
    assert streaky(31.0).streak(1) == 0 and streaky(45.0, games=13).streak(1) == 0


def test_hurt_most_of_the_season_still_counts_last_season():
    t = streaky(30.0, games=14)                          # 30 a game now, 60 last season
    t.team_games[1] = 50
    mixed = (5 * 60 + 14 * 30) / 19
    assert t.looks_like(1, hurt=True) == pytest.approx(COMEBACK_GAME * mixed)
    assert t.looks_like(1) == 30                         # healthy, so this is who they are now
    t.team_games[1] = 28
    assert t.looks_like(1, hurt=True) == 30              # played half of it, enough to go by


def test_saved_trade_formula():
    assert set(TRADE["players"]) <= set(TRADE_TERMS) and .5 < TRADE["usual"] < 1
