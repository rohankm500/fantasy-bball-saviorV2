"""Fantasy NBA helper. Run with: streamlit run app.py"""
import datetime as dt

import streamlit as st

from fantasy.espn import EASTERN
from views import backtest, pickups, shared

st.set_page_config(page_title="Fantasy NBA pickups", page_icon="🏀", layout="wide")

page = st.navigation([
    st.Page(lambda: pickups.render(data, settings), title="Daily pickups",
            icon=":material/person_add:", url_path="pickups", default=True),
    st.Page(lambda: backtest.render(data, settings), title="Test the formula",
            icon=":material/science:", url_path="test"),
])
settings = shared.settings_sidebar()
data = shared.get_data()

with st.sidebar:
    st.divider()
    st.caption(f"League: **{data.league_name}**" if data.league_name else "League: **demo mode**")
    loaded = dt.datetime.fromtimestamp(data.loaded_at, EASTERN)
    st.caption(f"ESPN data from {loaded:%-I:%M %p} ET")
    if st.button("Refresh data", width="stretch"):
        st.cache_data.clear()
        st.cache_resource.clear()
        st.rerun()

page.run()
