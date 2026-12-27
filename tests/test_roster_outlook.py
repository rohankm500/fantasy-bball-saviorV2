import datetime as dt

import pytest

from fantasy.projection import Tracker
from fantasy.roster_outlook import CLOSE, KEEP, UPGRADE, Outlook, outlook, reasons
from fantasy.team import Planner
from fantasy.trade_finder import Side

DAYS = [dt.date(2026, 1, 5) + dt.timedelta(n) for n in range(7)]


def tracker(**minutes):
    t = Tracker()
    t.total = [1000.0, 1000.0]
    for pid, mins in minutes.items():
        t.games[int(pid[1:])] = [{"fp": float(m), "min": float(m)} for m in mins]
    return t


def test_compares_each_player_with_the_best_free_agent():
    points = {1: 30.0, 2: 10.0, 91: 12.0, 92: 11.0}
    planner = Planner({d: points for d in DAYS}, {p: (11,) for p in points}, {11: 2})
    side = Side(planner, {1, 2}, [91, 92], {"lineup": .5, "points": .5})
    best, worst = outlook(side, tracker(p1=[30] * 10, p2=[10] * 10), [91, 92], set(), points)
    assert (best.id, best.instead) == (1, 91) and best.edge == pytest.approx(18 * 7)
    assert (worst.id, worst.instead) == (2, 91) and worst.edge == pytest.approx(-2 * 7)
    assert best.verdict == KEEP and worst.verdict == UPGRADE
    assert "14 points a week better" in reasons(worst, "Free Guy", 10)[0]


def test_a_game_cut_short_by_an_injury_is_pointed_out():
    points = {1: 20.0, 91: 20.0}
    planner = Planner({d: points for d in DAYS}, {p: (11,) for p in points}, {11: 1})
    side, t = Side(planner, {1}, [91]), tracker(p1=[30] * 9 + [8])
    (hurt,) = outlook(side, t, [91], {1}, points)
    assert hurt.cut_short == 8 and hurt.without_it > 20 and hurt.verdict == CLOSE
    assert any("Left the last game early (8 minutes)" in r for r in reasons(hurt, "Free Guy", 20))
    (healthy,) = outlook(side, t, [91], set(), points)
    assert healthy.cut_short is None


def test_reasons():
    def say(**changes):
        o = {"id": 1, "edge": 0, "instead": 2, "games": 30, "average": 20, "lately": 20,
             "minutes": 25, "recent_minutes": 25, "cut_short": None, "without_it": None}
        return " ".join(reasons(Outlook(**{**o, **changes}), "Free Guy", 20))
    assert say() == "About even with Free Guy, the best free agent for that spot."
    assert "Hot: 26 a game" in say(lately=26) and "Cooling off: 15" in say(lately=15)
    assert "Playing more lately" in say(recent_minutes=30)
    assert "Only 1 game this season" in say(games=1, lately=50)
