"""Fantasy NBA helper. Run with: streamlit run app.py"""
import datetime as dt

import streamlit as st

from fantasy import espn
from fantasy.projection import Settings
from views import cards, league, matchup, my_team, pickup_plan, pickups, trades, win_odds

st.set_page_config(page_title="Fantasy NBA helper", page_icon="🏀", layout="wide")
st.title("Fantasy NBA helper", anchor=False)

mine = league.sidebar()
team_id = league.my_team(mine)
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
settings = Settings(learned=True)
cards.show_on_hover(league.remember("cards", version, lambda: cards.card_details(nba, logs)))

pickups_tab, matchup_tab, team_tab, trades_tab = st.tabs(
    ["Daily pickups", "Rest of matchup", "My team", "Trades"], key="tab", on_change="rerun")
with pickups_tab:
    pickups.render(nba, logs, last_season, mine, team_id, version, settings)
with matchup_tab:
    if matchup_tab.open:   # only worked out when someone is looking
        win_odds.render(nba, logs, last_season, mine, team_id, version, settings)
        matchup.render(nba, logs, last_season, mine, version, settings)
        pickup_plan.render(nba, logs, last_season, mine, team_id, version, settings)
with team_tab:
    if team_tab.open:
        my_team.render(nba, logs, last_season, mine, team_id, version, settings)
with trades_tab:
    if trades_tab.open:
        trades.render(nba, logs, last_season, mine, team_id, version)
