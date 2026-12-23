"""Sliders for the formula, and how it would have done so far this season."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from fantasy import backtest
from fantasy.projection import MINUTES_KEEP, LastSeason, Settings

from .league import remember

DEFAULTS = {"f_minutes": 70, "f_last": 200, "f_star": 70, "f_same": 60, "f_team": 80,
            "f_position": 70, "f_overall": 100, "f_hot": 15}


def settings() -> Settings:
    v = {k: st.session_state.get(k, d) for k, d in DEFAULTS.items()}
    return Settings(minutes_keep=v["f_minutes"], rate_minutes=v["f_last"],
                    star_strength=v["f_star"] / 100, same_position=v["f_same"] / 100,
                    team_strength=v["f_team"] / 100, position_strength=v["f_position"] / 100,
                    overall_strength=v["f_overall"] / 100, hot_cold=v["f_hot"] / 100)


def sliders() -> None:
    for k, d in DEFAULTS.items():
        st.session_state.setdefault(k, d)
    st.caption("Changes here also update Pickups, for this visit only.")
    a, b, c = st.columns(3, gap="large")
    a.markdown("**Minutes and scoring**")
    a.slider("Older games count %", MINUTES_KEEP[0], MINUTES_KEEP[-1], step=10, key="f_minutes",
             help="For recent minutes, how much each game counts compared with the one after it. "
                  "Lower reacts faster; 100 is a plain season average.")
    a.slider("Last season's weight (minutes)", 0, 1000, step=50, key="f_last",
             help="How many minutes of last season's scoring rate to mix in. Higher is steadier.")
    a.slider("Hot or cold at %", 5, 40, step=5, key="f_hot",
             help="Last 7 games compared with season average. Only changes the Form label.")
    b.markdown("**Who's out**")
    b.slider("Star boost %", 0, 150, step=5, key="f_star",
             help="How much of a missing star's production goes to teammates.")
    b.slider("Same position boost %", 0, 150, step=5, key="f_same",
             help="Extra for teammates who play the missing star's position.")
    b.slider("Rest of the rotation %", 0, 150, step=5, key="f_team",
             help="The same as star boost, for everyone else in the rotation.")
    c.markdown("**Defense**")
    c.slider("Position matchup %", 0, 150, step=5, key="f_position",
             help="How much fantasy points allowed to the player's position count.")
    c.slider("Overall defense %", 0, 150, step=5, key="f_overall",
             help="How much points allowed per 100 possessions count.")
    st.button("Reset", on_click=lambda: st.session_state.update(DEFAULTS))


def results(logs: pd.DataFrame, last: LastSeason, version: tuple, s: Settings) -> None:
    with st.spinner("Replaying the season…"):
        rows = remember("replay", version, lambda: backtest.replay(logs, last))
    if len(rows) < 200:
        st.info("There aren't enough games yet this season for a fair test.")
        return
    st.subheader("How it would have done this season", anchor=False)
    st.dataframe(backtest.compare(rows, s), hide_index=True, width="stretch", column_config={
        "Average miss": st.column_config.NumberColumn(
            format="%.2f", help="Fantasy points away from the real result. Lower is better."),
        "Better than season average": st.column_config.NumberColumn(format="%+.1f%%"),
        "Too high or low by": st.column_config.NumberColumn(format="%+.2f")})
    st.caption(f"{len(rows):,} games by players averaging 15+ minutes, projected using only "
               "earlier games. It assumes you knew exactly who would sit out, so real results "
               "will be a little worse. For the last three rows, a step "
               "helps only if its average miss is lower than the row above.")
