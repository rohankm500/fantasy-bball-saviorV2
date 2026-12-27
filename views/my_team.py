"""My team: the best moves for the rest of the matchup, and the best lineup each day."""
from __future__ import annotations

import datetime as dt
import time

import pandas as pd
import streamlit as st

from fantasy.espn import BENCH, EASTERN, INJURED, TEAMS, League, NbaData, Team
from fantasy.injuries import OUT
from fantasy.projection import Settings, Tracker, upcoming
from fantasy.team import OPEN_SPOT, Planner

from . import player, roster as players
from .league import fits, held, remember, slots_left, tracker_now, typical_games
from .matchup import day, matchup_end, opponent

SLOTS = {0: "PG", 1: "SG", 2: "SF", 3: "PF", 4: "C", 5: "G", 6: "F", 7: "SG/SF", 8: "G/F",
         9: "PF/C", 10: "F/C", 11: "UTIL"}
PICKUPS_TRIED = 40       # free agents, by total projection
MOST_MOVES = 5
WORTH_A_MOVE = 1.0       # lineup points


def best_to_keep(typical: dict[int, float], tracker: Tracker, nba: NbaData, league: League,
                 team: Team) -> list[int]:
    """Your players who are better than every healthy free agent, going by a typical game."""
    healthy = nba.players[nba.players["id"].isin(league.status) & ~nba.players["injury"].isin(OUT)]
    free = max((typical[p] for p in healthy["id"]
                if len(tracker.games.get(p, [])) >= 5), default=0.0)
    return [s.id for s in team.active if typical.get(s.id, 0) > free]


def tips(nba: NbaData, league: League, team: Team, names: dict[int, str]) -> list[str]:
    injury = dict(zip(nba.players["id"], nba.players["injury"]))
    room = league.slots.get(INJURED, 0) - (len(team.spots) - len(team.active))
    hurt = [names[s.id] for s in team.active if injury.get(s.id) in OUT and s.id in names]
    healthy = [names[s.id] for s in team.spots if s.slot == INJURED and s.id in names
               and injury.get(s.id) not in OUT]
    found = []
    if hurt and room > 0:
        found.append(f"You have an open IR spot. Moving {' or '.join(hurt)} there would free up a "
                     "roster spot.")
    if healthy:
        found.append(f"{' and '.join(healthy)} {'is' if len(healthy) == 1 else 'are'} on IR but "
                     "no longer listed as out.")
    return found


def render(nba: NbaData, logs: pd.DataFrame, last_season: dict, league: League | None,
           team_id: int | None, version: tuple, settings: Settings) -> None:
    team = league.teams.get(team_id) if league else None
    if team is None:
        st.info("Connect your league in the sidebar, then pick your team, to see who to add and "
                "who to drop.")
        return
    today = dt.datetime.now(EASTERN).date()
    if (nba.schedule["start"] > time.time()).any():
        _, tracker = tracker_now(nba, logs, last_season, version)
        players.render(nba, league, team_id, tracker, version)
        st.divider()
    st.subheader("Moves for this matchup", anchor=False)
    left, right = st.columns([1, 3])
    end = matchup_end(left, "team_end", today)
    s = nba.schedule
    games = s[(s["date"] >= today) & (s["date"] <= end) & (s["start"] > time.time())]
    if games.empty:
        st.warning(f"No NBA games are left through {end:%A, %B} {end.day}. "
                   "Pick a later date to look at your next matchup.")
        return
    period, tracker = tracker_now(nba, logs, last_season, version)
    f = remember("team_projection", (*version, period, end, today, len(games), settings),
                 lambda: upcoming(tracker, nba.players, games, settings, today))
    if f.empty:
        st.warning("Not enough games have been played yet to project anyone.")
        return

    names = dict(zip(nba.players["id"], nba.players["name"]))
    typical = typical_games(nba, tracker)
    # Someone on waivers can't be added in time for today's games.
    f = f[~((f["date"] == today) & f["id"].map(league.status).eq("WAIVERS"))]
    days = {d: dict(zip(g["id"], g["expected"])) for d, g in f.groupby("date")}
    planner = Planner(days, fits(nba), league.starters,
                      {today: slots_left(nba, league, team, today)})
    roster = {spot.id for spot in team.active}

    holding = held()
    can_drop = [spot.id for spot in team.active
                if spot.droppable and spot.id in names and spot.id not in holding]
    keep = right.multiselect(
        "Never drop", can_drop, format_func=names.get,
        key="_".join(map(str, ["keep", team_id, *sorted(holding)])),
        default=[p for p in best_to_keep(typical, tracker, nba, league, team) if p in can_drop],
        help="Starts with everyone who's better than any free agent. Players ESPN won't let you "
             "drop, and players you're holding, are left out already.")
    drops = [p for p in can_drop if p not in keep]
    if league.roster_size > len(roster):
        drops.append(OPEN_SPOT)

    free = f[f["id"].isin(league.status)].groupby("id")["expected"].sum()
    adds = list(free.sort_values(ascending=False).head(PICKUPS_TRIED).index)
    moves = remember("moves", (*version, period, end, today, len(games), settings, team,
                               tuple(drops), tuple(sorted(league.status.items()))),
                     lambda: (planner.plan(roster, adds, drops, MOST_MOVES, WORTH_A_MOVE),
                              planner.moves(roster, adds, drops)))
    plan, single = moves
    total = planner.total(roster)
    a, b = st.columns(2)
    a.metric("Your lineup from now on", f"{total:.0f}",
             help="Projected points for your best lineup each day, not counting games that have "
                  "already started.")
    b.metric("With the moves below", f"{total + sum(m.gain for m in plan):.0f}",
             f"{sum(m.gain for m in plan):+.0f}")
    for tip in tips(nba, league, team, names):
        st.info(tip)

    schedule = {pid: ", ".join(f"{day(g['date'], end, today)} {opponent(g)}"
                               for g in rows.to_dict("records")) for pid, rows in f.groupby("id")}

    def table(rows: list) -> pd.DataFrame:
        return pd.DataFrame({
            "Add": [names[m.add] for m in rows],
            "Drop": [names[m.drop] if m.drop else "Nobody (open spot)" for m in rows],
            "Points gained": [m.gain for m in rows],
            "Typical game": [f"{typical[m.add]:.0f} vs {typical[m.drop]:.0f}"
                             if m.drop else f"{typical[m.add]:.0f}" for m in rows],
            "Games for the player you add": [schedule[m.add] for m in rows],
            "Heads up": ["⚠️ On waivers" if league.status[m.add] == "WAIVERS" else ""
                         for m in rows]})

    columns = {"Points gained": st.column_config.NumberColumn(format="%+.1f"),
               "Typical game": st.column_config.TextColumn(
                   help="What the player you add and the player you drop usually score. If the "
                        "second number is higher, you'd be giving up value after this matchup."),
               "Games for the player you add": st.column_config.TextColumn(width="large")}
    st.subheader("Best moves", anchor=False)
    if plan:
        st.caption("Do them in this order. Each one counts the moves above it, and only counts "
                   "days the player would make your lineup. Check your league's limit on moves.")
        st.dataframe(table(plan), hide_index=True, width="stretch", column_config=columns)
    else:
        st.write("No free agent would add even a point to your lineup. Standing pat is best."
                 if drops else "Everyone on your team is on the never drop list.")
    others = [m for m in single if m.gain >= WORTH_A_MOVE][:20]
    if others:
        with st.expander("If you only make one move"):
            st.dataframe(table(others), hide_index=True, width="stretch", column_config=columns)

    st.subheader("Your best lineup", anchor=False)
    date = st.selectbox("Day", sorted(days), format_func=lambda d: f"{d:%A} {d.month}/{d.day}")
    lineup = planner.lineup(date, roster)
    mine = f[(f["date"] == date) & f["id"].isin(roster)].sort_values("expected", ascending=False)
    if mine.empty:
        st.write("Nobody on your team plays.")
        return
    st.dataframe(pd.DataFrame({
        "Slot": [SLOTS.get(lineup.get(p, BENCH), "Bench") for p in mine["id"]],
        "Player": mine["name"].to_list(), "Projected": mine["expected"].to_list(),
        "Game": [opponent(g) for g in mine.to_dict("records")],
        "Heads up": [player.chance_note(g) for g in mine.to_dict("records")],
        "Team": mine["team"].map(TEAMS).to_list()}), hide_index=True, width="stretch",
        column_config={"Projected": st.column_config.NumberColumn(format="%.1f")})
