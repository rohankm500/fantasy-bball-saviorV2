"""Your players: each one's trade score, how they look from here, and who you're holding."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, League, NbaData
from fantasy.injuries import OUT
from fantasy.projection import MIN_GAMES, Tracker
from fantasy.roster_outlook import CLOSE, KEEP, UPGRADE, outlook, reasons
from fantasy.trade_finder import Side

from .league import held, hold, remember
from .trades import rest_of_season

MARKS = {KEEP: "🟢 Keep", CLOSE: "🟡 Close call", UPGRADE: "🔴 Could upgrade"}


def render(nba: NbaData, league: League, team_id: int, tracker: Tracker, version: tuple) -> None:
    today = dt.datetime.now(EASTERN).date()
    season = rest_of_season(nba, league, tracker, today, version, team_id)
    if season is None or not season.rosters[team_id]:
        return
    st.subheader("Your players", anchor=False)
    info = nba.players.set_index("id")
    names = info["name"].to_dict()
    hurt = set(info.index[info["injury"] != "ACTIVE"])
    healthy = [p for p in season.free if info.at[p, "injury"] not in OUT]
    side = Side(season.planner, season.rosters[team_id], season.free)
    found = remember("outlook", (season.key, team_id),
                     lambda: outlook(side, tracker, healthy, hurt, season.ahead))
    ranked = sorted(season.values, key=season.values.get, reverse=True)
    place = {p: n for n, p in enumerate(ranked, 1)}
    rows = sorted(found, key=lambda o: place[o.id])

    def injury(pid: int) -> str:
        p = info.loc[pid]
        if p["injury"] == "ACTIVE":
            return ""
        back = f", back {p['returns'].month}/{p['returns'].day}" if p["returns"] else ""
        return ("⚠️ Out" if p["injury"] in OUT else "⚠️ Day-to-day") + back

    mine, labels = held() & season.rosters[team_id], season.labels(team_id)
    st.dataframe(pd.DataFrame({
        "Player": [names[o.id] for o in rows],
        "Trade value": [season.values[o.id] for o in rows],
        "League rank": [place[o.id] for o in rows],
        "Projected": [season.ahead[o.id] for o in rows],
        "Season avg": [o.average if o.games >= MIN_GAMES else None for o in rows],
        "Last 15": [_last(tracker, o.id, 15) for o in rows],
        "Vs free agent": [o.edge for o in rows],
        "Outlook": [MARKS[o.verdict] + (" 📌" if o.id in mine else "") for o in rows],
        "Label": [labels[o.id].name if o.id in labels else "" for o in rows],
        "Heads up": [injury(o.id) for o in rows]}),
        hide_index=True, width="stretch", height=36 * (len(rows) + 1) + 2, column_config={
            "Trade value": st.column_config.NumberColumn(
                format="%.0f", help="The value the Trades tab uses. Out of 100, the most valuable "
                                    "player in your league. 0 is no better than a free agent."),
            "League rank": st.column_config.NumberColumn(
                format="#%d", help=f"By trade value, out of {len(ranked)} players on teams."),
            "Projected": st.column_config.NumberColumn(
                format="%.1f", help="What the trade formula expects per team game for the rest of "
                                    "the season. It's lower than a normal game because everyone "
                                    "misses some."),
            "Season avg": st.column_config.NumberColumn(format="%.1f"),
            "Last 15": st.column_config.NumberColumn(format="%.1f"),
            "Outlook": st.column_config.TextColumn(width=140, help="📌 means you're holding them."),
            "Label": st.column_config.TextColumn(
                width=110, help="Sell high means a hot streak that probably won't last, because "
                                "their minutes haven't gone up. Leaguemates may pay for it."),
            "Heads up": st.column_config.TextColumn(width=130),
            "Vs free agent": st.column_config.NumberColumn(
                format="%+.0f", help="Points a week you'd lose by swapping this player for the "
                                     "best healthy free agent, for the rest of the season. Below "
                                     "zero means the free agent projects better.")})

    names_by_value = [o.id for o in rows]
    key = f"holding_{team_id}"
    if key not in st.session_state:
        st.session_state[key] = [p for p in names_by_value if p in mine]
    st.multiselect("Players you're holding", names_by_value, format_func=names.get, key=key,
                   placeholder="Pick anyone you want to keep no matter what",
                   on_change=lambda: hold(st.session_state[key]),
                   help="The app won't suggest dropping or trading them on any tab. It's saved in "
                        "this page's link, so bookmark it again after a change.")

    for verdict, title in ((CLOSE, "Close calls: holding is fine"),
                           (UPGRADE, "Could upgrade"), (KEEP, "Keep")):
        group = [o for o in rows if o.verdict == verdict]
        if not group:
            continue
        with st.expander(f"{title} ({len(group)})", expanded=verdict == CLOSE):
            for o in group:
                why = " ".join(reasons(o, names.get(o.instead, "an empty spot"),
                                       season.ahead[o.id]))
                note = injury(o.id)
                sell = (f" **{labels[o.id].name}:** {labels[o.id].why}." if o.id in labels else "")
                st.markdown(f"- **{names[o.id]}:** {why}" + (f" {note}." if note else "") + sell)
    st.caption("This looks at the rest of the season. The moves below only look at one matchup, so "
               "they may drop a player who's worth holding. Guesses for one player miss by a lot, "
               "so treat close calls as your call. You can only add each free agent once.")


def _last(tracker: Tracker, pid: int, n: int) -> float | None:
    games = tracker.games.get(pid, [])[-n:]
    return sum(g["fp"] for g in games) / len(games) if len(games) >= MIN_GAMES else None
