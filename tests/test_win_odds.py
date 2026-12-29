import datetime as dt

import numpy as np
import pandas as pd
import pytest

from fantasy import espn, win_odds
from fantasy.espn import Matchup
from fantasy.win_odds import SHOWS_UP, Game, chance_to_win, last_day, play_out

DAY = dt.date(2027, 1, 4)
FITS = {p: (0,) for p in range(1, 9)}


def final(score=0, roster=(1,), games=None, slots=None, seed=1, **more):
    games = {1: Game(30)} if games is None else games
    return play_out(score, roster, {DAY: games} if games else {}, FITS, slots or {0: 1},
                    np.random.default_rng(seed), 40_000, **more)


def test_nothing_left_means_the_score_is_final():
    done = final(100, games={})
    assert (done == 100).all()
    assert chance_to_win(done, final(99, games={})) == 1
    assert chance_to_win(done, done) == .5


def test_average_and_spread():
    x = final(100)
    assert x.mean() == pytest.approx(100 + 30 * SHOWS_UP, abs=.3)
    assert 12 < x.std() < 17
    assert final(100, games={1: Game(30, chance=.5)}).mean() == pytest.approx(
        100 + 15 * SHOWS_UP, abs=.3)


def test_the_bench_only_plays_when_a_starter_sits():
    both = {1: Game(30, chance=.5), 2: Game(20)}
    assert final(roster=(1, 2), games=both).mean() == pytest.approx(25 * SHOWS_UP, abs=.4)
    assert final(roster=(1, 2), games=both, slots_on={DAY: {0: 0}}).mean() == 0


def test_games_under_way_count_for_what_is_left():
    half = final(games={}, playing={1: Game(30, left=.5)})
    assert half.mean() == pytest.approx(15, abs=.3) and half.std() < final().std()
    assert final(games={}, playing={2: Game(30)}).mean() == 0       # not on this team


def test_points_by_day_add_up_to_the_final():
    days = {DAY: {1: Game(30)}, DAY + dt.timedelta(1): {1: Game(20), 2: Game(10)}}
    by_day = {}
    x = play_out(100, (1, 2, 3), days, FITS, {0: 2}, np.random.default_rng(1), 40_000,
                 playing={3: Game(40, left=.5)}, by_day=by_day)
    assert 100 + sum(by_day.values()) == pytest.approx(x.mean())
    assert by_day == pytest.approx({None: 20, **dict.fromkeys(days, 30 * SHOWS_UP)}, abs=.4)


def test_a_better_team_wins_more_and_a_lead_matters_more_late():
    strong, weak = {p: Game(40) for p in (1, 2, 3)}, {p: Game(30) for p in (1, 2, 3)}
    a = final(roster=(1, 2, 3), games=strong, slots={0: 3})
    b = final(roster=(1, 2, 3), games=weak, slots={0: 3}, seed=2)
    assert .6 < chance_to_win(a, b) < .95
    early = chance_to_win(final(20, (1, 2, 3), weak, {0: 3}), b)
    late = chance_to_win(final(20, (1,), {1: Game(30)}), final(seed=2))
    assert .5 < early < late


def test_matchups_end_on_sunday():
    def season(*dates):
        return pd.DataFrame({"date": dates, "period": [(d - DAY).days + 1 for d in dates]})
    monday = [DAY + dt.timedelta(d) for d in range(0, 40)]
    sunday = DAY + dt.timedelta(6)
    assert last_day(season(*monday), 1) == (DAY, sunday)
    assert last_day(season(*monday), 1, weeks=2) == (DAY, sunday + dt.timedelta(7))
    assert last_day(season(*monday[1:]), 1) == (DAY, sunday)       # no games on the first day
    allstar = [d for d in monday if not 4 <= (d - DAY).days <= 9]
    assert last_day(season(*allstar), 1) == (DAY, sunday + dt.timedelta(7))


def test_reading_matchups():
    side = lambda t, p, live, days: {"teamId": t, "totalPoints": p, "totalPointsLive": live,
                                     "pointsByScoringPeriod": dict.fromkeys(days, 1.0)}
    found, began = espn._matchups([
        {"matchupPeriodId": 1, "home": side(1, 9, 9, ["1"]), "away": side(2, 9, 9, ["1"])},
        {"matchupPeriodId": 2, "home": side(1, 50, 62, ["8", "9"]),
         "away": side(2, 40, None, ["8"])},
        {"matchupPeriodId": 2, "home": side(3, 10, 0, ["8"])}], 2)
    assert found == (Matchup((1, 2), (62, 40)), Matchup((3,), (10,))) and began == 8
    assert espn._matchups([], 2) == ((), None)


def test_spreads_are_sensible():
    assert .8 < win_odds.SHOWS_UP < 1 and 0 < win_odds.TEAM_SPREAD < .2
