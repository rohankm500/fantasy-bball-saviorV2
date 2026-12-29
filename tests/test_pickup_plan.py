import datetime as dt
import itertools
import random

import pytest

from fantasy.pickup_plan import Choice, Scheduler, Step, open_spots
from fantasy.team import Planner

D = [dt.date(2026, 1, 5) + dt.timedelta(n) for n in range(7)]
UTIL = (11,)


def scheduler(days, roster, drops, free, spots=1, move_days=None):
    ids = {p for d in days for p in d}
    return Scheduler(Planner(dict(zip(D, days)), {p: UTIL for p in ids}, {11: spots}), roster,
                     drops, free, move_days)


def test_streams_one_spot_through_the_week():
    # Player 1 only plays Monday. 2 plays Tuesday, 3 plays Wednesday and Thursday.
    s = scheduler([{1: 20}, {2: 15}, {3: 12}, {3: 12}], {1}, [1], [2, 3])
    plans = s.plans(5)
    assert [v for v, _ in plans] == [20, 44, 59]            # and a third add wouldn't help
    assert plans[1][1] == (Step(D[2], 3, 1),)
    assert plans[2][1] == (Step(D[1], 2, 1), Step(D[2], 3, 2))
    assert s.gains(plans[2][1]) == [15, 24]


def test_only_drops_who_it_may_and_uses_open_spots():
    days = [{1: 5, 2: 30}, {1: 5, 2: 30}]
    assert scheduler(days, {1}, [], [2]).plans(3) == [(10, ())]
    (_, plan) = scheduler(days, {1}, open_spots(1), [2]).plans(3)[-1]
    assert plan == (Step(D[0], 2, 0),)


def test_no_moves_on_days_that_are_too_late():
    s = scheduler([{2: 30}, {2: 30}], {1}, [1], [2], move_days=[D[1]])
    assert s.plans(1)[-1] == (30, (Step(D[1], 2, 1),))


def valid(s, plan):
    """Everyone dropped is on the team, allowed to be dropped, and nobody is added twice."""
    roster = set(s.roster)
    for step in plan:
        assert step.drop in roster and step.add not in roster
        assert step.drop in s.drops or step.drop in {x.add for x in plan}
        roster = roster - {step.drop} | {step.add}
    assert [x.date for x in plan] == sorted(x.date for x in plan)
    assert len({x.add for x in plan}) == len(plan)


def every_plan(s, most):
    """The true best, by trying everything."""
    best = {n: s.value(()) for n in range(most + 1)}

    def go(plan, roster):
        best[len(plan)] = max(best[len(plan)], s.value(plan))
        if len(plan) == most:
            return
        for date in s.days:
            if plan and date < plan[-1].date:
                continue
            for add, drop in itertools.product(s.free - {x.add for x in plan}, roster):
                if add not in roster and (drop in s.drops or drop in {x.add for x in plan}):
                    go((*plan, Step(date, add, drop)), roster - {drop} | {add})
    go((), s.roster)
    return best


def test_close_to_the_best_possible_plan():
    rng, short = random.Random(5), []
    for _ in range(40):
        ids = range(1, 8)
        days = [{p: rng.randint(5, 40) for p in ids if rng.random() < .5} for _ in range(4)]
        s = scheduler(days, {1, 2, 3}, [1, 2], [4, 5, 6, 7], spots=2)
        found, best = s.plans(3), every_plan(s, 3)
        for n, (value, plan) in enumerate(found):
            valid(s, plan)
            assert len(plan) == n and value == pytest.approx(s.value(plan))
        top = max(best.values())
        short.append(1 - found[-1][0] / top)
        assert found[-1][0] <= top + 1e-6
    assert max(short) < .03 and sum(x > 1e-9 for x in short) <= 3


def test_what_if_plans_the_rest_around_your_picks():
    s = scheduler([{1: 20}, {2: 15, 4: 9}, {3: 12}, {3: 12}], {1}, [1], [2, 3, 4])
    value, plan = s.what_if(Choice(D[1], ((4, None),)), 5)
    assert value == 53 and plan == (Step(D[1], 4, 1), Step(D[2], 3, 4))
    assert s.what_if(Choice(D[1], ((4, 1),)), 1) == (29, (Step(D[1], 4, 1),))   # out of adds
    assert s.what_if(Choice(D[1], ()), 5) == (44, (Step(D[2], 3, 1),))          # skips the day
    assert s.what_if(Choice(D[1], ((2, None), (4, None))), 5) is None           # one spot to use


def test_what_if_keeps_your_choices_and_stays_close_to_the_best():
    rng, short = random.Random(8), []
    for _ in range(40):
        ids = range(1, 8)
        days = [{p: rng.randint(5, 40) for p in ids if rng.random() < .5} for _ in range(4)]
        s = scheduler(days, {1, 2, 3}, [1, 2], [4, 5, 6, 7], spots=2)
        drop = rng.choice([None, 1, 3])         # 3 is only dropped because you said so
        value, plan = s.what_if(Choice(D[2], ((4, drop),)), 3, s.plans(3)[-1][1])
        mine = [x for x in plan if x.date == D[2]]
        assert [x.add for x in mine] == [4] and drop in (None, mine[0].drop) and len(plan) <= 3
        assert value == pytest.approx(s.value(plan))
        roster = set(s.roster)
        for x in plan:
            assert x.drop in roster and (x in mine or x.drop != 3)
            roster = roster - {x.drop} | {x.add}

        best = 0

        def go(steps, roster):
            nonlocal best
            if any(x.add == 4 for x in steps):
                best = max(best, s.value(steps))
            if len(steps) == 3:
                return
            for date in s.days:
                if steps and date < steps[-1].date:
                    continue
                if date == D[2] and any(x.date == date for x in steps):
                    continue
                for add in s.free - {x.add for x in steps}:
                    if (add == 4) != (date == D[2]):
                        continue
                    for d in roster:
                        if (d == drop if add == 4 and drop else d != 3):
                            go((*steps, Step(date, add, d)), roster - {d} | {add})
        go((), s.roster)
        assert value <= best + 1e-6
        short.append(1 - value / best)
    # With so few players to move, one missed swap costs a lot, so this looks at the average.
    assert sum(short) / len(short) < .02


def test_what_if_with_the_same_picks_is_never_worse():
    rng = random.Random(3)
    for _ in range(40):
        days = [{p: rng.randint(5, 40) for p in range(1, 12) if rng.random() < .5}
                for _ in range(6)]
        s = scheduler(days, {1, 2, 3, 4}, [1, 2, 3], range(5, 12), spots=3)
        value, plan = s.plans(4)[-1]
        for date in s.days:
            picks = tuple((x.add, None) for x in plan if x.date == date)
            assert s.what_if(Choice(date, picks), 4, plan)[0] >= value - 1e-6


def test_says_who_has_no_lineup_spot():
    s = scheduler([{1: 20, 2: 25, 3: 30}, {1: 20}], {1, 3}, [3], [2])
    assert s.benched(()) == {D[0]: [1]}
    assert s.benched((Step(D[0], 2, 3),)) == {D[0]: [1]}
    assert scheduler([{1: 20, 2: 0}], {1, 2}, [], []).benched(()) == {}     # out, so no warning
