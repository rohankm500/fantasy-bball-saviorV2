"""Check results: projected fantasy points next to what players really scored."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from fantasy import espn, results
from fantasy.projection import Settings

from .league import remember
from .pickups import DEMO_ROSTERED_LIMIT


def render(nba: espn.NbaData, logs: pd.DataFrame, league: espn.League | None, version: tuple,
           settings: Settings) -> None:
    file = st.file_uploader(
        "Projections you saved", type="csv",
        help="Use the Save button on Daily pickups before the games, then add the file here "
             "once they're over.")
    if file:
        try:
            projected, day, loaded, scoring = results.from_csv(file)
        except espn.EspnError as e:
            st.error(str(e))
            return
        logs = espn.score(nba, scoring)   # the rules in place when it was saved
        st.caption(f"Your saved projections for {day:%A, %B} {day.day}, "
                   f"made with ESPN data from {loaded}.")
    else:
        if logs.empty:
            st.info("No games have finished yet this season.")
            return
        left, right = st.columns([1, 3], vertical_alignment="bottom")
        day = left.date_input("Day to check", logs["date"].max(), key="results_day",
                              min_value=logs["date"].min(), max_value=logs["date"].max())
        available = right.toggle(
            "Only current free agents", key="results_available",
            help="Availability is as of now, so someone picked up since then won't show.")
        st.caption("No saved file, so these projections are rebuilt with today's formula settings "
                   "and only the games before that day. They use who actually sat out, not that "
                   "day's injury list, so they can differ from what you saw.")
        projected = remember("rebuild", (version, day, settings),
                             lambda: results.rebuild(logs, day, settings))
        if available and not projected.empty:
            free = (set(league.status) if league else set(
                nba.players.loc[nba.players["rostered"] < DEMO_ROSTERED_LIMIT, "id"]))
            projected = projected[projected["id"].isin(free)]
        if projected.empty:
            st.warning("There's nothing to compare for that day. Either no games were played or "
                       "players didn't have enough earlier games to project.")
            return

    f = results.compare(projected, logs, nba.schedule, day, nba.loaded_at)
    done = f.dropna(subset=["actual"])
    if (f["note"] == results.NOT_FINAL).any():
        st.info("Some games aren't final yet. Scores show up about 4 hours after tip-off. "
                "Then press Refresh data in the sidebar.")
    if len(done):
        bias = -done["difference"].mean()
        a, b, c = st.columns(3)
        a.metric("Average miss", f"{done['difference'].abs().mean():.1f} pts",
                 help="How far projections were from the real score, in either direction.")
        b.metric("Beat their projection", f"{(done['difference'] > 0).sum()} of {len(done)}")
        c.metric("Projections ran", f"{abs(bias):.1f} {'high' if bias > 0 else 'low'}",
                 help="On average, across everyone who played.")
    number = st.column_config.NumberColumn(format="%.1f")
    st.dataframe(pd.DataFrame({
        "Player": f["name"], "Projected": f["projection"], "Actual": f["actual"],
        "Difference": f["difference"], "Minutes": f["min"], "Team": f["team"].map(espn.TEAMS),
        "Note": f["note"]}), hide_index=True, width="stretch", height=430, column_config={
            "Projected": number, "Actual": number,
            "Difference": st.column_config.NumberColumn(
                format="%+.1f", help="Actual minus projected. Plus means they beat it."),
            "Minutes": st.column_config.NumberColumn(format="%.0f")})
    if (f["note"] == results.DID_NOT_PLAY).any():
        st.caption("Players who didn't play aren't counted in the numbers above.")
