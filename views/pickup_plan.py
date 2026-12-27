"""Plan your pickups: a day-by-day guide to using the adds left in a matchup."""
from __future__ import annotations

import datetime as dt
import time

import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, League, NbaData
from fantasy.pickup_plan import Plan, Scheduler, open_spots
from fantasy.projection import Settings, upcoming
from fantasy.team import Planner

from .league import fits, held, remember, slots_left, tracker_now, typical_games
from .matchup import opponent
from .my_team import best_to_keep

THIS, NEXT = "This matchup", "Next matchup"
MOST_ADDS = 20
NO_LIMIT_START = 7      # what to fill in for a league without a limit


def adds_left(league: League, team_id: int, start: dt.date, end: dt.date, which: str) -> int:
    """What ESPN's limit and count say, as a starting point."""
    first = start if which == NEXT else start - dt.timedelta(start.weekday())
    allowed = league.adds_allowed((end - first).days + 1)
    if allowed is None:
        return NO_LIMIT_START
    used = league.adds_used.get(team_id, 0) if which == THIS else 0
    return min(max(allowed - used, 0), MOST_ADDS)


def label(date: dt.date) -> str:
    return f"{date:%A} {date.month}/{date.day}"


def render(nba: NbaData, logs: pd.DataFrame, last_season: dict, league: League | None,
           team_id: int | None, version: tuple, settings: Settings) -> None:
    st.divider()
    st.subheader("Plan your pickups", anchor=False)
    team = league.teams.get(team_id) if league else None
    if team is None:
        st.info("Connect your league and pick your team in the sidebar to get a day-by-day plan "
                "for your adds.")
        return
    today = dt.datetime.now(EASTERN).date()
    sunday = today + dt.timedelta(6 - today.weekday())
    end = st.session_state.get(f"matchup_end_{today}", sunday)
    a, b, c = st.columns([1, 1, 2])
    which = a.selectbox("Plan for", [THIS, NEXT], key="plan_for",
                        help="This matchup ends on the date at the top of the page. The next one "
                             "is the seven days after it.")
    start = today
    if which == NEXT:
        start, end = end + dt.timedelta(1), end + dt.timedelta(7)
    most = b.number_input(
        "Adds you have left", 0, MOST_ADDS, adds_left(league, team_id, start, end, which),
        key=f"adds_left_{team_id}_{start}_{end}",
        help="Starts with your league's limit minus the adds ESPN has counted. Change it if it's "
             "off.")

    s = nba.schedule
    todays = s[s["date"] == today]
    games = s[(s["date"] >= start) & (s["date"] <= end) & (s["start"] > time.time())]
    if games.empty:
        st.write("No games are left in this matchup. Switch to the next one to plan ahead.")
        return
    period, tracker = tracker_now(nba, logs, last_season, version)
    f = remember("plan_projection", (*version, period, start, end, today, len(games), settings),
                 lambda: upcoming(tracker, nba.players, games, settings, today))
    if f.empty:
        st.write("Not enough games have been played yet to project anyone.")
        return
    names = dict(zip(nba.players["id"], nba.players["name"]))
    holding = held()
    can_drop = [x.id for x in team.active
                if x.droppable and x.id in names and x.id not in holding]
    keep = c.multiselect(
        "Never drop", can_drop, format_func=names.get,
        key="_".join(map(str, ["plan_keep", team_id, *sorted(holding)])),
        default=[p for p in best_to_keep(typical_games(nba, tracker), tracker, nba, league, team)
                 if p in can_drop],
        help="Starts with everyone who's better than any free agent. Players you're holding on "
             "the My team tab are left out already.")
    tonight = True
    if start == today and today in set(games["date"]):
        tonight = st.checkbox(
            "A pickup I make now can still play today",
            bool(todays["start"].min() > time.time()), key=f"plan_today_{today}",
            help="Turn this off if your league makes new players wait until tomorrow once the "
                 "day's first game starts.")

    # Someone on waivers can't be added in time for today's games.
    f = f[~((f["date"] == today) & f["id"].map(league.status).eq("WAIVERS"))]
    days = {d: dict(zip(g["id"], g["expected"])) for d, g in f.groupby("date")}
    planner = Planner(days, fits(nba), league.starters,
                      {today: slots_left(nba, league, team, today)})
    drops = [p for p in can_drop if p not in keep]
    drops += open_spots(league.roster_size - len(team.active))
    if not drops:
        st.write("Everyone on your team is on the never drop list, so there's no spot to use. "
                 "Take at least one player off it.")
        return
    move_days = [d for d in days if d != today or tonight]
    if not move_days:
        st.write("Only today's games are left, and a pickup made now wouldn't play in them. If it "
                 "can in your league, tick the box above. Otherwise, switch to the next matchup.")
        return
    schedule = Scheduler(planner, {x.id for x in team.active}, drops, league.status, move_days)
    key = (*version, period, start, end, today, len(games), settings, team, tuple(drops), most,
           tonight, tuple(sorted(league.status.items())))
    with st.spinner("Planning your week…"):
        plans = remember("pickup_plans", key, lambda: schedule.plans(most))
    show(plans, schedule, f, names, league, most, today, end)


def show(plans: list[tuple[float, Plan]], schedule: Scheduler, f: pd.DataFrame,
         names: dict[int, str], league: League, most: int, today: dt.date, end: dt.date) -> None:
    (before, _), (after, plan) = plans[0], plans[-1]
    if not plan:
        st.write("You have no adds left, so set your lineup and ride it out." if not most else
                 "No pickup would add points to your lineup. Save your adds.")
        return
    a, b = st.columns(2)
    a.metric("Your lineup without any adds", f"{before:.0f}",
             help="Projected points for games that haven't started, with your best lineup each "
                  "day.")
    b.metric(f"With this plan ({len(plan)} add{'s' if len(plan) != 1 else ''})", f"{after:.0f}",
             f"{after - before:+.0f}")

    games = {(g["id"], g["date"]): opponent(g) for g in f.to_dict("records")}
    leaves = {s.drop: s.date for s in plan}
    rosters, rows = schedule.rosters(plan), []
    for step, gain in zip(plan, schedule.gains(plan)):
        used = [d for d in schedule.days
                if step.add in rosters[d] and step.add in schedule.planner.lineup(d, rosters[d])]
        rows.append({
            "When": "Today" if step.date == today else label(step.date),
            "Add": names[step.add],
            "Drop": names[step.drop] if step.drop > 0 else "Nobody (open spot)",
            "Points gained": gain,
            "Games you get": ", ".join(f"{d:%a} {games[step.add, d]}" for d in used),
            "Keep until": (f"{leaves[step.add]:%A}" if step.add in leaves
                           else f"{end:%A} (the end)"),
            "Heads up": "⚠️ On waivers" if league.status[step.add] == "WAIVERS" else ""})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
        "Points gained": st.column_config.NumberColumn(format="%+.1f"),
        "Games you get": st.column_config.TextColumn(width="medium")})
    if len(plan) < most:
        extra = most - len(plan)
        st.markdown(f"**Hold on to {extra} add{'s' if extra != 1 else ''}.** Using "
                    f"{'them' if extra != 1 else 'it'} now wouldn't gain anything, so save "
                    f"{'them' if extra != 1 else 'it'} for injuries.")
    st.caption("Make each move before that day's first game. Injuries change the plan, so check "
               "back each day and update your adds left.")
    if len(plans) > 2:
        with st.expander("What each extra add is worth"):
            st.dataframe(pd.DataFrame([
                {"Adds used": n, "Projected points": v,
                 "Gained by the last add": v - plans[n - 1][0]}
                for n, (v, _) in enumerate(plans) if n]), hide_index=True, width="stretch",
                column_config={
                    "Projected points": st.column_config.NumberColumn(format="%.0f"),
                    "Gained by the last add": st.column_config.NumberColumn(format="%+.1f")})
            st.caption("Each row is the best plan for that many adds. If the last few are small, "
                       "keep them in your pocket.")
