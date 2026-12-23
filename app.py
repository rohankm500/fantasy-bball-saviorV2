"""Fantasy NBA helper. Run with: streamlit run app.py"""
import datetime as dt

import streamlit as st

from fantasy import espn
from views import formula_test, league, matchup, pickups

st.set_page_config(page_title="Fantasy NBA helper", page_icon="🏀", layout="wide")
st.title("Fantasy NBA helper", anchor=False)

mine = league.sidebar()
try:
    nba = league.load_nba(league.season_now())
except espn.EspnError as e:
    st.error(str(e))
    st.stop()

loaded = dt.datetime.fromtimestamp(nba.loaded_at, espn.EASTERN)
st.sidebar.caption(f"NBA stats from {loaded:%I:%M %p} ET".replace("from 0", "from "))

scoring = mine.scoring if mine else espn.DEFAULT_SCORING
version = (nba.loaded_at, tuple(sorted(scoring.items())))
logs = league.remember("logs", version, lambda: espn.score(nba, scoring))
last_season = league.remember("last_season", version,
                              lambda: espn.score_last_season(nba, scoring))
settings = formula_test.settings()

# A trades tab goes here next.
pickups_tab, matchup_tab, test_tab = st.tabs(
    ["Daily pickups", "Rest of matchup", "Test the formula"], key="tab", on_change="rerun")
with pickups_tab:
    pickups.render(nba, logs, last_season, mine, version, settings)
with matchup_tab:
    if matchup_tab.open:   # only worked out when someone is looking
        matchup.render(nba, logs, last_season, mine, version, settings)
with test_tab:
    formula_test.sliders()
    if test_tab.open:   # slow, so only when someone is looking
        formula_test.results(logs, last_season, version, settings)
