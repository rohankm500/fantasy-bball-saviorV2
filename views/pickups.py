"""Pickups: free agents ranked by projected fantasy points, for one day or the matchup."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, PICKUP_LIMIT, POSITIONS, TEAMS, League, NbaData
from fantasy.projection import (MIN_GAMES, OUT, TRIM, LastSeason, Settings, matchup, project,
                                track)

from .league import remember

MAX_MATCHUP_DAYS = 21
DAY, MATCHUP = "This day", "Rest of matchup"
TAGS = {"Hot": "🔥 Hot", "Cold": "❄️ Cold", "Steady": "Steady"}


def change(x: float) -> str:
    """+4%, -3% or 0%, never -0%."""
    n = round((x - 1) * 100)
    return f"{n:+d}%" if n else "0%"


def reason(p: dict, absent: list, names: dict[int, str]) -> str:
    """The biggest things moving this projection, in a few words."""
    parts = []
    if abs(p["whos_out"] - 1) >= 0.02:
        out = [a for a in absent if a.id != p["id"]]
        if p["whos_out"] > 1 and out:
            top = max(out, key=lambda a: a.share)
            more = f" and {len(out) - 1} more" if len(out) > 1 else ""
            parts.append((p["whos_out"], f"{names[top.id]}{more} out"))
        else:
            parts.append((p["whos_out"], "team healthier than usual" if p["whos_out"] < 1
                          else "more teammates out than usual"))
    if abs(p["defense"] - 1) >= 0.02:
        parts.append((p["defense"], f"{'soft' if p['defense'] > 1 else 'tough'} matchup for "
                                    f"{POSITIONS[p['pos']]}s"))
    parts.sort(key=lambda x: -abs(x[0] - 1))
    text = ", ".join(f"{words} ({change(x)})" for x, words in parts)
    return text[0].upper() + text[1:] if text else "Close to their usual output"


def render(nba: NbaData, logs: pd.DataFrame, last: LastSeason, league: League | None,
           version: tuple, settings: Settings) -> None:
    if league is None:
        st.info(f"**Demo:** showing players rostered in under {PICKUP_LIMIT}% of ESPN "
                "leagues, with standard scoring. Connect your league in the sidebar to see "
                "your real free agents.")
    now = dt.datetime.now(EASTERN)
    today = now.date()
    dates = nba.schedule.loc[nba.schedule["date"] >= today, "date"]
    if dates.empty:
        st.warning("There are no games left on this season's schedule.")
        return
    a, b, c, d = st.columns([1, 1, 1.3, 1.7])
    day = a.date_input("Date", today, min_value=today, max_value=dates.max())
    sunday = day + dt.timedelta(days=6 - day.weekday())
    latest = min(dates.max(), day + dt.timedelta(days=MAX_MATCHUP_DAYS))
    end = b.date_input("Matchup ends", min(sunday, latest), min_value=day,
                       max_value=latest, key=f"end_{day}",
                       help="Usually Sunday. Change it for longer matchups, like All-Star week "
                            "or the playoffs.")
    rank = c.segmented_control("Rank by", [DAY, MATCHUP], default=DAY, required=True)
    wanted = d.pills("Position", list(POSITIONS.values()), selection_mode="multi")

    games = nba.schedule[nba.schedule["date"].between(day, end)]
    tips = {(t, g.date): g.start for g in games.itertuples() for t in (g.home, g.away)}
    if rank == DAY and not (games["date"] == day).any():
        later = dates[dates > day]
        st.warning(f"No NBA games on {day:%A, %B} {day.day}."
                   + (f" The next ones are on {later.min():%A, %B} {later.min().day}."
                      if len(later) else ""))
        return
    if games.empty:
        st.warning("No NBA games are left in this matchup.")
        return
    if day > today:
        st.caption("This uses today's injury list, so check again on game day.")

    first = int(games["period"].min())
    tracker = remember("tracker", (*version, first), lambda: track(logs, first, last))
    rows = remember("matchup", (*version, day, end),
                    lambda: matchup(tracker, nba.players, games))
    if not rows.empty:
        rows = rows[rows["gp"] >= MIN_GAMES]
    if rows.empty:
        st.warning("Not enough games have been played yet to project anyone.")
        return
    f = project(rows, settings)
    if league is None:
        f = f[f["rostered"] < PICKUP_LIMIT]
    else:
        f = f[f["id"].isin(league.status)]
    if wanted:
        f = f[[bool(set(e) & set(wanted)) for e in f["eligible"]]]

    # A game that already started can't add to the matchup, but stays visible for the day.
    f = f.assign(start=[tips[t, x] for t, x in zip(f["team"], f["date"])])
    left = f[f["start"] > now.timestamp()].sort_values("start")
    f = f[f["date"] == day] if rank == DAY else left.drop_duplicates("id")
    if f.empty:
        st.warning("No free agents match. Try another position or date.")
        return
    by_player = left.groupby("id")
    f = f.assign(games_left=f["id"].map(by_player.size()).fillna(0).astype(int),
                 total=f["id"].map(by_player["projection"].sum()).fillna(0.0))
    f = (f.sort_values("projection" if rank == DAY else "total", ascending=False)
         .head(50).reset_index(drop=True))

    names = dict(zip(nba.players["id"], nba.players["name"]))
    records = f.to_dict("records")
    absent = remember("absent", (*version, day, end), lambda: out_by_team(tracker, nba.players))

    def opponent(p: dict) -> str:
        return ("vs " if p["at_home"] else "@ ") + TEAMS[p["opp"]]

    schedule = {pid: ", ".join(f"{g['date']:%a} {opponent(g)}" for g in mine.to_dict("records"))
                for pid, mine in left[left["id"].isin(f["id"])].groupby("id")}

    def note(p: dict) -> str:
        notes = ["Day-to-day"] if p["injury"] == "DAY_TO_DAY" else []
        if league and league.status[p["id"]] == "WAIVERS":
            notes.append("On waivers")
        if p["start"] <= now.timestamp():
            notes.append("Game started")
        return "⚠️ " + ", ".join(notes) if notes else ""

    table = pd.DataFrame({
        "Player": f["name"],
        "Projected": f["projection"],
        "Games left": f["games_left"],
        "Matchup total": f["total"],
        "Form": f["tag"].map(TAGS),
        "Why": [reason(p, absent.get(p["team"], []), names) for p in records],
        "Heads up": [note(p) for p in records],
        "Team": f["team"].map(TEAMS),
        "Opponent": [opponent(p) if rank == DAY else schedule[p["id"]] for p in records],
        "Pos": f["eligible"].map("/".join),
        "Season avg": f["season"],
    })
    number = st.column_config.NumberColumn(format="%.1f")
    when = f"{day:%A, %B} {day.day}" if rank == DAY else "each player's next game"
    st.caption(f"Projected is fantasy points for {when}. Matchup total adds up every game "
               f"from {day:%b} {day.day} to {end:%b} {end.day} that hasn't started, and assumes "
               "today's injuries last. Select a row to see the math.")
    picked = st.dataframe(
        table, hide_index=True, width="stretch", height=430, on_select="rerun",
        selection_mode="single-row", key=f"table_{day}_{end}_{rank}_{'-'.join(wanted or [])}",
        column_config={"Projected": number, "Matchup total": number, "Season avg": number,
                       "Why": st.column_config.TextColumn(width="large"),
                       "Heads up": st.column_config.TextColumn(width="medium")}).selection.rows
    p = records[picked[0] if picked and picked[0] < len(records) else 0]
    math(p, absent.get(p["team"], []), names, tracker, settings)


def out_by_team(tracker, players: pd.DataFrame) -> dict[int, list]:
    """Rotation players on the injury list as out."""
    out_ids = set(players.loc[players["injury"].isin(OUT), "id"])
    rosters = tracker.rosters(dict(zip(players["id"], players["team"])))
    return {team: [a for a in rotation if a.id in out_ids] for team, rotation in rosters.items()}


def math(p: dict, absent: list, names: dict, tracker, settings: Settings) -> None:
    st.subheader(f"{p['name']}: {p['projection']:.1f} projected on {p['date']:%a, %b} "
                 f"{p['date'].day}", anchor=False)
    before = (f"{p['last_rate']:.2f} last season" if p["has_last"] else
              f"{p['last_rate']:.2f} for a typical pickup, since they didn't play enough "
              "last season")
    st.table(pd.DataFrame([
        ("Recent minutes x points per minute", f"{p['baseline']:.1f}",
         f"{p['minutes']:.1f} minutes x {p['rate']:.2f} per minute x {TRIM} "
         f"({p['sum_fp'] / p['sum_min']:.2f} this season, mixed with {before})"),
        ("Who's out", f"{p['with_out']:.1f}",
         f"{change(p['whos_out'])}: stars {change(p['star_change'])}, "
         f"rest of the team {change(p['team_change'])}"),
        ("Defense", f"{p['projection']:.1f}",
         f"{change(p['defense'])}: vs {POSITIONS[p['pos']]}s {change(p['position_def'])}, "
         f"overall {change(p['rating_def'])}"),
    ], columns=["Step", "Points so far", "How"]).set_index("Step"))
    out = [f"{names[a.id]}{' (star)' if a.star else ''}" for a in absent if a.id != p["id"]]
    st.markdown(
        f"**Out for {TEAMS[p['team']]}:** {', '.join(out) or 'nobody in the rotation'}  \n"
        f"**{TEAMS[p['opp']]} defense:** {p['def_rating']:.1f} points allowed per 100 "
        f"possessions (league average {p['league_rating']:.1f})  \n"
        f"**Last 7 games:** "
        + ", ".join(f"{g['fp']:.0f}" for g in tracker.games[p["id"]][-7:])
        + f" ({change(1 + p['trend'])} vs season average)")
    if out:
        st.caption("Only a change in who's out moves the projection. If someone has been out for "
                   "weeks, recent games already show it.")
