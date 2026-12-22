"""Sliders for the formula, and how it would have done so far this season."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from fantasy import backtest
from fantasy.projection import Settings

from .league import remember

DEFAULTS = {"f_season": 50, "f_l15": 30, "f_l7": 20, "f_star": 60, "f_team": 40,
            "f_position": 60, "f_hot": 15}


def settings() -> Settings:
    v = {k: st.session_state.get(k, d) / 100 for k, d in DEFAULTS.items()}
    return Settings(w_season=v["f_season"], w_l15=v["f_l15"], w_l7=v["f_l7"],
                    star_strength=v["f_star"], team_strength=v["f_team"],
                    position_share=v["f_position"], hot_cold=v["f_hot"])


def sliders() -> None:
    for k, d in DEFAULTS.items():
        st.session_state.setdefault(k, d)
    st.caption("Changes here also update Daily pickups, for this visit only.")
    a, b, c = st.columns(3, gap="large")
    a.markdown("**Previous streak**")
    a.slider("Season average %", 0, 100, step=5, key="f_season")
    a.slider("Last 15 games %", 0, 100, step=5, key="f_l15")
    a.slider("Last 7 games %", 0, 100, step=5, key="f_l7")
    total = sum(st.session_state[k] for k in ("f_season", "f_l15", "f_l7"))
    if total != 100:
        a.caption("All zero, so season average is used." if not total else
                  f"These add up to {total}%, so they're scaled to 100%.")
    b.markdown("**Who's out**")
    b.slider("Star boost %", 0, 150, step=5, key="f_star",
             help="How much of a missing star's production goes to teammates.")
    b.slider("Team strength %", 0, 150, step=5, key="f_team",
             help="The same, for the rest of the rotation.")
    c.markdown("**Defense and form**")
    c.slider("Position-specific %", 0, 100, step=5, key="f_position",
             help="The rest is overall defensive rating.")
    c.slider("Hot or cold at %", 5, 40, step=5, key="f_hot",
             help="Last 7 games compared with season average.")
    st.button("Reset", on_click=lambda: st.session_state.update(DEFAULTS))


def results(logs: pd.DataFrame, version: tuple, s: Settings) -> None:
    with st.spinner("Replaying the season…"):
        rows = remember("replay", version, lambda: backtest.replay(logs))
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
               "will be a little worse. A step helps only if its average miss is lower than "
               "the row above.")
