"""Cached data loading and the formula sliders, used by every page."""
from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass

import pandas as pd
import streamlit as st

from fantasy import backtest, espn
from fantasy.projection import Settings, build_state

CACHE_SECONDS = 30 * 60
DEMO_ROSTERED_LIMIT = 50


@dataclass
class Data:
    season: int
    schedule: pd.DataFrame
    players: pd.DataFrame
    logs: pd.DataFrame
    league_name: str | None   # None means demo mode
    loaded_at: float


def league_login() -> espn.LeagueLogin | None:
    try:
        cfg = st.secrets.get("espn", {})
    except FileNotFoundError:   # no secrets file yet
        return None
    league_id = str(cfg.get("league_id", "")).strip()
    if not league_id:
        return None
    return espn.LeagueLogin(league_id, str(cfg.get("espn_s2", "")).strip(),
                            str(cfg.get("swid", "")).strip())


@st.cache_data(ttl=CACHE_SECONDS, show_spinner="Loading box scores from ESPN…")
def load(season: int, league_id: str | None) -> Data:
    login = league_login() if league_id else None
    schedule = espn.fetch_schedule(season)
    name, scoring = None, espn.DEFAULT_SCORING
    if login:
        name, scoring = espn.fetch_league_settings(season, login)
    raw = espn.fetch_players(season, login)
    players, logs = espn.build_tables(raw, schedule, season, scoring)
    return Data(season, schedule, players, logs, name, time.time())


def get_data() -> Data:
    """Load the league, or fall back to clearly labelled demo data."""
    season = espn.current_season(dt.datetime.now(espn.EASTERN).date())
    login = league_login()
    try:
        if login:
            try:
                return load(season, login.league_id)
            except espn.EspnError as e:
                st.error(f"Couldn't load your league: {e} Showing demo data instead.")
        return load(season, None)
    except espn.EspnError as e:
        st.error(str(e))
        if st.button("Try again"):
            st.rerun()
        st.stop()


@st.cache_resource(ttl=CACHE_SECONDS, max_entries=8, show_spinner=False)
def state_before(_logs: pd.DataFrame, period: int, loaded_at: float):
    return build_state(_logs, period)


@st.cache_data(ttl=CACHE_SECONDS, max_entries=2, show_spinner="Replaying the season…")
def replay(_logs: pd.DataFrame, loaded_at: float) -> pd.DataFrame:
    return backtest.replay(_logs)


DEFAULTS = {"w_season": 50, "w_l15": 30, "w_l7": 20, "star": 0.60, "team": 0.40,
            "pos_share": 60, "pull": 60, "hot": 15}


def _reset() -> None:
    st.session_state.update(DEFAULTS)


def settings_sidebar() -> Settings:
    for k, v in DEFAULTS.items():
        st.session_state.setdefault(k, v)
    with st.sidebar:
        st.subheader("Formula")
        with st.expander("Baseline (recent form)", expanded=True):
            st.slider("Season average %", 0, 100, step=5, key="w_season")
            st.slider("Last 15 games %", 0, 100, step=5, key="w_l15")
            st.slider("Last 7 games %", 0, 100, step=5, key="w_l7")
            total = sum(st.session_state[k] for k in ("w_season", "w_l15", "w_l7"))
            if total == 0:
                st.warning("All three are 0, so the season average is used.")
            elif total != 100:
                st.caption(f"These add up to {total}%, so they're rescaled to 100%.")
            st.slider("Hot / cold cutoff %", 5, 40, step=5, key="hot",
                      help="Last 7 games compared with the season average.")
        with st.expander("Who's out"):
            st.slider("Star boost strength", 0.0, 1.5, step=0.05, key="star",
                      help="How much of a missing star's production shifts to teammates.")
            st.slider("Team strength", 0.0, 1.5, step=0.05, key="team",
                      help="The same idea for the other rotation players.")
        with st.expander("Opponent defense"):
            st.slider("Position-specific share %", 0, 100, step=5, key="pos_share",
                      help="The rest is overall defensive rating.")
            st.slider("Caution on position numbers", 0, 150, step=10, key="pull",
                      help="Higher trusts position numbers less until a team has played "
                           "more games. They were mostly noise in testing.")
        st.button("Reset to defaults", on_click=_reset, width="stretch")
    v = st.session_state
    return Settings(w_season=v.w_season / 100, w_l15=v.w_l15 / 100, w_l7=v.w_l7 / 100,
                    star_strength=v.star, team_strength=v.team, position_share=v.pos_share / 100,
                    position_pull=v.pull, hot_cold=v.hot / 100)
