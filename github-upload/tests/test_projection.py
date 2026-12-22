import datetime as dt

import pandas as pd
import pytest

from fantasy import espn
from fantasy.backtest import replay
from fantasy.projection import Settings, build_state, project, slate

ZERO = {f"{k}_{w}": 0.0 for k in ("star", "same", "rest") for w in ("season", "l15", "l7")}


def feats(**kw):
    row = {"season": 20.0, "l15": 20.0, "l7": 20.0, "star_now": 0.0, "same_now": 0.0,
           "rest_now": 0.0, "pos_raw": 1.0, "pos_games": 20, "overall_def": 1.0, **ZERO, **kw}
    return pd.DataFrame([row])


def one(settings=Settings(), **kw):
    return project(feats(**kw), settings).iloc[0]


def test_worked_example():
    usual = {f"rest_{w}": 0.05 for w in ("season", "l15", "l7")}
    r = one(Settings(position_pull=0), season=24, l15=26, l7=30, star_now=0.20,
            pos_raw=1.08, overall_def=1.03, **usual)
    assert r.baseline == pytest.approx(25.8)
    assert r.star_boost == pytest.approx(1.12)
    assert r.team_factor == pytest.approx(0.98)
    assert r.defense == pytest.approx(1.06)
    assert r.projection == pytest.approx(30.0, abs=0.05)
    assert r.tag == "Hot"


@pytest.mark.parametrize("l7,tag", [(23.0, "Hot"), (22.9, "Steady"), (17.1, "Steady"), (17.0, "Cold")])
def test_tag_cutoffs(l7, tag):
    assert one(l7=l7).tag == tag


def test_star_newly_out_long_out_and_returning():
    always = {f"star_{w}": 0.2 for w in ("season", "l15", "l7")}
    assert one(star_now=0.2).star_boost > 1
    assert one(star_now=0.2, **always).star_boost == pytest.approx(1)
    assert one(star_now=0.0, **always).star_boost < 1


def test_same_position_bonus():
    assert one(star_now=0.2, same_now=0.2).star_boost == pytest.approx(1 + 0.6 * 0.25)


def test_context_caps():
    assert one(star_now=0.9).context == 1.25
    assert one(**{f"star_{w}": 0.9 for w in ("season", "l15", "l7")}).context == 0.85


def test_position_defense_is_pulled_toward_average():
    assert one(pos_raw=1.4, pos_games=20).position_def == pytest.approx(1.1)
    assert one(pos_raw=1.4, pos_games=0).position_def == 1


def test_weights_are_rescaled():
    assert sum(Settings(w_season=1, w_l15=1, w_l7=2).weights.values()) == pytest.approx(1)


def test_fantasy_points_by_hand():
    # 20 pts, 10 reb, 5 ast, 2 stl, 1 blk, 3 to, 8/15 fg, 2/4 ft, 2 threes
    s = {"0": 20, "6": 10, "3": 5, "2": 2, "1": 1, "11": 3, "13": 8, "14": 15,
         "15": 2, "16": 4, "17": 2}
    assert espn.fantasy_points(s) == 20 + 10 + 10 + 8 + 4 - 6 + 16 - 15 + 2 - 4 + 2


def make_logs(days=10, star_until=99):
    """Teams 1 and 2 meet daily. Player 11 is team 1's star."""
    rows = []
    for d in range(1, days + 1):
        for team, opp in ((1, 2), (2, 1)):
            for k in range(1, 6):
                pid = team * 10 + k
                if pid == 11 and d > star_until:
                    continue
                rows.append({"id": pid, "name": str(pid), "pos": k, "gid": f"g{d}", "period": d,
                             "date": dt.date(2026, 11, d), "team": team, "opp": opp,
                             "fp": 40.0 if k == 1 else 20.0, "min": 32 if k < 3 else 20,
                             "pts": 20, "poss": 18.0})
    return pd.DataFrame(rows)


def make_players(injured=()):
    return pd.DataFrame([{"id": t * 10 + k, "name": str(t * 10 + k), "pos": k, "eligible": ["PG"],
                          "team": t, "injury": injured[t * 10 + k] if t * 10 + k in injured else "ACTIVE",
                          "rostered": 10.0, "league_status": ""} for t in (1, 2) for k in range(1, 6)])


GAMES = pd.DataFrame([{"home": 1, "away": 2}])


def test_slate_boosts_teammates_only_and_hides_out_players():
    f, absent = slate(build_state(make_logs(), 11), make_players({11: "OUT"}), GAMES)
    p = project(f).set_index("id")
    assert 11 not in p.index
    assert p.loc[12, "star_boost"] == pytest.approx(1 + 0.6 * 40 / 120)
    assert p.loc[22, "star_boost"] == 1
    assert [a.id for a in absent[1]] == [11]


def test_day_to_day_switch():
    state, players = build_state(make_logs(), 11), make_players({11: "DAY_TO_DAY"})
    assert 11 in set(slate(state, players, GAMES)[0]["id"])
    assert 11 not in set(slate(state, players, GAMES, day_to_day_out=True)[0]["id"])


def test_replay_sees_no_future_games():
    logs = make_logs()
    changed = logs.copy()
    changed.loc[changed["period"] >= 8, "fp"] = 999.0
    cols = [c for c in replay(logs).columns if c != "actual"]
    a, b = replay(logs), replay(changed)
    pd.testing.assert_frame_equal(a.loc[a.period <= 8, cols], b.loc[b.period <= 8, cols])
    assert build_state(logs, 8).history[12][-1]["date"] == dt.date(2026, 11, 7)


def test_replay_detects_star_absence():
    r = replay(make_logs(star_until=7))
    assert r[(r.id == 12) & (r.period == 7)].star_now.item() == 0
    assert r[(r.id == 12) & (r.period == 8)].star_now.item() == pytest.approx(40 / 120)


def test_unfinished_games_and_other_seasons_are_ignored():
    sched = pd.DataFrame([{"gid": "1", "period": 1, "start": 0, "date": dt.date(2026, 11, 1), "home": 1, "away": 2},
                          {"gid": "2", "period": 2, "start": 99_000, "date": dt.date(2026, 11, 2), "home": 1, "away": 2}])

    def split(gid, season=2027):
        return {"seasonId": season, "statSplitTypeId": 5, "statSourceId": 0, "externalId": gid,
                "proTeamId": 1, "stats": {"40": 30, "0": 10}}
    raw = [{"player": {"id": 1, "fullName": "A", "defaultPositionId": 1, "eligibleSlots": [0, 5], "proTeamId": 1,
                       "stats": [split("1"), split("1"), split("2"), split("1", 2026)]}}]
    players, logs = espn.build_tables(raw, sched, 2027, now=100_000)
    assert len(logs) == 1 and logs.fp.item() == 10 and logs.opp.item() == 2
    assert players.eligible.item() == ["PG"]


def test_secrets_never_show_in_repr():
    assert "abc" not in repr(espn.LeagueLogin("1", "abc", "abc"))
