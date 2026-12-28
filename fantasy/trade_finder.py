"""Finds trades worth offering, with two sweeter offers ready if the first is turned down.

Three different questions, with three different answers:
- What will it do for you? The trade formula: some of the change in your best lineups, plus some of
  the change in all the points on your roster. tests/trade_model learned how much of each from what
  trades in past seasons really did.
- What will it do for them? The same formula, from their side. Most of what you gain, they lose, so
  trades that help both teams are rarer and smaller.
- Will it look fair to them? Trade value, from season averages, because that's what most people go
  by. It's how much a player adds over a free agent, out of 100, the league's most valuable player.
"""
from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from .team import OPEN_SPOT, Planner

FORMULA = json.loads((Path(__file__).parent / "trade_formula.json").read_text())
FREE_AGENT_RANK = 10     # "a free agent" means the average of this many of the best
DROPS_TRIED = 6
SAMPLE_DAYS = 21         # the first look at a trade only checks this many days
EACH_SIDE = 2            # most players per side in a suggested trade
OPENING_FAIRNESS = 0.85  # value they get / value they give up, in the first offer
STEP = 0.07              # each backup offer has to be at least this much fairer
MOST_FAIR = 1.60         # never suggest overpaying by more than this
MOST_PICKED = 3          # players you can ask to be in every offer, on each side
MIN_TARGET = 10          # trade value; anyone lower isn't worth a trade
MIN_GAIN = 1.0           # points a week you must still gain, even in the last offer
TARGETS_CHECKED = 40
IDEAS_CHECKED = 12
OFFERS_CHECKED = 16      # per target


def trade_values(planner: Planner, rostered: Iterable[int], free: Iterable[int],
                 typical: dict[int, float]) -> dict[int, float]:
    def per_game(pid: int) -> float:
        """Counting games they'll miss, so a star who's out for months isn't a normal free agent."""
        games = sum(pid in points for points in planner.days.values())
        return planner.alone(pid) / games if games else 0.0

    best = sorted(map(per_game, free), reverse=True)[:FREE_AGENT_RANK]
    floor = sum(best) / len(best) if best else 0.0
    # Points already include the chance to play, so dividing by typical gives expected games.
    above = {p: max(0.0, planner.alone(p) * (1 - floor / typical[p])) if typical.get(p, 0) > 0
             else 0.0 for p in rostered}
    top = max(above.values(), default=0.0)
    return {p: 100 * v / top if top else 0.0 for p, v in above.items()}


class Side:
    """One fantasy team, with the parts of a trade check that don't depend on the trade."""

    def __init__(self, planner: Planner, roster: set[int], free: Iterable[int],
                 weights: dict[str, float] | None = None) -> None:
        self.planner, self.roster = planner, set(roster)
        self.weights = weights or FORMULA["trade"]
        self.now = planner.total(self.roster)
        self.weeks = max(len(planner.days), 1) / 7
        # Who'd be missed least, and which free agents would help most.
        self.spare = sorted(self.roster, key=lambda p: self.now - planner.total(self.roster - {p}))
        self.pickups = [m.add for m in planner.moves(self.roster, free, [OPEN_SPOT])]
        by_points = sorted(self.pickups, key=planner.alone, reverse=True)
        self.shortlist = list(dict.fromkeys(self.pickups[:3] + [
            p for slot in planner.slots
            for p in [q for q in by_points if slot in planner.fits.get(q, ())][:2]]))
        self._with_pickup: dict[tuple, set[int]] = {}
        self._alone: dict[int, float] = {}

    def before(self, added: tuple[int, ...]) -> set[int]:
        """The roster to compare with. If a trade opens a spot for a free agent, the trade only
        gets credit if the team couldn't have just added them anyway."""
        if added not in self._with_pickup:
            roster = self.roster
            for pid in added:
                drop = max(roster, key=lambda d: self.planner.total(roster - {d} | {pid}))
                roster = roster - {drop} | {pid}
            self._with_pickup[added] = max((self.roster, roster), key=self.planner.total)
        return self._with_pickup[added]

    def alone(self, pid: int) -> float:
        if pid not in self._alone:
            self._alone[pid] = self.planner.alone(pid)
        return self._alone[pid]

    def after(self, gives: frozenset, gets: frozenset, exact: bool = True,
              ) -> tuple[set[int], tuple, tuple]:
        """The roster after a trade, and who's picked up or dropped to keep it the same size.
        Exact tries several players for that, to fit whatever hole the trade leaves. Otherwise
        it's whoever fits the team best before the trade, which is much faster."""
        roster, extra = self.roster - gives | gets, len(gets) - len(gives)
        added, dropped = [], []
        for _ in range(-extra):
            options = [p for p in (self.shortlist if exact else self.pickups) if p not in roster]
            if options:
                added.append(max(options, key=lambda p: self.planner.total(roster | {p}))
                             if exact else options[0])
                roster = roster | {added[-1]}
        for _ in range(extra):
            options = [p for p in self.spare if p in roster and p not in gets]
            if options:
                dropped.append(max(options[:DROPS_TRIED],
                                   key=lambda p: self.planner.total(roster - {p}))
                               if exact else options[0])
                roster = roster - {dropped[-1]}
        return roster, tuple(added), tuple(dropped)

    def parts(self, before: set[int], after: set[int]) -> dict[str, float]:
        """What the trade formula adds up, in points a week."""
        return {"lineup": (self.planner.total(after) - self.planner.total(before)) / self.weeks,
                "points": (sum(map(self.alone, after - before))
                           - sum(map(self.alone, before - after))) / self.weeks}

    def change(self, gives: frozenset, gets: frozenset, exact: bool = True) -> float:
        """The trade formula: points a week your lineup should gain."""
        roster, added, _ = self.after(gives, gets, exact)
        return sum(self.weights[k] * v for k, v in self.parts(self.before(added), roster).items())


@dataclass(frozen=True)
class Offer:
    gives: frozenset
    gets: frozenset
    you: float        # points a week, by the trade formula
    fairness: float   # trade value they get / trade value they give up
    them: float = 0.0   # points a week for their team, by the same formula


@dataclass(frozen=True)
class Idea:
    team: int
    target: int
    offers: tuple[Offer, ...]   # the opening offer, then one or two backups


def ladder(offers: list[Offer], best_first: bool = False,
           least: float = MIN_GAIN, least_them: float = float("-inf")) -> tuple[Offer, ...]:
    """An opening offer and up to two backups. Each is fairer to them than the last, and does at
    least as much for their team. Picks the set
    with the most backups, then the one that's best for you. With best_first, it always opens with
    whatever gains you the most."""
    good = sorted((o for o in offers if o.fairness >= OPENING_FAIRNESS and o.you >= least
                   and o.them >= least_them),
                  key=lambda o: o.fairness)
    best: tuple[Offer, ...] = ()

    def score(steps: tuple[Offer, ...]) -> tuple[float, int, float]:
        opening = steps[0].you if best_first and steps else float("-inf")
        return opening, len(steps), sum(o.you for o in steps)

    def grow(steps: tuple[Offer, ...]) -> None:
        nonlocal best
        if score(steps) > score(best):
            best = steps
        if len(steps) < 3:
            for o in good:
                if not steps or (o.fairness >= steps[-1].fairness + STEP
                                 and o.you <= steps[-1].you and o.them >= steps[-1].them):
                    grow((*steps, o))
    grow(())
    return best


def groups(roster: Iterable[int], most: int = EACH_SIDE,
           always: frozenset = frozenset()) -> list[frozenset]:
    """Every group of up to this many players that has everyone in always."""
    rest = sorted(set(roster) - always)
    return [always | set(c) for n in range(most - len(always) + 1) for c in combinations(rest, n)
            if always or c]


def find(planner: Planner, mine: set[int], others: dict[int, set[int]], free: list[int],
         values: dict[int, float], keep: Iterable[int] = (), most: int = 5,
         per_team: int = 2, weights: dict[str, float] | None = None,
         offering: Iterable[int] = (), wanting: Iterable[int] = (),
         least: float = MIN_GAIN, both: bool = False) -> list[Idea]:
    """The best trade ideas, never giving up anyone in keep.

    With offering, every offer gives up all of those players (up to MOST_PICKED). With wanting, only
    the teams that have those players are tried, and every offer gets all the ones that team has.
    Either way the ideas are ranked by what you gain, one good offer is enough, and smaller returns
    count too. least is the smallest gain to show, which can be a loss. With both, every offer has
    to make their team better too."""
    offering, wanting = frozenset(offering), frozenset(wanting)
    size, picked = len(offering), bool(offering or wanting)
    if wanting:
        others = {t: r for t, r in others.items() if wanting & r}
    days = sorted(planner.days)
    step = max(1, len(days) // SAMPLE_DAYS)
    quick = Planner({d: planner.days[d] for d in days[::step]}, planner.fits, planner.slots)
    me = Side(quick, mine, free, weights)
    price = lambda ids: sum(values.get(p, 0.0) for p in ids)  # noqa: E731
    my_groups = [(g, price(g)) for g in groups(
        mine - set(keep), MOST_PICKED if wanting else max(EACH_SIDE, min(size + 1, MOST_PICKED)),
        offering)]
    found: dict[tuple[int, int], list[tuple]] = defaultdict(list)
    for team, roster in others.items():
        if not roster:
            continue
        want = wanting & roster
        them = Side(quick, roster, free, weights) if both else None
        for gets in groups(roster, max(EACH_SIDE, size, len(want)), want):
            cost, target = price(gets), max(want or gets, key=lambda p: values.get(p, 0.0))
            if cost <= 0 or (values.get(target, 0.0) < MIN_TARGET and not picked):
                continue
            for gives, paid in my_groups:
                if not OPENING_FAIRNESS <= paid / cost <= MOST_FAIR:
                    continue
                if len(gives) == len(gets) == 2 and min(
                        values.get(p, 0.0) for p in gives | gets) < MIN_TARGET and not picked:
                    continue   # the same as a smaller trade with leftovers attached
                you = me.change(gives, gets, exact=False)
                if (you > least / 2 or least < 0) and (
                        not them or them.change(gets, gives, exact=False) > MIN_GAIN / 2):
                    found[team, target].append((you, gives, gets, paid / cost))
    # A closer look at the best ones, over every day that's left.
    me, sides = Side(planner, mine, free, weights), {}

    def closer(team: int, options: list[tuple], exact: bool) -> list[Offer]:
        if team not in sides:
            sides[team] = Side(planner, others[team], free, weights)
        return [Offer(gives, gets, me.change(gives, gets, exact), fair,
                      sides[team].change(gets, gives, exact)) for _, gives, gets, fair in options]

    least_them = MIN_GAIN if both else float("-inf")

    drafts = []
    ranked = sorted(found, key=lambda k: -max(o[0] for o in found[k]))[:TARGETS_CHECKED]
    for key in ranked:
        # The best for you at every level of fairness, so there's something to fall back on.
        levels: dict[int, int] = defaultdict(int)
        options = []
        for o in sorted(found[key], key=lambda o: -o[0]):
            level = int((o[-1] - OPENING_FAIRNESS) / STEP)
            if levels[level] < 3 and len(options) < OFFERS_CHECKED:
                levels[level] += 1
                options.append(o)
        steps = ladder(closer(key[0], options, exact=False), picked, least, least_them)
        opening = steps[0].you if picked and steps else float("-inf")
        rank = opening, len(steps), sum(o.you for o in steps)
        drafts.append((rank, key, options))
    # Everything that's shown is measured exactly.
    ideas = []
    for _, key, options in sorted(drafts, key=lambda d: d[0], reverse=True)[:IDEAS_CHECKED]:
        if len(steps := ladder(closer(key[0], options, exact=True), picked, least,
                                    least_them)) > (0 if picked else 1):
            ideas.append(Idea(*key, steps))
    ideas.sort(key=lambda i: -i.offers[0].you if picked else
               (-len(i.offers), -sum(o.you for o in i.offers)))
    kept: list[Idea] = []
    for idea in ideas:
        if sum(k.team == idea.team for k in kept) < per_team and len(kept) < most:
            kept.append(idea)
    return kept


@dataclass(frozen=True)
class Checkup:
    """How a team compares with the league, in lineup points a week."""
    points: float
    rank: int
    teams: int
    filled: float            # share of lineup spots filled on an average day
    league_filled: float
    starter: float           # typical game of the best few players
    league_starter: float
    positions: dict[int, float]   # what the same good player would add at each position


BEST_FEW = 7
FLEXIBLE = {0: (0, 5, 7, 8, 11), 1: (1, 5, 7, 8, 11), 2: (2, 6, 7, 8, 9, 10, 11),
            3: (3, 6, 8, 9, 10, 11), 4: (4, 9, 10, 11)}   # lineup slots for PG, SG, SF, PF, C


def checkup(planner: Planner, mine: int, rosters: dict[int, set[int]],
            typical: dict[int, float]) -> Checkup:
    weeks = max(len(planner.days), 1) / 7
    spots = sum(planner.slots.values()) * max(len(planner.days), 1)

    def filled(roster: set[int]) -> float:
        return sum(len(planner.lineup(d, roster)) for d in planner.days) / spots if spots else 0.0

    def starter(roster: set[int]) -> float:
        best = sorted((typical.get(p, 0.0) for p in roster), reverse=True)[:BEST_FEW]
        return sum(best) / len(best) if best else 0.0

    totals = {t: planner.total(r) / weeks for t, r in rosters.items()}
    everyone = list(rosters.values())
    good, new = starter(rosters[mine]), -1
    adds = {}
    for position, slots in FLEXIBLE.items():
        # A few days are enough here. An NBA team plays about 3.4 games a week.
        days = {d: {**p, new: good} for d, p in list(planner.days.items())[::3]}
        trial = Planner(days, {**planner.fits, new: slots}, planner.slots)
        adds[position] = ((trial.total(rosters[mine] | {new}) - trial.total(rosters[mine]))
                          / max(len(days), 1) * 3.4)
    return Checkup(
        totals[mine], 1 + sum(v > totals[mine] for v in totals.values()), len(totals),
        filled(rosters[mine]), sum(map(filled, everyone)) / len(everyone),
        good, sum(map(starter, everyone)) / len(everyone), adds)


def starts(planner: Planner, roster: set[int], pid: int) -> float:
    """The share of a player's games they'd be in a team's best lineup for."""
    days = [d for d, points in planner.days.items() if points.get(pid, 0) > 0]
    return sum(pid in planner.lineup(d, roster) for d in days) / len(days) if days else 0.0


def needs(c: Checkup, positions: dict[int, str]) -> list[str]:
    """What a team is short on, in a few words each."""
    found = []
    if c.starter - c.league_starter < -1:
        found.append("better top players")
    if c.filled - c.league_filled < -0.02:
        found.append("more depth")
    best, worst = max(c.positions, key=c.positions.get), min(c.positions, key=c.positions.get)
    if c.positions[worst] > 0 and c.positions[best] / c.positions[worst] - 1 >= 0.05:
        found.append(f"help at {positions[best + 1]}")
    return found
