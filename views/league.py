"""The sidebar form, and the only place a visitor's league and cookies are kept.

Privacy rule: anything from a league lives in st.session_state, which belongs to one visitor.
Only public NBA data goes in Streamlit's cache, because every visitor shares that.
"""
from __future__ import annotations

import datetime as dt
import time

import streamlit as st

from fantasy import espn

CACHE_SECONDS = 30 * 60
MIN_REFRESH_SECONDS = 120   # so one visitor can't make the app hammer ESPN for everyone


@st.cache_resource(ttl=CACHE_SECONDS, max_entries=1, show_spinner="Loading NBA stats from ESPN…")
def load_nba(season: int) -> espn.NbaData:
    """This season's games and last season's totals."""
    return espn.fetch_nba(season)


def season_now() -> int:
    return espn.current_season(dt.datetime.now(espn.EASTERN).date())


def connect(login: espn.Login) -> None:
    league = espn.fetch_league(season_now(), login)
    st.session_state.update(league=league, login=login, league_loaded=time.time())
    st.query_params["league"] = login.league_id   # the ID only, never cookies


def disconnect() -> None:
    for key in ("league", "login", "league_loaded", "memo", "espn_s2", "swid", "league_id"):
        st.session_state.pop(key, None)
    st.query_params.clear()


def _submit() -> None:
    s = st.session_state
    s.pop("league_error", None)
    try:
        with st.spinner("Connecting to ESPN…"):
            connect(espn.Login.from_input(s.league_id, s.espn_s2, s.swid))
    except espn.EspnError as e:
        s.league_error = str(e)


def _refresh() -> None:
    s = st.session_state
    try:
        if time.time() - load_nba(season_now()).loaded_at > MIN_REFRESH_SECONDS:
            load_nba.clear()
        if "login" in s and time.time() - s.league_loaded > MIN_REFRESH_SECONDS:
            connect(s.login)
    except espn.EspnError as e:
        s.league_error = str(e)


def sidebar() -> espn.League | None:
    s = st.session_state
    if "started" not in s:   # first load of a bookmarked link
        s.started = True
        if saved := st.query_params.get("league"):
            s.league_id = saved
            try:
                connect(espn.Login.from_input(saved))
            except espn.EspnError as e:
                s.league_error = str(e)
    # Free agents change all day, so an open page picks up new ones by itself.
    if "login" in s and time.time() - s.league_loaded > CACHE_SECONDS:
        _refresh()

    with st.sidebar:
        league = s.get("league")
        if league:
            st.subheader(league.name, anchor=False)
            st.caption("Connected. Bookmark this page to come back to your league.")
            st.button("Use a different league", on_click=disconnect, width="stretch")
        else:
            st.subheader("Connect your league", anchor=False)
            with st.form("connect", border=False):
                st.text_input("ESPN league ID", key="league_id",
                              help="The number after leagueId= in your league's web address.")
                with st.expander("Private league? Add your cookies"):
                    st.text_input("espn_s2", key="espn_s2", type="password")
                    st.text_input("SWID", key="swid", type="password")
                    st.markdown(
                        "1. On a computer, sign in at fantasy.espn.com in Chrome.\n"
                        "2. Press F12 (Mac: Cmd+Option+I) and open **Application**.\n"
                        "3. Under **Cookies**, choose the ESPN site, then copy the values of "
                        "`espn_s2` and `SWID`.")
                    st.caption(
                        "These work like a password to your ESPN account, so only enter them on "
                        "an app you trust. They're kept in memory for this visit, sent only to "
                        "ESPN, and never saved. To skip this, your league manager can make the "
                        "league viewable to the public in ESPN's league settings.")
                st.form_submit_button("Connect", type="primary", on_click=_submit, width="stretch")
        if error := s.get("league_error"):
            st.error(error)
        st.divider()
        st.button("Refresh data", on_click=_refresh, width="stretch")
    return league


def remember(name: str, key: tuple, make):
    """Keep one slow result per name, for this visitor only."""
    memo = st.session_state.setdefault("memo", {})
    if name not in memo or memo[name][0] != key:
        memo[name] = (key, make())
    return memo[name][1]
