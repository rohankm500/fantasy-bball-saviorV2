"""The player table both pickup pages use, and the pop-up behind each player's name."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from .cards import player_table

TAGS = {"Hot": "🔥 Hot", "Cold": "❄️ Cold", "Steady": "Steady"}


def chance_note(p: dict) -> str:
    """Day-to-day (60% to play), or Just back (60% to play), when it isn't certain."""
    if p["chance"] >= 1:
        return ""
    what = ((p["word"].capitalize() or "Day-to-day") if p["injury"] == "DAY_TO_DAY"
            else "Expected back")
    return f"⚠️ {what} ({p['chance']:.0%} to play)"


def table(players: pd.DataFrame, names: dict[int, str], key: str, columns: dict) -> int | None:
    """Show the table. Returns a row number only right after that player's name is clicked, so
    the pop-up doesn't come back when something else on the page changes."""
    def clicked(row: int) -> None:
        st.session_state["clicked"] = (key, row)
    player_table(players, names, key, columns, height=430, on_click=clicked)
    if st.session_state.get("clicked", ("", 0))[0] != key:
        return None
    row = st.session_state.pop("clicked")[1]
    return row if row < len(players) else None


def popup(p: dict, headline: str, details) -> None:
    """Name and headline, then position and streak, then whatever details() draws."""
    @st.dialog(f"{p['name']}: {headline}", width="large")
    def show() -> None:
        st.markdown(f"**{'/'.join(p['eligible'])}** · {TAGS[p['tag']]} streak")
        details()
    show()
