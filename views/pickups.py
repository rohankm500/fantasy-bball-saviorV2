"""Daily pickups: free agents ranked by projected fantasy points for one day."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, POSITIONS, TEAMS, League, NbaData
from fantasy.projection import MIN_GAMES, Settings, project, slate, track

from .league import remember

DEMO_ROSTERED_LIMIT = 50
TAGS = {"Hot": "🔥 Hot", "Cold": "❄️ Cold", "Steady": "Steady"}


def change(x: float) -> str:
    """+4%, -3% or 0%, never -0%."""
    n = round((x - 1) * 100)
    return f"{n:+d}%" if n else "0%"


def interval(p: dict) -> str:
    return f"{round(p['low'])} to {round(p['high'])}"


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


def render(nba: NbaData, logs: pd.DataFrame, last_season: dict, league: League | None,
           version: tuple, settings: Settings) -> None:
    if league is None:
        st.info(f"**Demo:** showing players rostered in under {DEMO_ROSTERED_LIMIT}% of ESPN "
                "leagues, with standard scoring. Connect your league in the sidebar to see "
                "your real free agents.")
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
        st.caption("This uses today's injury list, so check again on game day.")

    period = int(games["period"].iloc[0])
    tracker = remember("tracker", (*version, period), lambda: track(logs, period, last_season))
    rows, absent = slate(tracker, nba.players, games)
    if not rows.empty:
        rows = rows[rows["gp"] >= MIN_GAMES]
    if rows.empty:
        st.warning("Not enough games have been played yet to project anyone.")
        return
    f = project(rows, settings)
    if league is None:
        f = f[f["rostered"] < DEMO_ROSTERED_LIMIT]
    else:
        f = f[f["id"].isin(league.status)]
    if wanted:
        f = f[[bool(set(e) & set(wanted)) for e in f["eligible"]]]
    if f.empty:
        st.warning("No free agents match. Try another position or date.")
        return
    f = f.sort_values("projection", ascending=False).head(50).reset_index(drop=True)

    names = dict(zip(nba.players["id"], nba.players["name"]))
    records = f.to_dict("records")
    tips = {t: g.start for g in games.itertuples() for t in (g.home, g.away)}

    def note(p: dict) -> str:
        notes = ["Day-to-day"] if p["injury"] == "DAY_TO_DAY" else []
        if league and league.status[p["id"]] == "WAIVERS":
            notes.append("On waivers")
        if tips[p["team"]] <= dt.datetime.now().timestamp():
            notes.append("Game started")
        return "⚠️ " + ", ".join(notes) if notes else ""

    table = pd.DataFrame({
        "Player": f["name"],
        "Projected": f["projection"],
        "80% confidence interval": [interval(p) for p in records],
        "Form": f["tag"].map(TAGS),
        "Why": [reason(p, absent[p["team"]], names, settings.learned)
                for p in records],
        "Heads up": [note(p) for p in records],
        "Team": f["team"].map(TEAMS),
        "Opponent": [("vs " if p["home"] else "@ ") + TEAMS[p["opp"]] for p in records],
        "Pos": f["eligible"].map("/".join),
        "Season avg": f["season"],
    })
    number = st.column_config.NumberColumn(format="%.1f")
    st.caption(f"Projected fantasy points for {day:%A, %B} {day.day} only. "
               "Select a row to see the math.")
    picked = st.dataframe(
        table, hide_index=True, width="stretch", height=430, on_select="rerun",
        selection_mode="single-row", key=f"table_{day}_{'-'.join(wanted or [])}",
        column_config={"Projected": number,
                       "80% confidence interval": st.column_config.TextColumn(
                           help="If they play, their score should land in this range about 8 "
                                "times out of 10."),
                       "Season avg": number,
                       "Why": st.column_config.TextColumn(width="large"),
                       "Heads up": st.column_config.TextColumn(width="medium")}).selection.rows
    p = records[picked[0] if picked and picked[0] < len(records) else 0]
    math(p, absent[p["team"]], names, tracker, settings)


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
         f"recent scoring"),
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
    st.subheader(f"{p['name']}: {p['projection']:.1f} projected", anchor=False)
    st.table(pd.DataFrame(steps, columns=["Step", "Points so far", "How"]).set_index("Step"))
    st.markdown(f"**80% confidence interval:** {interval(p)} fantasy points, if they play")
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
