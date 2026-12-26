"""The player table both pickup pages use, and the pop-up behind each player's name."""
from __future__ import annotations

import pandas as pd
import streamlit as st

TAGS = {"Hot": "🔥 Hot", "Cold": "❄️ Cold", "Steady": "Steady"}


def chance_note(p: dict) -> str:
    """Day-to-day (60% to play), or Just back (60% to play), when it isn't certain."""
    if p["chance"] >= 1:
        return ""
    what = ((p["word"].capitalize() or "Day-to-day") if p["injury"] == "DAY_TO_DAY"
            else "Expected back")
    return f"⚠️ {what} ({p['chance']:.0%} to play)"


def _clicked(key: str, widget: str) -> None:
    for row, column in st.session_state[widget].selection.cells:
        if column == "Player":
            st.session_state["clicked"] = (key, row)


def _closed() -> None:
    """A new table key clears the selection, so the same name can be clicked again."""
    st.session_state["popups_closed"] = st.session_state.get("popups_closed", 0) + 1


def table(players: pd.DataFrame, key: str, columns: dict) -> int | None:
    """Show the table. Returns a row number only right after that player's name is clicked, so
    the pop-up doesn't come back when something else on the page changes."""
    widget = f"{key}_{st.session_state.get('popups_closed', 0)}"
    st.dataframe(players, hide_index=True, width="stretch", height=430, key=widget,
                 on_select=lambda: _clicked(key, widget), selection_mode="single-cell",
                 column_config=columns)
    if st.session_state.get("clicked", ("", 0))[0] != key:
        return None
    row = st.session_state.pop("clicked")[1]
    return row if row < len(players) else None


def popup(p: dict, headline: str, details) -> None:
    """Name and headline, then position and streak, then whatever details() draws."""
    @st.dialog(f"{p['name']}: {headline}", width="large", on_dismiss=_closed)
    def show() -> None:
        st.markdown(f"**{'/'.join(p['eligible'])}** · {TAGS[p['tag']]} streak")
        details()
    show()
