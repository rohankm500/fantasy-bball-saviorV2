"""The sidebar form, and the only place a visitor's league and cookies are kept.

Privacy rule: anything from a league lives in st.session_state, which belongs to one visitor.
Only public NBA data goes in Streamlit's cache, because every visitor shares that.
"""
from __future__ import annotations

import datetime as dt
import time

import pandas as pd
import streamlit as st

from fantasy import espn
from fantasy.injuries import OUT
from fantasy.projection import EARLY_DAYS, Tracker, track

CACHE_SECONDS = 30 * 60
MIN_REFRESH_SECONDS = 120   # so one visitor can't make the app hammer ESPN for everyone


@st.cache_resource(ttl=CACHE_SECONDS, max_entries=1, show_spinner="Loading NBA stats from ESPN…")
def load_nba(season: int) -> espn.NbaData:
    return espn.fetch_nba(season)


def season_now() -> int:
    return espn.current_season(dt.datetime.now(espn.EASTERN).date())


def connect(login: espn.Login) -> None:
    league = espn.fetch_league(season_now(), login)
    st.session_state.update(league=league, login=login, league_loaded=time.time())
    st.query_params["league"] = login.league_id   # the ID only, never cookies


def disconnect() -> None:
    for key in ("league", "login", "league_loaded", "memo", "espn_s2", "swid", "league_id",
                "team", "held"):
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


def _pick_team(league: espn.League) -> None:
    """Kept in the link too, so a bookmark remembers it."""
    s = st.session_state
    if "team" not in s:
        saved = st.query_params.get("team", "")
        s.team = int(saved) if saved.isdecimal() else None
    if s.team not in league.teams:
        s.team = None
    st.selectbox("Your team", list(league.teams), key="team", placeholder="Pick your team",
                 format_func=lambda t: league.teams[t].name)
    if s.team is None:
        st.query_params.pop("team", None)
    else:
        st.query_params["team"] = str(s.team)


def held() -> set[int]:
    """Players the visitor wants to keep no matter what. Kept in the link, like the team."""
    s = st.session_state
    if "held" not in s:
        saved = st.query_params.get("hold", "").split("-")
        s.held = {int(p) for p in saved if p.isdecimal()}
    return set(s.held)


def hold(ids: list[int]) -> None:
    st.session_state["held"] = set(ids)
    if ids:
        st.query_params["hold"] = "-".join(map(str, sorted(ids)))
    else:
        st.query_params.pop("hold", None)


def my_team(league: espn.League | None) -> int | None:
    return st.session_state.get("team") if league else None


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
            _pick_team(league)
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


def fits(nba: espn.NbaData) -> dict[int, tuple]:
    return dict(zip(nba.players["id"], nba.players["slots"]))


def slots_left(nba: espn.NbaData, league: espn.League, team: espn.Team, date: dt.date,
               now: float | None = None) -> dict[int, int]:
    """Today's lineup slots that aren't taken by someone whose game has started."""
    s = nba.schedule
    started = s[(s["date"] == date) & (s["start"] <= (now or time.time()))]
    locked = set(started["home"]) | set(started["away"])
    nba_team = dict(zip(nba.players["id"], nba.players["team"]))
    slots = dict(league.starters)
    for spot in team.spots:
        if spot.slot in slots and nba_team.get(spot.id) in locked:
            slots[spot.slot] = max(0, slots[spot.slot] - 1)
    return slots


WIDELY_ROSTERED = 50     # percent of ESPN leagues


def been_hurt(nba: espn.NbaData, tracker: Tracker) -> dict[int, bool]:
    """Whether an injury explains why someone has hardly played. If they're healthy now but still
    on most fantasy teams, they've just come back. Otherwise they aren't in the rotation."""
    late = tracker.days >= EARLY_DAYS
    return {p: injury in OUT or (late and rostered >= WIDELY_ROSTERED) for p, injury, rostered in
            zip(nba.players["id"], nba.players["injury"], nba.players["rostered"])}


def typical_games(nba: espn.NbaData, tracker: Tracker) -> dict[int, float]:
    """What every player usually scores."""
    return {pid: tracker.typical(pid, hurt) for pid, hurt in been_hurt(nba, tracker).items()}


def tracker_now(nba: espn.NbaData, logs: pd.DataFrame, last_season: dict,
                version: tuple) -> tuple[int, Tracker]:
    """The next ESPN day with a game to come, and everything known before it."""
    s = nba.schedule
    period = int(s.loc[s["start"] > time.time(), "period"].min())
    return period, remember("tracker_now", (*version, period),
                            lambda: track(logs, period, last_season))


def remember(name: str, key: tuple, make):
    """Keep one slow result per name, for this visitor only."""
    memo = st.session_state.setdefault("memo", {})
    if name not in memo or memo[name][0] != key:
        memo[name] = (key, make())
    return memo[name][1]
