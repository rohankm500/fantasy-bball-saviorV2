"""Daily pickups: free agents ranked by projected fantasy points for one day."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, POSITIONS, TEAMS, League, NbaData
from fantasy.projection import MIN_GAMES, Settings, project, slate, track

from fantasy.team import Planner

from . import player
from .league import fits, remember, slots_left

DEMO_ROSTERED_LIMIT = 50


def change(x: float) -> str:
    """+4%, -3% or 0%, never -0%."""
    n = round((x - 1) * 100)
    return f"{n:+d}%" if n else "0%"


def reason(p: dict, absent: list, names: dict[int, str], learned: bool) -> str:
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
        parts.append((p["defense"], f"{'soft' if p['defense'] > 1 else 'tough'} matchup"
                                    + ("" if learned else f" for {POSITIONS[p['pos']]}s")))
    if learned and p["from_returning"]:
        parts.append((1 + p["from_returning"] / max(p["baseline"], 1e-9),
                      "first game back after time off"))
    parts.sort(key=lambda x: -abs(x[0] - 1))
    text = ", ".join(f"{words} ({change(x)})" for x, words in parts)
    return text[0].upper() + text[1:] if text else "Close to their usual output"


def demo_note(league: League | None) -> None:
    if league is None:
        st.info(f"**Demo:** showing players rostered in under {DEMO_ROSTERED_LIMIT}% of ESPN "
                "leagues, with standard scoring. Connect your league in the sidebar to see "
                "your real free agents.")


def free_agents(f: pd.DataFrame, league: League | None, wanted: list[str]) -> pd.DataFrame:
    """Only players who can be picked up, at the positions asked for."""
    f = f[f["rostered"] < DEMO_ROSTERED_LIMIT] if league is None else f[f["id"].isin(league.status)]
    return f[[bool(set(e) & set(wanted)) for e in f["eligible"]]] if wanted else f


def warnings(p: dict, league: League | None) -> list[str]:
    notes = [note[3:]] if (note := player.chance_note(p)) else []   # without the ⚠️
    if league and league.status[p["id"]] == "WAIVERS":
        notes.append("On waivers")
    return notes


def lineup_gain(nba: NbaData, league: League, team_id: int, f: pd.DataFrame, day: dt.date,
                ids: list[int]) -> list[float]:
    """Points each player would add to your best lineup that day, before dropping anyone."""
    team = league.teams[team_id]
    planner = Planner({day: dict(zip(f["id"], f["expected"]))}, fits(nba),
                      slots_left(nba, league, team, day))
    roster = {s.id for s in team.active}
    now = planner.on(day, roster)
    return [planner.on(day, roster | {pid}) - now for pid in ids]


def render(nba: NbaData, logs: pd.DataFrame, last_season: dict, league: League | None,
           team_id: int | None, version: tuple, settings: Settings) -> None:
    demo_note(league)
    today = dt.datetime.now(EASTERN).date()
    dates = nba.schedule.loc[nba.schedule["date"] >= today, "date"]
    if dates.empty:
        st.warning("There are no games left on this season's schedule.")
        return
    left, right = st.columns([1, 3])
    day = left.date_input("Date", today, min_value=today, max_value=dates.max())
    wanted = right.pills("Position", list(POSITIONS.values()), selection_mode="multi")

    games = nba.schedule[nba.schedule["date"] == day]
    if games.empty:
        later = dates[dates > day]
        st.warning(f"No NBA games on {day:%A, %B} {day.day}."
                   + (f" The next ones are on {later.min():%A, %B} {later.min().day}."
                      if len(later) else ""))
        return
    if day > today:
        st.caption("This uses today's injury news, so check again on game day.")

    period = int(games["period"].iloc[0])
    tracker = remember("tracker", (*version, period), lambda: track(logs, period, last_season))
    rows, absent = slate(tracker, nba.players, games, today)
    if not rows.empty:
        rows = rows[rows["gp"] >= MIN_GAMES]
    if rows.empty:
        st.warning("Not enough games have been played yet to project anyone.")
        return
    everyone = project(rows, settings)
    f = free_agents(everyone, league, wanted)
    if f.empty:
        st.warning("No free agents match. Try another position or date.")
        return
    f = f.sort_values("expected", ascending=False).head(50).reset_index(drop=True)

    names = dict(zip(nba.players["id"], nba.players["name"]))
    records = f.to_dict("records")
    tips = {t: g.start for g in games.itertuples() for t in (g.home, g.away)}

    def note(p: dict) -> str:
        notes = warnings(p, league)
        if tips[p["team"]] <= dt.datetime.now().timestamp():
            notes.append("Game started")
        return "⚠️ " + ", ".join(notes) if notes else ""

    table = pd.DataFrame({
        "Player": f["name"],
        "Projected": f["expected"],
        "Form": f["tag"].map(player.TAGS),
        "Why": [reason(p, absent[p["team"]], names, settings.learned)
                for p in records],
        "Heads up": [note(p) for p in records],
        "Team": f["team"].map(TEAMS),
        "Opponent": [("vs " if p["home"] else "@ ") + TEAMS[p["opp"]] for p in records],
        "Pos": f["eligible"].map("/".join),
        "Season avg": f["season"],
    })
    if league and team_id in league.teams:
        now = dt.datetime.now().timestamp()
        yours = everyone[everyone["team"].map(tips) > now]      # games still to come
        gains = lineup_gain(nba, league, team_id, yours, day, list(f["id"]))
        late = [tips[p["team"]] <= now or (day == today and league.status[p["id"]] == "WAIVERS")
                for p in records]
        table.insert(2, "Adds to your lineup", [None if x else g for x, g in zip(late, gains)])
        if f["id"].size and not any(g > 0 for g in gains):
            st.info("Your lineup is already better than any pickup for this day.")
    number = st.column_config.NumberColumn(format="%.1f")
    st.caption(f"Projected fantasy points for {day:%A, %B} {day.day} only. "
               "Click a player's name to see the math.")
    row = player.table(table, f"table_{day}_{'-'.join(wanted or [])}", {
        "Projected": number, "Season avg": number,
        "Adds to your lineup": st.column_config.NumberColumn(
            format="%+.1f", help="Extra points for your best lineup that day. 0 means they'd sit "
                                 "on your bench."),
        "Why": st.column_config.TextColumn(width="large"),
        "Heads up": st.column_config.TextColumn(width="medium")})
    if row is not None:
        p = records[row]
        player.popup(p, f"{p['expected']:.1f} projected",
                     lambda: math(p, absent[p["team"]], names, tracker, settings))


def slider_steps(p: dict, settings: Settings) -> list[tuple]:
    w = settings.weights
    return [
        ("Baseline", f"{p['baseline']:.1f}",
         f"{w['season']:.0%} of season ({p['season']:.1f}) + {w['l15']:.0%} of last 15 "
         f"({p['l15']:.1f}) + {w['l7']:.0%} of last 7 ({p['l7']:.1f})"),
        ("Who's out", f"{p['with_out']:.1f}",
         f"{change(p['whos_out'])}: stars {change(p['star_boost'])}, "
         f"rest of the team {change(p['team_factor'])}"),
        ("Defense", f"{p['projection']:.1f}",
         f"{change(p['defense'])}: {settings.position_share:.0%} vs {POSITIONS[p['pos']]}s "
         f"({change(p['position_def'])}) + {1 - settings.position_share:.0%} overall "
         f"({change(p['overall_def'])})"),
    ]


def learned_steps(p: dict) -> list[tuple]:
    steps = [
        ("Minutes and form", f"{p['baseline']:.1f}",
         f"{p['from_minutes']:.1f} from {p['rate']:.2f} points a minute and their minutes "
         f"({p['recent_min']:.0f} lately, {p['mpg']:.0f} this season), {p['from_form']:.1f} from "
         f"recent scoring"
         + (f", {p['from_starting']:+.1f} from a change in starting" if
            abs(p["from_starting"]) >= 0.05 else "")),
        ("Who's out", f"{p['with_out']:.1f}", change(p["whos_out"])),
        ("Opponent", f"{p['with_opponent']:.1f}",
         f"{change(p['defense'])}: they allow {change(p['opp_fpts'])} fantasy points "
         "compared with average")]
    total = p["with_opponent"]
    for key, name, how in (("from_home", "Home court", "Playing at home"),
                           ("from_returning", "Coming back", "First game after time off")):
        if p[key]:
            total += p[key]
            steps.append((name, f"{total:.1f}", f"{how} ({p[key]:+.1f} points)"))
    return steps


def math(p: dict, absent: list, names: dict, tracker, settings: Settings) -> None:
    steps = learned_steps(p) if settings.learned else slider_steps(p, settings)
    if p["chance"] < 1:
        steps.append(("Chance to play", f"{p['expected']:.1f}", f"{p['chance']:.0%} to play"))
    st.table(pd.DataFrame(steps, columns=["Step", "Points so far", "How"]).set_index("Step"))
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
