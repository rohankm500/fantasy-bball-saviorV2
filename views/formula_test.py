"""Sliders for the formula, and how it would have done so far this season."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from fantasy import backtest, record
from fantasy.projection import LEARNED, TERMS, Settings

from .league import remember

DEFAULTS = {"f_season": 50, "f_l15": 30, "f_l7": 20, "f_star": 60, "f_team": 40,
            "f_position": 60, "f_hot": 15}
LEARNED_MODE, SLIDER_MODE = "Learned from past seasons", "My own sliders"


def settings() -> Settings:
    v = {k: st.session_state.get(k, d) / 100 for k, d in DEFAULTS.items()}
    return Settings(learned=st.session_state.get("f_mode", LEARNED_MODE) == LEARNED_MODE,
                    w_season=v["f_season"], w_l15=v["f_l15"], w_l7=v["f_l7"],
                    star_strength=v["f_star"], team_strength=v["f_team"],
                    position_share=v["f_position"], hot_cold=v["f_hot"])


def sliders() -> None:
    for k, d in DEFAULTS.items():
        st.session_state.setdefault(k, d)
    learned = st.radio("Formula", [LEARNED_MODE, SLIDER_MODE], key="f_mode",
                       horizontal=True) == LEARNED_MODE
    st.caption("Changes here also update Daily pickups, for this visit only.")
    if learned:
        first, last = LEARNED["trained_on"][0], LEARNED["trained_on"][-1]
        with st.expander("What the model learned"):
            st.dataframe(pd.DataFrame([
                {"Ingredient": TERMS[k], "Weight": w} for k, w in LEARNED["weights"].items()]),
                hide_index=True, width="stretch",
                column_config={"Weight": st.column_config.NumberColumn(format="%.2f")})
            st.caption(f"Learned from the {first - 1}-{first % 100:02d} to {last - 1}-"
                       f"{last % 100:02d} seasons. Each ingredient is multiplied by its weight, "
                       "then they're added up.")
        st.caption("The sliders for the original formula are off. Only hot or cold still applies.")
    a, b, c = st.columns(3, gap="large")
    a.markdown("**Previous streak**")
    a.slider("Season average %", 0, 100, step=5, key="f_season", disabled=learned)
    a.slider("Last 15 games %", 0, 100, step=5, key="f_l15", disabled=learned)
    a.slider("Last 7 games %", 0, 100, step=5, key="f_l7", disabled=learned)
    total = sum(st.session_state[k] for k in ("f_season", "f_l15", "f_l7"))
    if total != 100:
        a.caption("All zero, so season average is used." if not total else
                  f"These add up to {total}%, so they're scaled to 100%.")
    b.markdown("**Who's out**")
    b.slider("Star boost %", 0, 150, step=5, key="f_star", disabled=learned,
             help="How much of a missing star's production goes to teammates.")
    b.slider("Team strength %", 0, 150, step=5, key="f_team", disabled=learned,
             help="The same, for the rest of the rotation.")
    c.markdown("**Defense and form**")
    c.slider("Position-specific %", 0, 100, step=5, key="f_position", disabled=learned,
             help="The rest is overall defensive rating.")
    c.slider("Hot or cold at %", 5, 40, step=5, key="f_hot",
             help="Last 7 games compared with season average.")
    st.button("Reset", on_click=lambda: st.session_state.update(DEFAULTS))


def live_record() -> None:
    """Guesses saved before the games, and how they turned out."""
    st.subheader("Real guesses, checked afterward", anchor=False)
    f = record.load()
    if f.empty:
        st.info("Nothing to show yet. Guesses are saved every day before the games and checked "
                "the next day.")
        return
    number = st.column_config.NumberColumn(format="%.1f")
    percent = st.column_config.NumberColumn(format="%.0f%%")
    days = f["date"].nunique()
    st.dataframe(record.scores(f), hide_index=True, width="stretch", column_config={
        "Average miss": number, "Top 5 pickups scored": number})
    st.caption(f"{len(f):,} guesses over {days} day{'s' if days != 1 else ''}, with ESPN's standard "
               "scoring and the injury news at the time. Every guess is in the track_record folder.")
    with st.expander("Is the injury news right?"):
        st.dataframe(record.injury_check(f), hide_index=True, width="stretch", column_config={
            "We said": percent, "Really played": percent})


def results(logs: pd.DataFrame, last_season: dict, version: tuple, s: Settings) -> None:
    with st.spinner("Replaying the season…"):
        rows = remember("replay", version, lambda: backtest.replay(logs, last_season))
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
               "will be a little worse.")
