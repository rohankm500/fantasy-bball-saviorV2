"""Daily pickups: free agents ranked by projected fantasy points."""
from __future__ import annotations

import datetime as dt
import time

import altair as alt
import pandas as pd
import streamlit as st

from fantasy import backtest
from fantasy.espn import EASTERN, POSITIONS, TEAMS
from fantasy.projection import MIN_GAMES, Settings, project, slate

from . import shared

TAGS = {"Hot": "🔥 Hot", "Cold": "❄️ Cold", "Steady": "Steady"}
INJURY = {"ACTIVE": "", "DAY_TO_DAY": "⚠️ Day-to-day", "OUT": "Out"}


def pct(x: float) -> float:
    return round((x - 1) * 100, 1) + 0.0   # + 0.0 turns -0.0 into 0.0


def whole(x: float) -> str:
    """+4%, -3% or 0%, never -0%."""
    n = round((x - 1) * 100)
    return f"{n:+d}%" if n else "0%"


def tip_off(start: float) -> str:
    when = f"{dt.datetime.fromtimestamp(start, EASTERN):%-I:%M %p}"
    return f"{when} (started)" if start <= time.time() else when


def render(data: shared.Data, settings: Settings) -> None:
    st.title("Daily pickups")
    if data.league_name is None:
        st.info(f"**Demo mode:** showing players rostered in under {shared.DEMO_ROSTERED_LIMIT}% "
                "of ESPN leagues. Add your league ID to see your real free agents "
                "(steps are in README.md).")

    today = dt.datetime.now(EASTERN).date()
    upcoming = data.schedule[data.schedule["date"] >= today]
    if upcoming.empty:
        st.warning("There are no games left on this season's schedule.")
        return

    c1, c2, c3, c4 = st.columns([1.2, 2, 1, 1])
    day = c1.date_input("Date", value=upcoming["date"].min(), min_value=today,
                        max_value=upcoming["date"].max())
    wanted = c2.pills("Position", list(POSITIONS.values()), selection_mode="multi")
    min_minutes = c3.number_input("Min. minutes per game", 0, 40, 15)
    min_games = c4.number_input("Min. games played", 1, 82, MIN_GAMES)
    dtd_out = st.toggle("Treat day-to-day players as out")

    games = data.schedule[data.schedule["date"] == day]
    if games.empty:
        nxt = upcoming.loc[upcoming["date"] > day, "date"]
        st.warning(f"No NBA games on {day:%A, %B %-d}."
                   + (f" The next games are on {nxt.min():%A, %B %-d}." if len(nxt) else ""))
        return
    if day > today:
        st.caption("Future date: this assumes today's injury list still applies. "
                   "Check again on game day.")

    state = shared.state_before(data.logs, int(games["period"].iloc[0]), data.loaded_at)
    features, absent = slate(state, data.players, games, dtd_out)
    if features.empty:
        st.warning("There aren't enough games played yet to project anyone.")
        return
    f = project(features, settings)
    if data.league_name is None:
        f = f[f["rostered"] < shared.DEMO_ROSTERED_LIMIT]
    else:
        f = f[f["league_status"].isin(["FREEAGENT", "WAIVERS"])]
    f = f[(f["mpg"] >= min_minutes) & (f["gp"] >= min_games)]
    if wanted:
        f = f[f["eligible"].map(lambda e: bool(set(e) & set(wanted)))]
    if f.empty:
        st.warning("No free agents match these filters. Try lowering the minimums.")
        return

    f = f.sort_values("projection", ascending=False).reset_index(drop=True)
    past = backtest.evaluate(shared.replay(data.logs, data.loaded_at), settings)
    f[["low", "high"]] = backtest.typical_ranges(past, f["projection"])

    tips = {t: s for g in games.itertuples() for t, s in ((g.home, g.start), (g.away, g.start))}
    table = pd.DataFrame({
        "Player": f["name"],
        "Team": f["team"].map(TEAMS),
        "Pos": f["eligible"].map("/".join),
        "Opponent": [("vs " if h else "@ ") + TEAMS[o] for h, o in zip(f["at_home"], f["opp"])],
        "Tip-off (ET)": [tip_off(tips[t]) for t in f["team"]],
        "Injury": f["injury"].map(lambda s: INJURY.get(s, s.replace("_", " ").capitalize())),
        "Projected": f["projection"],
        "Typical range": [f"{a:.0f} to {b:.0f}" if a == a else "" for a, b in zip(f["low"], f["high"])],
        "Form": f["tag"].map(TAGS),
        "Baseline": f["baseline"],
        "Star boost": f["star_boost"].map(lambda x: round((x - 1) * 100)),
        "Team strength": f["team_factor"].map(lambda x: round((x - 1) * 100)),
        "Defense": f["defense"].map(lambda x: round((x - 1) * 100)),
        "Waivers": f["league_status"].eq("WAIVERS"),
        "Rostered": f["rostered"],
    })
    if data.league_name is None:
        table = table.drop(columns="Waivers")

    percent = st.column_config.NumberColumn(format="%+d%%")
    st.caption(f"{len(games)} games, {len(f)} players. Select a row to see the math behind it.")
    picked = st.dataframe(
        table, hide_index=True, width="stretch", height=460,
        on_select="rerun", selection_mode="single-row",
        key=f"table_{day}_{'-'.join(wanted or [])}_{min_minutes}_{min_games}_{dtd_out}",
        column_config={
            "Projected": st.column_config.NumberColumn(format="%.1f"),
            "Baseline": st.column_config.NumberColumn(format="%.1f"),
            "Typical range": st.column_config.TextColumn(
                help="Half of past games with a similar projection landed in this range."),
            "Star boost": percent, "Team strength": percent, "Defense": percent,
            "Rostered": st.column_config.NumberColumn(format="%.0f%%"),
        })
    rows = picked.selection.rows
    detail(f.iloc[rows[0] if rows and rows[0] < len(f) else 0], state, data, absent, settings)


def detail(p: pd.Series, state, data: shared.Data, absent: dict, settings: Settings) -> None:
    st.subheader(f"Why {p['name']}: {p['projection']:.1f} projected")
    left, right = st.columns([1, 1], gap="large")
    w = settings.weights
    after_context = p["baseline"] * p["context"]
    with left:
        st.table(pd.DataFrame([
            {"Step": "Baseline", "Points": f"{p['baseline']:.1f}",
             "How": f"{w['season']:.0%} × {p['season']:.1f} season + {w['l15']:.0%} × {p['l15']:.1f} "
                    f"last 15 + {w['l7']:.0%} × {p['l7']:.1f} last 7"},
            {"Step": "Who's out", "Points": f"{after_context:.1f}",
             "How": f"Star boost {whole(p['star_boost'])}, team strength {whole(p['team_factor'])}"
                    + (" (limited by the cap)" if p["capped"] else "")},
            {"Step": "Defense", "Points": f"{p['projection']:.1f}",
             "How": f"Position {whole(p['position_def'])}, overall {whole(p['overall_def'])}, "
                    f"combined {whole(p['defense'])}"},
        ]).set_index("Step"))

        opp, pos = TEAMS[p["opp"]], POSITIONS[p["pos"]]
        st.markdown(
            f"**{opp} defense:** allows {p['def_rating']:.1f} points per 100 possessions "
            f"(league average {p['league_rating']:.1f}). Against {pos}s it allows "
            f"{abs(pct(p['pos_raw'])):.0f}% {'more' if p['pos_raw'] >= 1 else 'fewer'} fantasy points "
            f"than average, counted as {pct(p['position_def']):+.1f}% after the caution setting.")
        out = sorted((a for a in absent[p["team"]] if a.id != p["id"]), key=lambda a: -a.share)
        names = dict(zip(data.players["id"], data.players["name"]))
        if out:
            st.markdown(f"**Out for {TEAMS[p['team']]}:** " + ", ".join(
                f"{names[a.id]}{' (star)' if a.star else ''}" for a in out))
            st.caption("Only new absences move the projection. If someone has been out a while, "
                       f"{p['name']}'s recent games already reflect it.")
        else:
            st.markdown(f"**Out for {TEAMS[p['team']]}:** no rotation players")
    with right:
        recent_chart(state.history[p["id"]][-15:], p)


def recent_chart(games: list[dict], p: pd.Series) -> None:
    dark = st.context.theme.type == "dark"
    ink, bar = ("#c3c2b7", "#338ced") if dark else ("#52514e", "#257de0")
    df = pd.DataFrame([{"n": i, "Game": f"{g['date']:%b %-d}", "Opponent": TEAMS[g["opp"]],
                        "Fantasy points": g["fp"], "Minutes": g["min"]} for i, g in enumerate(games)])
    st.markdown(f"**Last {len(df)} games** (dashed line: season average, {p['season']:.1f})")
    x = alt.X("Game:N", sort=alt.SortField("n"), title=None,
              axis=alt.Axis(labelAngle=0, labelOverlap=True, ticks=False))
    bars = alt.Chart(df).mark_bar(color=bar, size=18, cornerRadiusEnd=4).encode(
        x=x, y=alt.Y("Fantasy points:Q", title="Fantasy points", axis=alt.Axis(tickCount=5)),
        tooltip=["Game", "Opponent", alt.Tooltip("Fantasy points:Q", format=".0f"),
                 alt.Tooltip("Minutes:Q", format=".0f")])
    line = alt.Chart(pd.DataFrame({"y": [p["season"]]})).mark_rule(
        color=ink, strokeDash=[5, 4], strokeWidth=2).encode(y="y:Q")
    st.altair_chart((bars + line).properties(height=250), width="stretch")
