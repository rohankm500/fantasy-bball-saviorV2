"""Player photos, the card that shows when you hover over a player, and tables with players in them.

Streamlit's own tables can't do either, so the parts that run in the browser are in views/browser.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from fantasy.espn import POSITIONS, TEAMS, NbaData
from fantasy.injuries import OUT

BROWSER = Path(__file__).parent / "browser"
NONE = "–"


def _component(name: str, html: str):
    read = lambda file: (BROWSER / file).read_text(encoding="utf-8")
    return st.components.v2.component(f"fantasy_{name}", html=html, css=read("cards.css"),
                                      js=read("photo.js") + read(f"{name}.js"),
                                      isolate_styles=False)


def injury_note(p) -> str:
    """⚠️ Out, back 1/9, or nothing if they're healthy."""
    if p["injury"] == "ACTIVE":
        return ""
    back = f", back {p['returns'].month}/{p['returns'].day}" if p["returns"] else ""
    return ("⚠️ Out" if p["injury"] in OUT else "⚠️ Day-to-day") + back


def card_details(nba: NbaData, logs: pd.DataFrame) -> dict:
    """What every player's card says, with the most-rostered players first. logs has the fantasy
    points under your league's scoring."""
    played = logs.groupby("id").agg(total=("fp", "sum"), average=("fp", "mean"),
                                    minutes=("min", "mean"))
    pos = dict(zip(nba.players["id"], nba.players["pos"]))
    rank = played["total"].groupby(played.index.map(pos)).rank(ascending=False, method="min")
    players = []
    for p in nba.players.sort_values("rostered", ascending=False).to_dict("records"):
        pid, stats = p["id"], [NONE] * 4
        if pid in played.index:
            s = played.loc[pid]
            stats = [f"{POSITIONS[p['pos']]}{rank[pid]:.0f}", f"{s['average']:.1f}",
                     f"{s['minutes']:.1f}", f"{s['total']:,.0f}"]
        players.append([int(pid), {
            "name": p["name"], "about": f"{TEAMS[p['team']]} · {'/'.join(p['eligible'])}",
            "injury": injury_note(p), "stats": [*stats, f"{p['rostered']:.1f}%"]}])
    return {"labels": ["POS RANK", "Avg fpts", "Min", f"{nba.season} fpts", "% rost"],
            "players": players}


def show_on_hover(details: dict) -> None:
    """Once a page. Works on every name on it, tables included."""
    _component("hover", "<span></span>")(data=details, key="player_cards")


def table_data(rows: pd.DataFrame, names: dict[int, str], columns: dict) -> dict:
    """Turns a table into what the browser needs. A cell that's a list can mix words with player
    ids, which become photos and names."""
    heads, cells = [], []
    for name in rows:
        config = columns.get(name) or {}
        kind = config.get("type_config") or {}
        number = pd.api.types.is_numeric_dtype(rows[name])
        shape = kind.get("format") or ("%.1f" if pd.api.types.is_float_dtype(rows[name]) else "%d")
        heads.append({"name": name, "help": config.get("help"), "number": number,
                      "wide": config.get("width") == "large"})
        column = []
        for x in rows[name]:
            if isinstance(x, list):
                column.append({"parts": [p if isinstance(p, str) else [int(p), names[p]]
                                         for p in x]})
            elif number:
                column.append({"value": None, "text": NONE} if pd.isna(x)
                              else {"value": float(x), "text": shape % x})
            else:
                column.append({"text": "" if pd.isna(x) else str(x)})
        cells.append(column)
    return {"columns": heads, "rows": [list(r) for r in zip(*cells)]}


def player_table(rows: pd.DataFrame, names: dict[int, str], key: str, columns: dict | None = None,
                 height: int | None = None, wrap: bool = False, on_click=None) -> None:
    """Like st.dataframe, for tables with players in them. wrap is for a few rows of long text.
    on_click gets the row number when a player's name is clicked."""
    data = table_data(rows, names, columns or {}) | {
        "height": height, "wrap": wrap, "clickable": on_click is not None}

    def clicked() -> None:
        row = st.session_state[key].clicked
        if row is not None:
            on_click(int(row))
    _component("table", '<div class="pt-root"></div>')(
        data=data, key=key, on_clicked_change=clicked if on_click else lambda: None)
