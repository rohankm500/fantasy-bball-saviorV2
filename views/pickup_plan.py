"""Plan your pickups: a day-by-day guide to using the adds left in a matchup."""
from __future__ import annotations

import datetime as dt
import time
from collections.abc import Iterable

import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, League, NbaData
from fantasy.pickup_plan import Choice, Plan, Scheduler, open_spots
from fantasy.projection import Settings, upcoming
from fantasy.team import Planner

from .cards import player_table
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
    if most:
        what_if(plans[-1], schedule, f, names, league, most, today, end,
                [x.id for x in team.active if x.droppable and x.id in names], (team_id, key))


def bench_warning(schedule: Scheduler, plan: Plan, names: dict[int, str], today: dt.date,
                  suggested: Plan | None = None) -> None:
    """Names everyone who has a game but no spot. With a suggested plan to compare with, says who
    only sits because of your picks."""
    before = schedule.benched(suggested) if suggested is not None else None
    lines = []
    for date, sitting in schedule.benched(plan).items():
        points = schedule.planner.days[date]
        who = [f"{names[p]} ({points[p]:.0f} points"
               + (", because of your picks)" if before is not None and p not in before.get(date, [])
                  else ")") for p in sitting]
        lines.append(f"- **{'Today' if date == today else label(date)}:** {', '.join(who)}")
    if lines:
        st.warning("**No lineup spot.** These players have a game but would sit on your bench, "
                   "because every spot they fit is taken:\n" + "\n".join(lines))


def show(plans: list[tuple[float, Plan]], schedule: Scheduler, f: pd.DataFrame,
         names: dict[int, str], league: League, most: int, today: dt.date, end: dt.date) -> None:
    (before, _), (after, plan) = plans[0], plans[-1]
    if not plan:
        st.write("You have no adds left, so set your lineup and ride it out." if not most else
                 "No pickup would add points to your lineup. Save your adds.")
        bench_warning(schedule, plan, names, today)
        return
    a, b = st.columns(2)
    a.metric("Your lineup without any adds", f"{before:.0f}",
             help="Projected points for games that haven't started, with your best lineup each "
                  "day.")
    b.metric(f"With this plan ({len(plan)} add{'s' if len(plan) != 1 else ''})", f"{after:.0f}",
             f"{after - before:+.0f}")

    moves_table(plan, schedule, f, names, league, today, end, "pickup_plan")
    bench_warning(schedule, plan, names, today)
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


def moves_table(plan: Plan, schedule: Scheduler, f: pd.DataFrame, names: dict[int, str],
                league: League, today: dt.date, end: dt.date, key: str,
                yours: Iterable[int] = ()) -> None:
    games = {(g["id"], g["date"]): opponent(g) for g in f.to_dict("records")}
    leaves = {s.drop: s.date for s in plan}
    rosters, rows = schedule.rosters(plan), []
    for step, gain in zip(plan, schedule.gains(plan)):
        used = [d for d in schedule.days
                if step.add in rosters[d] and step.add in schedule.planner.lineup(d, rosters[d])]
        rows.append({
            "When": "Today" if step.date == today else label(step.date),
            "Add": [step.add, *([" (your pick)"] if step.add in yours else [])],
            "Drop": [step.drop] if step.drop > 0 else "Nobody (open spot)",
            "Points gained": gain,
            "Games you get": ", ".join(f"{d:%a} {games[step.add, d]}" for d in used),
            "Keep until": (f"{leaves[step.add]:%A}" if step.add in leaves
                           else f"{end:%A} (the end)"),
            "Heads up": "⚠️ On waivers" if league.status[step.add] == "WAIVERS" else ""})
    player_table(pd.DataFrame(rows), names, key, {
        "Points gained": st.column_config.NumberColumn(format="%+.1f"),
        "Games you get": st.column_config.TextColumn(width="medium")})


BEST_DROP = "Best choice"


def what_if(suggested: tuple[float, Plan], schedule: Scheduler, f: pd.DataFrame,
            names: dict[int, str], league: League, most: int, today: dt.date, end: dt.date,
            can_drop: list[int], key: tuple) -> None:
    """Swap in your own picks for a day, and see what they cost and how the rest changes."""
    st.subheader("Try your own picks", anchor=False)
    st.caption("Change who you'd add on one day. The rest of the matchup is planned again around "
               "your picks. If you've already made the move on ESPN, press **Refresh data** in the "
               "sidebar and the plan above will start from your new team.")
    state, (best, plan) = st.session_state, suggested
    left, right = st.columns([1, 3])
    date = left.selectbox("Day to change", schedule.move_days, key="what_if_day",
                          format_func=lambda d: "Today" if d == today else label(d))
    points = schedule.planner.days[date]
    ahead = f[(f["date"] >= date) & f["id"].isin(schedule.free) & (f["expected"] > 0)]
    options = list(ahead.groupby("id")["expected"].sum().sort_values(ascending=False).index)
    if date == today:       # nobody clears waivers in time
        options = [p for p in options if league.status[p] != "WAIVERS"]

    # Starts from the suggested picks, and starts over if those change.
    usual = [s.add for s in plan if s.date == date]
    base = "_".join(map(str, ["what_if", key[0], date, *usual]))
    state[base] = [p for p in state.get(base, usual) if p in options][:most]
    adds = right.multiselect(
        "Players to add that day", options, key=base, max_selections=most,
        format_func=lambda p: f"{names[p]} ({points[p]:.0f} that day)" if points.get(p, 0) > 0
        else f"{names[p]} (no game that day)",
        placeholder="Nobody: skip this day",
        help="Every free agent with a game left, best first. Take everyone out to see what "
             "skipping the day does.")
    spots = [BEST_DROP, *can_drop, *sorted((d for d in schedule.drops if d <= 0), reverse=True)]
    picks = []
    if adds:
        for n, (add, column) in enumerate(zip(adds, st.columns(max(len(adds), 3)))):
            drop_key = f"{base}_drop_{add}"
            if state.get(drop_key) not in spots:
                state[drop_key] = BEST_DROP
            drop = column.selectbox(
                f"Drop for {names[add]}", spots, key=drop_key,
                format_func=lambda d: d if d == BEST_DROP else names[d] if d > 0
                else "Nobody (open spot)",
                help="Best choice never drops anyone on your never drop list." if not n else None)
            picks.append((add, None if drop == BEST_DROP else drop))
    chosen = [d for _, d in picks if d is not None]
    if len(set(chosen)) < len(chosen):
        st.error("You're using the same roster spot for two pickups. Pick a different drop for one.")
        return
    yours = Choice(date, tuple(picks))
    with st.spinner("Planning around your picks…"):
        found = remember("what_if", (*key, yours), lambda: schedule.what_if(yours, most, plan))
    if found is None:
        st.error("There aren't enough players to drop for that many pickups. Choose the drops "
                 "yourself, or take someone off the never drop list.")
        return

    total, new = found
    that_day = [schedule.planner.on(date, schedule.rosters(p)[date]) for p in (plan, new)]
    a, b, c = st.columns(3)
    a.metric("Suggested plan", f"{best:.0f}")
    b.metric("With your picks", f"{total:.0f}", f"{total - best:+.1f}",
             help="Projected points through the end of the matchup, compared with the suggested "
                  "plan.")
    c.metric("Today" if date == today else label(date), f"{that_day[1]:.0f}",
             f"{that_day[1] - that_day[0]:+.1f}",
             help="Projected points for that day alone, compared with the suggested plan.")
    bench_warning(schedule, new, names, today, plan)
    if new:
        moves_table(new, schedule, f, names, league, today, end, "what_if_plan", yours.adds)
    else:
        st.write("No moves: nothing else would add points either.")
