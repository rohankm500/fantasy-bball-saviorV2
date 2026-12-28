import datetime as dt
from types import SimpleNamespace

import pandas as pd
import streamlit as st

from views.cards import card_details, table_data


def details(points):
    """Two centers with two games each, a guard with one, and a guard who hasn't played."""
    players = pd.DataFrame({
        "id": [1, 2, 3, 4], "name": ["Big One", "Big Two", "Guard", "<b>Rookie</b>"],
        "pos": [5, 5, 1, 1], "eligible": [["C"], ["PF", "C"], ["PG"], ["PG"]], "team": [1, 2, 3, 3],
        "injury": ["OUT", "ACTIVE", "DAY_TO_DAY", "ACTIVE"],
        "returns": [dt.date(2027, 1, 9), None, None, None], "rostered": [50.0, 99.96, 12.34, 0.0]})
    logs = pd.DataFrame({"id": [1, 1, 2, 2, 3], "fp": points, "min": [30.0, 20.0, 31.0, 30.0, 12.0]})
    d = card_details(SimpleNamespace(season=2027, players=players), logs)
    assert d["labels"] == ["POS RANK", "Avg fpts", "Min", "2027 fpts", "% rost"]
    assert [pid for pid, _ in d["players"]] == [2, 1, 3, 4]        # most rostered first
    return dict(d["players"])


def test_card_details():
    d = details([700.0, 501.0, 40.0, 20.5, 5.0])
    assert d[1]["stats"] == ["C1", "600.5", "25.0", "1,201", "50.0%"]
    assert d[2]["stats"] == ["C2", "30.2", "30.5", "60", "100.0%"]
    assert d[3]["stats"][0] == "PG1"                               # ranked by position
    assert d[4]["stats"] == ["–", "–", "–", "–", "0.0%"]           # hasn't played
    assert d[1]["injury"] == "⚠️ Out, back 1/9" and d[3]["injury"] == "⚠️ Day-to-day"
    assert d[2]["about"].endswith("· PF/C") and not d[2]["injury"]


def test_rank_follows_the_leagues_scoring():
    assert details([10.0, 10.0, 40.0, 20.0, 5.0])[2]["stats"][0] == "C1"


def test_table_data():
    rows = pd.DataFrame({"Player": [[1], [2, " (9) + ", 1]], "Gain": [1.25, None], "Rank": [1, 2],
                         "Why": ["a", None]})
    d = table_data(rows, {1: "One", 2: "<b>Two</b>"}, {
        "Gain": st.column_config.NumberColumn(format="%+.1f", help="Points"),
        "Rank": st.column_config.NumberColumn(format="#%d"),
        "Why": st.column_config.TextColumn(width="large")})
    assert [(c["name"], c["number"], c["wide"], c["help"]) for c in d["columns"]] == [
        ("Player", False, False, None), ("Gain", True, False, "Points"),
        ("Rank", True, False, None), ("Why", False, True, None)]
    first, second = d["rows"]
    assert first == [{"parts": [[1, "One"]]}, {"value": 1.25, "text": "+1.2"},
                     {"value": 1.0, "text": "#1"}, {"text": "a"}]
    assert second == [{"parts": [[2, "<b>Two</b>"], " (9) + ", [1, "One"]]},
                      {"value": None, "text": "–"}, {"value": 2.0, "text": "#2"}, {"text": ""}]
