"""Rest of matchup: free agents ranked by projected points over every game left in the week."""
from __future__ import annotations

import datetime as dt
import time

import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, POSITIONS, TEAMS, League, NbaData
from fantasy.projection import Settings, track, upcoming

from .league import remember
from .pickups import TAGS, change, demo_note, free_agents, warnings

LONGEST_MATCHUP = 21   # days


def day(date: dt.date, end: dt.date, today: dt.date) -> str:
    """Wed, or Wed 12/30 when the matchup is longer than a week."""
    return f"{date:%a}" + (f" {date.month}/{date.day}" if (end - today).days >= 7 else "")


def opponent(g: dict) -> str:
    return ("vs " if g["home"] else "@ ") + TEAMS[g["opp"]]


def render(nba: NbaData, logs: pd.DataFrame, last_season: dict, league: League | None,
           version: tuple, settings: Settings) -> None:
    demo_note(league)
    today = dt.datetime.now(EASTERN).date()
    sunday = today + dt.timedelta(days=6 - today.weekday())
    left, right = st.columns([1, 3])
    end = left.date_input("Matchup ends", sunday, min_value=today, key=f"matchup_end_{today}",
                          max_value=today + dt.timedelta(days=LONGEST_MATCHUP),
                          help="Most matchups end on Sunday. Change this if yours is longer, "
                               "like the one around the All-Star break.")
    wanted = right.pills("Position", list(POSITIONS.values()), selection_mode="multi",
                         key="matchup_position")

    s = nba.schedule
    games = s[(s["date"] >= today) & (s["date"] <= end) & (s["start"] > time.time())]
    if games.empty:
        st.warning(f"No NBA games are left through {end:%A, %B} {end.day}. "
                   "Pick a later date to look at your next matchup.")
        return
    period = int(games["period"].min())
    tracker = remember("matchup_tracker", (*version, period),
                       lambda: track(logs, period, last_season))
    f = upcoming(tracker, nba.players, games, settings)
    if f.empty:
        st.warning("Not enough games have been played yet to project anyone.")
        return
    f = free_agents(f, league, wanted)
    if f.empty:
        st.warning("No free agents match. Try another position or date.")
        return

    totals = f.groupby("id")["projection"].agg(["sum", "size"])
    best = totals.sort_values("sum", ascending=False).head(50)
    schedule = {pid: g.to_dict("records") for pid, g in f[f["id"].isin(best.index)].groupby("id")}
    players = [schedule[pid] for pid in best.index]
    firsts = [g[0] for g in players]
    table = pd.DataFrame({
        "Player": [p["name"] for p in firsts],
        "Matchup total": best["sum"].to_numpy(),
        "Games left": best["size"].to_numpy(),
        "Per game": (best["sum"] / best["size"]).to_numpy(),
        "Schedule": [", ".join(f"{day(g['date'], end, today)} {opponent(g)}" for g in gs)
                     for gs in players],
        "Form": [TAGS[p["tag"]] for p in firsts],
        "Heads up": ["⚠️ " + ", ".join(n) if (n := warnings(p, league)) else "" for p in firsts],
        "Team": [TEAMS[p["team"]] for p in firsts],
        "Pos": ["/".join(p["eligible"]) for p in firsts],
        "Season avg": [p["season"] for p in firsts],
    })
    number = st.column_config.NumberColumn(format="%.1f")
    st.caption(f"Projected fantasy points from now through {end:%A, %B} {end.day}, not counting "
               "games that have already started. Select a row to see each game.")
    picked = st.dataframe(
        table, hide_index=True, width="stretch", height=430, on_select="rerun",
        selection_mode="single-row", key=f"matchup_{end}_{'-'.join(wanted or [])}",
        column_config={"Matchup total": number, "Per game": number, "Season avg": number,
                       "Schedule": st.column_config.TextColumn(width="large")}).selection.rows
    row = picked[0] if picked and picked[0] < len(players) else 0
    total = best["sum"].iloc[row]
    st.subheader(f"{firsts[row]['name']}: {total:.1f} over {len(players[row])} "
                 f"game{'s' if len(players[row]) != 1 else ''}", anchor=False)
    st.table(pd.DataFrame([
        {"Game": f"{g['date']:%A} {g['date'].month}/{g['date'].day} {opponent(g)}", "Projected": f"{g['projection']:.1f}",
         "Matchup": change(g["defense"]), "Who's out": change(g["whos_out"])}
        for g in players[row]]).set_index("Game"))
    st.caption("This assumes injuries stay as they are today and that you can start the player in "
               "every game. If your lineup is already full on a day, that game won't help you. "
               "Players listed as out aren't shown, even if they could be back this week.")
