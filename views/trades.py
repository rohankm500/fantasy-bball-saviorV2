"""Trades: what your team needs, trades to offer, and a calculator for any trade."""
from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass

import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, POSITIONS, TEAMS, League, NbaData
from fantasy.injuries import chance
from fantasy.projection import Tracker
from fantasy.team import Planner
from fantasy.trade_finder import (MIN_GAIN, MIN_TARGET, MOST_PICKED, Checkup, Idea, Side,
                                  checkup, find, needs, starts, trade_values)

from .league import been_hurt, fits, held, remember, tracker_now, typical_games

FREE_AGENTS = 30
CLOSE = 2.0      # points a week, too little to call a winner


def outlook(nba: NbaData, per_game: dict[int, float], ids: set[int], games: pd.DataFrame,
            today: dt.date) -> dict[dt.date, dict[int, float]]:
    """Each player's points on every day their team plays, less any games they're hurt for."""
    dates: dict[int, list] = {}
    for g in games.itertuples():
        for team in (g.home, g.away):
            dates.setdefault(team, []).append(g.date)
    days: dict[dt.date, dict[int, float]] = {}
    for p in nba.players[nba.players["id"].isin(ids)].to_dict("records"):
        points = per_game[p["id"]]
        for date in dates.get(p["team"], []):
            days.setdefault(date, {})[p["id"]] = points * chance(
                p["injury"], p["word"], p["returns"], date, today)
    return days


def comparison(nba: NbaData, tracker: Tracker, typical: dict[int, float], planner: Planner,
               values: dict[int, float], gives: list[int], gets: list[int]) -> pd.DataFrame:
    info, rows = nba.players.set_index("id"), []
    for side, ids in (("You give", gives), ("You get", gets)):
        for pid in ids:
            p, played = info.loc[pid], tracker.games.get(pid, [])
            back = p["returns"]
            rows.append({
                "Side": side, "Player": p["name"], "Team": TEAMS[p["team"]],
                **({"Trade value": values.get(pid, 0.0)} if values else {}),
                "Per game": typical[pid],
                "Games left": sum(pid in d for d in planner.days.values()),
                "Rest of season": planner.alone(pid),
                "Season avg": sum(g["fp"] for g in played) / len(played) if played else None,
                "Heads up": "" if p["injury"] == "ACTIVE" else "⚠️ " + (
                    "Day-to-day" if p["injury"] == "DAY_TO_DAY" else "Out")
                    + (f", expected back {back.month}/{back.day}" if back else "")})
    return pd.DataFrame(rows)


def verdict(name: str, change: float) -> str:
    if abs(change) < CLOSE:
        return f"**{name}:** about even ({change:+.1f} points a week)."
    return (f"**{name}:** {'better' if change > 0 else 'worse'} by about {abs(change):.1f} "
            "points a week.")


def show_checkup(c: Checkup, planner: Planner, mine: set[int], free: list[int],
                 can_drop: list[int], values: dict[int, float], names: dict[int, str]) -> None:
    """What would improve this team, from biggest to smallest."""
    a, b, d = st.columns(3)
    a.metric("Projected lineup points a week", f"{c.points:,.0f}",
             f"#{c.rank} of {c.teams} in your league", delta_color="off", delta_arrow="off")
    b.metric("Your 7 best players, per game", f"{c.starter:.1f}",
             f"{c.starter - c.league_starter:+.1f} vs league average")
    d.metric("Lineup spots you fill on a normal day", f"{c.filled:.0%}",
             f"{100 * (c.filled - c.league_filled):+.0f} points vs league average")

    stars, depth = c.starter - c.league_starter, 100 * (c.filled - c.league_filled)
    if stars < -1:
        st.markdown("- **Get better players at the top.** Your best 7 are behind the league's. "
                    "Two good players for one great one is the kind of trade to look for.")
    if depth < -2:
        st.markdown("- **Get more bodies.** You leave more lineup spots empty than most teams. One "
                    "great player for two good ones would help.")
    if stars >= -1 and depth >= -2:
        st.markdown("- **No big hole.** Your top players and your depth both hold up. Look for "
                    "trades where you win a little.")
    best, worst = max(c.positions, key=c.positions.get), min(c.positions, key=c.positions.get)
    top, low = c.positions[best], c.positions[worst]
    if low > 0 and top / low - 1 >= 0.05:
        st.markdown(f"- **Aim for a {POSITIONS[best + 1]}.** The same good player would add "
                    f"{top - low:.0f} more points a week there than at {POSITIONS[worst + 1]}.")
    else:
        st.markdown("- **Don't worry about position.** The same good player would help you about "
                    "as much at any spot, so just get the best one.")
    side = Side(planner, mine, [])
    spare = [p for p in side.spare if values.get(p, 0) >= 5 and p not in held()][:3]
    if spare:
        st.markdown("- **Offer these first:** " + ", ".join(
            f"{names[p]} (value {values[p]:.0f})" for p in spare)
            + ". Other teams would want them, and your lineup would miss them least.")
    weeks = max(len(planner.days), 1) / 7
    plan = [m for m in planner.plan(mine, free, can_drop, 3, 2 * weeks)] if can_drop else []
    if plan:
        st.markdown("- **Free upgrades, no trade needed:** " + ", ".join(
            f"{names[m.add]} for {names[m.drop]} ({m.gain / weeks:+.0f} a week)" for m in plan)
            + ". This looks at the rest of the season, so some may be hurt right now.")


LABELS = ("Open with", "If they push back", "Final offer")


def load_offer(team_id: int, other: int, gives: list[int], gets: list[int]) -> None:
    st.session_state.update({"trade_with": other, f"give_{team_id}": gives, f"get_{other}": gets})


def show_idea(idea: Idea, league: League, team_id: int, values: dict[int, float],
              names: dict[int, str], hurt: set[int], planner: Planner,
              rosters: dict[int, set[int]], check: Checkup, open_first: bool) -> None:
    def side(ids: frozenset) -> str:
        ranked = sorted(ids, key=lambda p: -values.get(p, 0))
        listed = " + ".join(("⚠️ " if p in hurt else "")
                            + f"{names[p]} ({values.get(p, 0):.0f})" for p in ranked)
        return listed + (f" = {sum(values.get(p, 0) for p in ids):.0f}" if len(ids) > 1 else "")

    team, first = league.teams[idea.team].name, idea.offers[0]
    with st.expander(f"{names[idea.target]} from {team}: "
                     f"{'up to ' if first.you > 0 else ''}{first.you:+.0f} points a week",
                     expanded=open_first):
        st.table(pd.DataFrame([{
            "Offer": LABELS[n], "You give (value)": side(o.gives), "You get (value)": side(o.gets),
            "For you": f"{o.you:+.0f} a week", "For them": f"{o.them:+.0f} a week",
            "Looks fair to them": f"{o.fairness:.0%}",
        } for n, o in enumerate(idea.offers)]).set_index("Offer"))
        st.markdown(their_side(idea, team, values, names, planner, rosters, check))
        if len(idea.offers) < len(LABELS):
            kind = "backup" if len(idea.offers) == 1 else "third"
            st.caption(f"There's no good {kind} offer here.")
        for n, (o, column) in enumerate(zip(idea.offers, st.columns(len(LABELS)))):
            column.button(f"Check: {LABELS[n].lower()}", width="stretch",
                          key=f"load_{idea.team}_{idea.target}_{n}", on_click=load_offer,
                          args=(team_id, idea.team, sorted(o.gives), sorted(o.gets)))


def their_side(idea: Idea, team: str, values: dict[int, float], names: dict[int, str],
               planner: Planner, rosters: dict[int, set[int]], check: Checkup) -> str:
    """What the other team is short on, and who they'd really use."""
    short = needs(check, POSITIONS)
    fine = "nothing stands out. Their top players and depth both hold up."
    lines = [f"- **What {team} needs:** " + (f"{' and '.join(short)}." if short else fine)]
    used: dict[int, float] = {}
    for o in idea.offers:
        for p in o.gives:
            used.setdefault(p, starts(planner, rosters[idea.team] - o.gets | o.gives, p))
    ranked = sorted(used, key=lambda p: -values.get(p, 0))
    lines.append("- **How often they'd start them:** "
                 + ", ".join(f"{names[p]} {used[p]:.0%}" for p in ranked) + " of games.")
    best = max(o.them for o in idea.offers)
    if best < -CLOSE:
        lines.append("- **Be ready for a no.** It looks fair by season average, but their team "
                     "would really get worse.")
    elif min(o.them for o in idea.offers) >= MIN_GAIN:
        lines.append("- **Your pitch:** this makes both teams better.")
    return "\n".join(lines)


def show_ideas(nba: NbaData, league: League, team_id: int, planner: Planner,
               rosters: dict[int, set[int]], free: list[int], values: dict[int, float],
               names: dict[int, str], typical: dict[int, float], key: tuple) -> None:
    left, wanted = st.columns([1, 2])
    middle, right = st.columns(2)
    others = [t for t in rosters if t != team_id]
    only = left.selectbox("Look at", [None, *others], key="ideas_team",
                          format_func=lambda t: league.teams[t].name if t else "Every team")
    mine = rosters[team_id]
    holding = held() & mine
    owner = {p: t for t in ([only] if only else others) for p in rosters[t]}
    wanting = wanted.multiselect(
        "Players you want", sorted(owner, key=lambda p: -values[p]),
        key=f"wanting_{team_id}_{only}",
        format_func=lambda p: f"{names[p]} ({league.teams[owner[p]].name})" if p in owner
        else names.get(p, ""), max_selections=MOST_PICKED, placeholder="Anyone",
        help=f"Pick up to {MOST_PICKED}. Players on the same team come in one deal. If they're on "
             "different teams, you'll get separate deals for each team.")
    choices = sorted(mine - holding, key=lambda p: -values[p])
    suffix = "_".join(map(str, [team_id, *sorted(holding)]))
    offering = middle.multiselect(
        "Players you want to trade", choices, format_func=names.get, key=f"offering_{suffix}",
        max_selections=MOST_PICKED, placeholder="Anyone",
        help=f"Pick up to {MOST_PICKED}. Every offer will include all of them, sometimes with "
             "another player added, and the best return comes first.")
    keep = right.multiselect("Players you won't trade", choices, format_func=names.get,
                             key=f"untouchable_{suffix}", placeholder="Nobody")
    if both := set(offering) & set(keep):
        st.warning(f"{' and '.join(names[p] for p in both)} can't be on both lists. Take "
                   f"{'them' if len(both) > 1 else 'that player'} off one.")
        return
    if holding:
        right.caption("Also keeping " + ", ".join(names[p] for p in holding)
                      + ", because you're holding them on the My team tab.")
    keep = holding | set(keep)
    both = st.toggle(
        "Must help both teams", key="both_teams",
        help="Only shows trades that make their team better too. They're more likely to say yes, "
             "but you'll usually gain much less.")
    asked = (key, team_id, only, frozenset(keep), frozenset(offering), frozenset(wanting),
             both)
    if st.button("Find trades", type="primary"):
        st.session_state["ideas_for"] = asked
    if st.session_state.get("ideas_for") != asked:
        st.caption("Tries thousands of trades with up to three players on each side. It takes a "
                   "few seconds.")
        return

    def search(least: float) -> list[Idea]:
        return find(planner, mine, {t: rosters[t] for t in ([only] if only else others)}, free,
                    values, keep, per_team=5 if only or wanting else 2, offering=offering,
                    wanting=wanting, least=least, both=both)
    with st.spinner("Trying trades…"):
        ideas = remember("ideas", asked, lambda: search(MIN_GAIN))
        costly = bool(wanting and not ideas and not both)
        if costly:      # show the price anyway
            ideas = remember("costly_ideas", asked, lambda: search(float("-inf")))
    who = " + ".join(names[p] for p in wanting)
    if not ideas:
        if both:
            st.write("No trade here helps both teams. Turn off **Must help both teams** to see "
                     "trades that only have to look fair to them.")
        elif wanting:
            st.write(f"I couldn't find a deal for {who} that would look fair to them. You may not "
                     "have enough trade value to offer, or everyone you'd need to offer is on your "
                     "won't trade or holding lists.")
        elif offering:
            st.write(f"No trade with {' and '.join(names[p] for p in offering)} helps you and "
                     "still looks fair to them, so you're better off keeping "
                     f"{'them' if len(offering) > 1 else 'that player'}. You could also try "
                     "another team, or allow more of your players.")
        else:
            st.write("No trade here helps you and still looks fair to them. Try another team, or "
                     "allow more of your players.")
        return
    if costly:
        st.warning(f"No fair deal for {who} helps you. These are the ones that cost you the least.")
    elif wanting:
        st.markdown(f"**Best deals to get {who}**, from the most you'd gain down:")
        teams = {owner[p] for p in wanting}
        missing = teams - {i.team for i in ideas}
        if missing:
            st.caption("No deal that helps you with "
                       + " or ".join(league.teams[t].name for t in missing) + ".")
    elif offering:
        st.markdown(f"**Best returns for {' + '.join(names[p] for p in offering)}**, from the most "
                    "you'd gain down:")
    if offering:
        small = [names[p] for p in offering if values[p] < MIN_TARGET]
        if small:
            st.caption(f"{' and '.join(small)} won't bring back much alone, because other teams "
                       "can find about the same in free agency. Most of the return comes from the "
                       "other players in the deal.")
    hurt = set(nba.players.loc[nba.players["injury"] != "ACTIVE", "id"])
    for n, idea in enumerate(ideas):
        check = remember(f"checkup_{idea.team}", (key, idea.team),
                         lambda idea=idea: checkup(planner, idea.team, rosters, typical))
        show_idea(idea, league, team_id, values, names, hurt, planner, rosters, check, n == 0)
    st.caption("⚠️ means hurt right now. Their value already leaves out games they should miss. "
               "**Looks fair to them** is the value they get for the value they give up. Over 100% "
               "means they get more. **For them** is what it would really do for their team. Most "
               "of what you gain, they lose.")
    st.caption("Values are out of 100, the most valuable player in your league. 0 is no better than "
               "a free agent. Each backup offer is fairer to the other team and "
               "does at least as much for them. "
               "Don't go past the last one.")
    st.caption("Values use season averages, because that's what most people go by. Your gain uses "
               "the trade formula, which looks deeper. In tests on past seasons, trades picked "
               "this way really gained about as much as promised on average, but only about 2 in 3 "
               "helped. No single trade is a sure thing. Players who've been hurt nearly all "
               "season are marked down from last season's average.")


def render(nba: NbaData, logs: pd.DataFrame, last_season: dict, league: League | None,
           team_id: int | None, version: tuple) -> None:
    today = dt.datetime.now(EASTERN).date()
    games = games_left(nba, league)
    if games.empty:
        st.warning("There are no games left this season.")
        return
    _, tracker = tracker_now(nba, logs, last_season, version)
    names = dict(zip(nba.players["id"], nba.players["name"]))
    typical = typical_games(nba, tracker)
    mine = league.teams.get(team_id) if league else None
    last = games["date"].max()

    if not mine:
        st.info("Comparing any players. Connect your league and pick your team to get trade ideas "
                "and see what a trade does to both lineups.")
        left, right = st.columns(2)
        gives = pick(left, GIVE, list(names), "give_any", names, typical)
        gets = pick(right, GET, list(names), "get_any", names, typical)
        if ready(gives, gets):
            ahead, _ = trade_guesses(nba, tracker)
            planner = Planner(outlook(nba, ahead, {*gives, *gets}, games, today), fits(nba), {})
            show_comparison(nba, tracker, typical, planner, {}, gives, gets, last)
        return
    others = [t for t in league.teams if t != team_id]
    if not others:
        st.info("There's no other team in this league to trade with.")
        return

    now = rest_of_season(nba, league, tracker, today, version)
    planner, values, rosters, free, key = now.planner, now.values, now.rosters, now.free, now.key

    st.subheader("What would help your team", anchor=False)
    can_drop = [x.id for x in mine.spots
                if x.droppable and x.id in names and x.id not in held()]
    show_checkup(remember("checkup", (key, team_id),
                          lambda: checkup(planner, team_id, rosters, typical)),
                 planner, rosters[team_id], free, can_drop, values, names)
    st.subheader("Trades to offer", anchor=False)
    show_ideas(nba, league, team_id, planner, rosters, free, values, names, typical, key)

    st.subheader("Check any trade", anchor=False)
    left, right = st.columns(2)
    left.selectbox("Your team", [mine.name], disabled=True)
    other_id = right.selectbox("Trade with", others, key="trade_with",
                               format_func=lambda t: league.teams[t].name)
    theirs = league.teams[other_id]
    gives = pick(left, GIVE, list(rosters[team_id]), f"give_{team_id}", names, typical)
    gets = pick(right, GET, list(rosters[other_id]), f"get_{other_id}", names, typical)
    if not ready(gives, gets):
        return
    notes = []
    for team, tid, out, into in ((mine, team_id, gives, gets), (theirs, other_id, gets, gives)):
        side = Side(planner, rosters[tid], free)
        out, into = frozenset(out), frozenset(into)
        _, added, dropped = side.after(out, into)
        st.markdown(verdict("You" if team is mine else team.name, side.change(out, into)))
        who = "you" if team is mine else team.name
        if added:
            notes.append(f"{who} would pick up {', '.join(names[p] for p in added)}")
        if dropped:
            notes.append(f"{who} would drop {', '.join(names[p] for p in dropped)}")
    paid, got = (sum(values.get(p, 0) for p in ids) for ids in (gives, gets))
    st.markdown(f"**Trade value:** you give {paid:.0f} and get {got:.0f}.")
    if notes:
        st.caption(f"To keep rosters the same size, this assumes {'; '.join(notes)}. A trade isn't "
                   "given credit for a pickup you could make anyway.")
    show_comparison(nba, tracker, typical, planner, values, gives, gets, last)


GIVE, GET = "You give (pick one or more)", "You get (pick one or more)"


def pick(column, label: str, ids: list[int], key: str, names: dict[int, str],
         typical: dict[int, float]) -> list[int]:
    return column.multiselect(label, sorted(ids, key=typical.get, reverse=True), key=key,
                              format_func=names.get, placeholder="Add players")


def ready(gives: list[int], gets: list[int]) -> bool:
    if not gives or not gets:
        st.write("Pick at least one player on each side. You can add as many as you like.")
    elif set(gives) & set(gets):
        st.warning("The same player is on both sides.")
    else:
        return True
    return False


def trade_guesses(nba: NbaData, tracker: Tracker) -> tuple[dict[int, float], dict[int, float]]:
    """What each player should really give you per team game, and what it looks like they will."""
    hurt = been_hurt(nba, tracker)
    return ({p: tracker.trade_points(p, h) for p, h in hurt.items()},
            {p: tracker.looks_like(p, h) for p, h in hurt.items()})


def season(nba: NbaData, ahead: dict[int, float], looks: dict[int, float], everyone: frozenset,
           free: list[int], games: pd.DataFrame, today: dt.date, league: League,
           ) -> tuple[Planner, dict[int, float]]:
    """The rest of the season as the trade formula sees it, and values as other teams see them."""
    ids = set(everyone) | set(free)
    planner, theirs = (Planner(outlook(nba, points, ids, games, today), fits(nba),
                               league.starters) for points in (ahead, looks))
    return planner, trade_values(theirs, everyone, free, looks)


@dataclass(frozen=True)
class RestOfSeason:
    planner: Planner
    values: dict[int, float]       # trade value, out of 100
    ahead: dict[int, float]        # the trade formula's points per team game
    rosters: dict[int, set[int]]
    free: list[int]                # the best free agents
    key: tuple                     # changes whenever any of this would


def games_left(nba: NbaData, league: League | None) -> pd.DataFrame:
    games = nba.schedule[nba.schedule["start"] > time.time()]
    if league and league.last_period:
        games = games[games["period"] <= league.last_period]
    return games


def rest_of_season(nba: NbaData, league: League, tracker: Tracker, today: dt.date,
                   version: tuple) -> RestOfSeason | None:
    """Shared by My team and Trades, so a player's value is the same on both."""
    games = games_left(nba, league)
    if games.empty:
        return None
    typical = typical_games(nba, tracker)
    ahead, looks = trade_guesses(nba, tracker)
    rosters = {t: {x.id for x in team.spots if x.id in typical}
               for t, team in league.teams.items()}
    free = sorted((p for p in league.status if p in typical), key=typical.get,
                  reverse=True)[:FREE_AGENTS]
    everyone = frozenset().union(*rosters.values())
    key = (*version, today, len(games), everyone, tuple(free),
           tuple((t, frozenset(r)) for t, r in rosters.items()))
    planner, values = remember("season_planner", key, lambda: season(
        nba, ahead, looks, everyone, free, games, today, league))
    return RestOfSeason(planner, values, ahead, rosters, free, key)


def show_comparison(nba: NbaData, tracker: Tracker, typical: dict[int, float], planner: Planner,
                    values: dict[int, float], gives: list[int], gets: list[int],
                    last: dt.date) -> None:
    number = st.column_config.NumberColumn(format="%.1f")
    whole = st.column_config.NumberColumn(format="%.0f")
    st.dataframe(comparison(nba, tracker, typical, planner, values, gives, gets), hide_index=True,
                 width="stretch", column_config={"Per game": number, "Season avg": number,
                                                 "Rest of season": whole, "Trade value": whole})
    st.caption(f"Through {last:%B} {last.day}. Per game is a normal game when they play. Rest of "
               "season is lower than that times games left, because everyone misses some. Players "
               "who are out count from the day ESPN expects them back.")
