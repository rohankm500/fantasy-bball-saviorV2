"""Runs the real pages with ESPN replaced by small made-up data."""
import datetime as dt
import time

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from fantasy import espn
from tests.test_projection import make_logs, make_players


@pytest.fixture
def app(monkeypatch):
    st.cache_data.clear()
    st.cache_resource.clear()
    today = dt.datetime.now(espn.EASTERN).date()
    sched = pd.DataFrame([{"gid": f"n{i}", "period": 20 + i, "start": time.time() + i * 86400,
                           "date": today + dt.timedelta(days=i), "home": 1, "away": 2} for i in (0, 2)])
    monkeypatch.setattr(espn, "fetch_schedule", lambda season: sched)
    monkeypatch.setattr(espn, "fetch_players", lambda season, login=None: [])
    players = make_players({11: "OUT"})
    players["league_status"] = ["FREEAGENT" if i % 2 else "ONTEAM" for i in players["id"]]
    monkeypatch.setattr(espn, "build_tables", lambda *a, **k: (players, make_logs()))
    return AppTest.from_file("../app.py", default_timeout=20)


def test_demo_mode(app):
    app.run()
    assert not app.exception
    assert "Demo mode" in app.info[0].value
    assert "11" not in list(app.dataframe[0].value["Player"])


def test_league_mode_shows_only_free_agents(app, monkeypatch):
    monkeypatch.setattr(espn, "fetch_league_settings", lambda s, l: ("My League", espn.DEFAULT_SCORING))
    app.secrets["espn"] = {"league_id": "1"}
    app.run()
    assert not app.exception and not app.info
    assert set(app.dataframe[0].value["Player"]) == {"13", "15", "21", "23", "25"}


def test_league_failure_falls_back_to_demo(app, monkeypatch):
    def private(season, login):
        raise espn.EspnError("ESPN says this league is private.")
    monkeypatch.setattr(espn, "fetch_league_settings", private)
    app.secrets["espn"] = {"league_id": "1"}
    app.run()
    assert not app.exception
    assert "private" in app.error[0].value and "Demo mode" in app.info[0].value


def test_espn_down(app, monkeypatch):
    def down(season):
        raise espn.EspnError("Couldn't reach ESPN.")
    monkeypatch.setattr(espn, "fetch_schedule", down)
    app.run()
    assert not app.exception
    assert "Couldn't reach ESPN" in app.error[0].value


def test_day_without_games(app):
    app.run()
    app.date_input[0].set_value(dt.datetime.now(espn.EASTERN).date() + dt.timedelta(days=1)).run()
    assert not app.exception
    assert "No NBA games" in app.warning[0].value


def test_sliders_and_reset(app):
    app.run()
    for key in ("w_season", "w_l15", "w_l7"):
        app.slider(key=key).set_value(0)
    app.run()
    assert not app.exception and "All three are 0" in app.warning[0].value
    next(b for b in app.button if b.label == "Reset to defaults").click().run()
    assert app.slider(key="w_season").value == 50
