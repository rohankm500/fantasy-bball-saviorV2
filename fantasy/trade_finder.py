"""Finds trades worth offering that the other manager might really accept.

Four different questions, with four different answers:
- What will it do for you? The trade formula: some of the change in your best lineups, plus some of
  the change in all the points on your roster. tests/trade_model learned how much of each from what
  trades in past seasons really did.
- What will it do for them? The same formula, from their side. A team with a lot of players out also
  cares about the next two weeks.
- Will it look fair to them? Trade value: how much better than a free agent a player is when they
  play, times the games they should play, out of 100, the league's most valuable player.
- Will they say yes? A guess learned from made-up managers in tests/trade_model/accept.py.
"""
from __future__ import annotations

import datetime as dt
import json
import math
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from .team import OPEN_SPOT, Planner

FORMULA = json.loads((Path(__file__).parent / "trade_formula.json").read_text())


@dataclass(frozen=True)
class Rules:
    """What makes an offer worth sending. tests/trade_model/accept.py picks these."""
    fairness: float       # value they get / value they give up has to be at least this
    they_lose: float      # the most points a week their team may lose
    streak: float         # how much of a streak shows up in a player's value
    missed: float         # the most value a player can lose for games they've already missed
    hurt_team: float      # value taken off hurt players on a team with a lot of players out
    hurt_longer: float    # the same, if that team has been hurt for a while
    yes: dict[str, float]   # the weights behind Offer.yes


RULES = Rules(**json.loads((Path(__file__).parent / "trade_accept.json").read_text())["rules"])
FREE_AGENT_RANK = 10     # "a free agent" means the average of this many of the best
DROPS_TRIED = 6
SAMPLE_DAYS = 21         # the first look at a trade only checks this many days
LUCK = 0.8               # how much of a player's extra games in that sample reach the lineup
EACH_SIDE = 2            # most players per side in a suggested trade
STEP = 0.07              # each backup offer has to be at least this much fairer
MOST_FAIR = 1.60         # never suggest overpaying by more than this
MOST_PICKED = 3          # players you can ask to be in every offer, on each side
MIN_TARGET = 10          # trade value; anyone lower isn't worth a trade
MIN_GAIN = 1.0           # points a week you must still gain, even in the last offer
MARGIN = 4.0             # points a week the first look may be off by
TARGETS_CHECKED = 24
IDEAS_CHECKED = 10
OFFERS_CHECKED = 12      # per target
MANY_OUT = 3             # players out. The average team has about 2
A_WHILE = 14             # days out. A team is hurting for a while once MANY_OUT players reach this
SOON = 14                # days that matter most to a team like that
STARS = 50               # a "star" is one of this many best players
LIKELY, MAYBE = 0.50, 0.30   # chances of a yes


def price_cut(share_played: float, missed: float = RULES.missed) -> float:
    """What's left of a player's value after the games they've already missed."""
    return 1 - missed * (1 - share_played)


def hurt_discount(days_out: Iterable[int], rules: Rules = RULES) -> float:
    """What comes off a team's hurt players, from how long each of them has been out. More injuries
    mean the team needs healthy players now, and even more so when it's been going on a while."""
    days_out = list(days_out)
    if len(days_out) < MANY_OUT:
        return 0.0
    return rules.hurt_longer if sum(d >= A_WHILE for d in days_out) >= MANY_OUT else rules.hurt_team


def trade_values(planner: Planner, rostered: Iterable[int], free: Iterable[int],
                 typical: dict[int, float], left: dict[int, float] | None = None,
                 ) -> dict[int, float]:
    """typical is a game they play. left is the share of their value that's left after any cuts."""
    def per_game(pid: int) -> float:
        """Counting games they'll miss, so a star who's out for months isn't a normal free agent."""
        games = sum(pid in points for points in planner.days.values())
        return planner.alone(pid) / games if games else 0.0

    best = sorted(map(per_game, free), reverse=True)[:FREE_AGENT_RANK]
    floor = sum(best) / len(best) if best else 0.0
    # Points already include the chance to play, so dividing by typical gives expected games.
    above = {p: max(0.0, planner.alone(p) * (1 - floor / typical[p])) * (left or {}).get(p, 1.0)
             if typical.get(p, 0) > 0 else 0.0 for p in rostered}
    top = max(above.values(), default=0.0)
    return {p: 100 * v / top if top else 0.0 for p, v in above.items()}


class Side:
    """One fantasy team, with the parts of a trade check that don't depend on the trade."""

    def __init__(self, planner: Planner, roster: set[int], free: Iterable[int],
                 weights: dict[str, float] | None = None, full: Planner | None = None) -> None:
        """If planner only has a sample of the days, full is the one with all of them."""
        self.planner, self.roster = planner, set(roster)
        self.weights = weights or FORMULA["trade"]
        self.now = planner.total(self.roster)
        self.weeks = max(len(planner.days), 1) / 7
        self.full = full or planner
        self.full_weeks = max(len(self.full.days), 1) / 7
        # Who'd be missed least, and which free agents would help most.
        self.spare = sorted(self.roster, key=lambda p: self.now - planner.total(self.roster - {p}))
        self.pickups = [m.add for m in planner.moves(self.roster, free, [OPEN_SPOT])]
        by_points = sorted(self.pickups, key=planner.alone, reverse=True)
        self.shortlist = list(dict.fromkeys(self.pickups[:3] + [
            p for slot in planner.slots
            for p in [q for q in by_points if slot in planner.fits.get(q, ())][:2]]))
        self._with_pickup: dict[tuple, set[int]] = {}
        self._alone: dict[int, tuple[float, float]] = {}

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

    def alone(self, pid: int) -> tuple[float, float]:
        """A player's points a week, over every day and over the planner's days."""
        if pid not in self._alone:
            self._alone[pid] = (self.full.alone(pid) / self.full_weeks,
                                self.planner.alone(pid) / self.weeks)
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
        lineup = (self.planner.total(after) - self.planner.total(before)) / self.weeks
        points, sampled = (sum(self.alone(p)[n] for p in after - before)
                           - sum(self.alone(p)[n] for p in before - after) for n in (0, 1))
        # A player can have more games than usual on the sampled days. Take most of that luck out.
        return {"lineup": lineup + LUCK * (points - sampled), "points": points}

    def change(self, gives: frozenset, gets: frozenset, exact: bool = True) -> float:
        """The trade formula: points a week your lineup should gain."""
        roster, added, _ = self.after(gives, gets, exact)
        return sum(self.weights[k] * v for k, v in self.parts(self.before(added), roster).items())


def chance_of_yes(fairness: float, them: float, soon: float, weights: dict[str, float]) -> float:
    """A guess at whether they'd accept, from how it looks and what it does for their team."""
    x = (weights["base"] + weights["fairness"] * math.log(max(fairness, 0.05))
         + weights["them"] * them + weights["soon"] * soon)
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))


@dataclass(frozen=True)
class Offer:
    gives: frozenset
    gets: frozenset
    you: float        # points a week, by the trade formula
    fairness: float   # trade value they get / trade value they give up
    them: float = 0.0   # points a week for their team, by the same formula
    soon: float = 0.0   # the same for them, but only the next SOON days
    you_soon: float = 0.0
    yes: float = 1.0    # a guess at the chance they accept

    @property
    def score(self) -> float:
        """What it's worth to offer: your gain, if they say yes."""
        return self.you * self.yes if self.you > 0 else self.you

    @property
    def answer(self) -> str:
        return ("Likely yes" if self.yes >= LIKELY else "Maybe" if self.yes >= MAYBE
                else "Long shot")


@dataclass(frozen=True)
class Idea:
    team: int
    target: int
    offers: tuple[Offer, ...]   # the opening offer, then up to two backups


@dataclass(frozen=True)
class Found:
    small: list[Idea]    # you gain, and they lose little or nothing
    both: list[Idea]     # their team gets better too


def ladder(offers: list[Offer]) -> tuple[Offer, ...]:
    """The offer that's worth the most to send, then up to two backups. Each backup is fairer to
    them than the last, and does at least as much for their team."""
    if not offers:
        return ()
    steps = [max(offers, key=lambda o: (o.score, o.fairness))]
    while len(steps) < 3:
        last = steps[-1]
        after = [o for o in offers if o.fairness >= last.fairness + STEP and o.you <= last.you
                 and o.them >= last.them]
        if not after:
            break
        steps.append(max(after, key=lambda o: (o.you, o.fairness)))
    return tuple(steps)


def groups(roster: Iterable[int], most: int = EACH_SIDE,
           always: frozenset = frozenset()) -> list[frozenset]:
    """Every group of up to this many players that has everyone in always."""
    rest = sorted(set(roster) - always)
    return [always | set(c) for n in range(most - len(always) + 1) for c in combinations(rest, n)
            if always or c]


def first_days(planner: Planner, most: int) -> Planner:
    """The same planner, for only the next few days."""
    if not planner.days:
        return planner
    end = min(planner.days) + dt.timedelta(most)
    return Planner({d: p for d, p in planner.days.items() if d < end}, planner.fits, planner.slots)


def find(planner: Planner, mine: set[int], others: dict[int, set[int]], free: list[int],
         values: dict[int, float], keep: Iterable[int] = (), most: int = 5,
         per_team: int = 2, weights: dict[str, float] | None = None,
         offering: Iterable[int] = (), wanting: Iterable[int] = (),
         many_out: Iterable[int] = (), rules: Rules = RULES, any_price: bool = False) -> Found:
    """The best trade ideas, never giving up anyone in keep.

    With offering, every offer gives up all of those players (up to MOST_PICKED). With wanting, only
    the teams that have those players are tried, and every offer gets all the ones that team has.
    many_out are teams with a lot of players out: a trade that helps them over the next SOON days is
    fine too. any_price skips the limits on what each team loses, to show what a player would cost."""
    offering, wanting, many_out = frozenset(offering), frozenset(wanting), set(many_out)
    size, picked = len(offering), bool(offering or wanting)
    if wanting:
        others = {t: r for t, r in others.items() if wanting & r}
    others = {t: r for t, r in others.items() if r}
    days = sorted(planner.days)
    step = max(1, len(days) // SAMPLE_DAYS)
    quick = Planner({d: planner.days[d] for d in days[::step]}, planner.fits, planner.slots)
    near = first_days(planner, SOON)
    price = lambda ids: sum(values.get(p, 0.0) for p in ids)  # noqa: E731

    def section(o: Offer, team: int, margin: float = 0.0) -> str | None:
        if any_price:
            return "small"
        if o.you < MIN_GAIN - margin:
            return None
        if o.them >= MIN_GAIN:
            return "both"
        fine = o.them >= -rules.they_lose - margin
        return "small" if fine or (o.soon >= MIN_GAIN - margin and team in many_out) else None

    me = Side(quick, mine, free, weights, planner)
    my_groups = [(g, price(g)) for g in groups(
        mine - set(keep), MOST_PICKED if wanting else max(EACH_SIDE, min(size + 1, MOST_PICKED)),
        offering)]
    first_look: dict[str, dict[tuple, list[Offer]]] = {
        "small": defaultdict(list), "both": defaultdict(list)}
    soon_sides = {t: Side(near, r, free, weights) for t, r in others.items()}
    for team, roster in others.items():
        want, them = wanting & roster, Side(quick, roster, free, weights, planner)
        for gets in groups(roster, max(EACH_SIDE, size, len(want)), want):
            cost, target = price(gets), max(want or gets, key=lambda p: values.get(p, 0.0))
            if cost <= 0 or (values.get(target, 0.0) < MIN_TARGET and not picked):
                continue
            for gives, paid in my_groups:
                if not rules.fairness <= paid / cost <= MOST_FAIR:
                    continue
                if len(gives) == len(gets) == 2 and min(
                        values.get(p, 0.0) for p in gives | gets) < MIN_TARGET and not picked:
                    continue   # the same as a smaller trade with leftovers attached
                you = me.change(gives, gets, exact=False)
                if you < MIN_GAIN / 2 and not any_price:
                    continue
                change = them.change(gets, gives, exact=False)
                soon = soon_sides[team].change(gets, gives, exact=False)
                o = Offer(gives, gets, you, paid / cost, change, soon,
                          yes=chance_of_yes(paid / cost, change, soon, rules.yes))
                if name := section(o, team, MARGIN):
                    first_look[name][team, target].append(o)
                    if name == "both" and change < MIN_GAIN + MARGIN:   # could go either way
                        first_look["small"][team, target].append(o)
                    elif name == "small" and change > MIN_GAIN - MARGIN and not any_price:
                        first_look["both"][team, target].append(o)

    # A closer look at the best ones, over every day that's left.
    me, me_soon, sides = Side(planner, mine, free, weights), Side(near, mine, free, weights), {}
    known: dict[tuple, Offer] = {}

    def closer(o: Offer, team: int, exact: bool) -> Offer:
        if (o.gives, o.gets, exact) not in known:
            if team not in sides:
                sides[team] = Side(planner, others[team], free, weights)
            change = sides[team].change(o.gets, o.gives, exact)
            soon = soon_sides[team].change(o.gets, o.gives, exact)
            known[o.gives, o.gets, exact] = Offer(
                o.gives, o.gets, me.change(o.gives, o.gets, exact), o.fairness, change, soon,
                me_soon.change(o.gives, o.gets, exact) if exact else 0.0,
                chance_of_yes(o.fairness, change, soon, rules.yes))
        return known[o.gives, o.gets, exact]

    result = {}
    for name, found in first_look.items():
        ranked = sorted(found, key=lambda k: -max(o.score for o in found[k]))[:TARGETS_CHECKED]
        drafts = []
        for team, target in ranked:
            # The best for you at every level of fairness, so there's something to fall back on.
            levels: dict[int, int] = defaultdict(int)
            options = []
            for o in sorted(found[team, target], key=lambda o: -o.score):
                level = int((o.fairness - rules.fairness) / STEP)
                if levels[level] < 3 and len(options) < OFFERS_CHECKED:
                    levels[level] += 1
                    options.append(o)
            near_enough = [c.score for o in options
                           if section(c := closer(o, team, False), team, MARGIN / 2)]
            if near_enough:
                drafts.append((max(near_enough), team, target, options))
        # Everything that's shown is measured exactly.
        ideas = []
        for _, team, target, options in sorted(drafts, key=lambda d: -d[0])[:IDEAS_CHECKED]:
            if steps := ladder([c for o in options
                                if section(c := closer(o, team, True), team) == name]):
                ideas.append(Idea(team, target, steps))
        kept: list[Idea] = []
        for idea in sorted(ideas, key=lambda i: -i.offers[0].score):
            if sum(k.team == idea.team for k in kept) < per_team and len(kept) < most:
                kept.append(idea)
        result[name] = kept
    return Found(**result)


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
