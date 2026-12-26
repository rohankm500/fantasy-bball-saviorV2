"""Trades: what each side of a trade should score from here on."""
from __future__ import annotations

import datetime as dt
import time

import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, TEAMS, League, NbaData
from fantasy.injuries import chance
from fantasy.projection import Tracker
from fantasy.team import Planner

from .league import fits, remember, tracker_now, typical_games

FREE_AGENTS = 30
CLOSE = 0.5      # lineup points a week, too little to call a winner


def outlook(nba: NbaData, typical: dict[int, float], ids: set[int], games: pd.DataFrame,
            today: dt.date) -> dict[dt.date, dict[int, float]]:
    """Each player's typical game on every day their team plays, times the chance they play."""
    dates: dict[int, list] = {}
    for g in games.itertuples():
        for team in (g.home, g.away):
            dates.setdefault(team, []).append(g.date)
    days: dict[dt.date, dict[int, float]] = {}
    for p in nba.players[nba.players["id"].isin(ids)].to_dict("records"):
        points = typical[p["id"]]
        for date in dates.get(p["team"], []):
            days.setdefault(date, {})[p["id"]] = points * chance(
                p["injury"], p["word"], p["returns"], date, today)
    return days


def comparison(nba: NbaData, tracker: Tracker, typical: dict[int, float], planner: Planner,
               gives: list[int], gets: list[int]) -> pd.DataFrame:
    info, rows = nba.players.set_index("id"), []
    for side, ids in (("You give", gives), ("You get", gets)):
        for pid in ids:
            p, played = info.loc[pid], tracker.games.get(pid, [])
            back = p["returns"]
            rows.append({
                "Side": side, "Player": p["name"], "Team": TEAMS[p["team"]],
                "Per game": typical[pid],
                "Games left": sum(pid in d for d in planner.days.values()),
                "Rest of season": planner.alone(pid),
                "Season avg": sum(g["fp"] for g in played) / len(played) if played else None,
                "Heads up": "" if p["injury"] == "ACTIVE" else "⚠️ " + (
                    "Day-to-day" if p["injury"] == "DAY_TO_DAY" else "Out")
                    + (f", expected back {back.month}/{back.day}" if back else "")})
    return pd.DataFrame(rows)


def verdict(name: str, change: float) -> str:
    if abs(change) < CLOSE:
        return f"**{name}:** about even ({change:+.1f} lineup points a week)."
    return (f"**{name}:** {'better' if change > 0 else 'worse'} by about {abs(change):.1f} lineup "
            "points a week.")


def render(nba: NbaData, logs: pd.DataFrame, last_season: dict, league: League | None,
           team_id: int | None, version: tuple) -> None:
    today = dt.datetime.now(EASTERN).date()
    s = nba.schedule
    games = s[s["start"] > time.time()]
    if league and league.last_period:
        games = games[games["period"] <= league.last_period]
    if games.empty:
        st.warning("There are no games left this season.")
        return
    _, tracker = tracker_now(nba, logs, last_season, version)
    names = dict(zip(nba.players["id"], nba.players["name"]))
    typical = typical_games(nba, tracker)
    mine = league.teams.get(team_id) if league else None
    left, right = st.columns(2)

    def pick(column, label: str, ids: list[int], key: str) -> list[int]:
        ids = sorted((i for i in ids if i in names), key=typical.get, reverse=True)
        return column.multiselect(label, ids, format_func=names.get, key=key)

    if mine:
        others = [t for t in league.teams if t != team_id]
        if not others:
            st.info("There's no other team in this league to trade with.")
            return
        other_id = right.selectbox("Trade with", others, key="trade_with",
                                   format_func=lambda t: league.teams[t].name)
        left.selectbox("Your team", [mine.name], disabled=True)
        theirs = league.teams[other_id]
        gives = pick(left, "You give", [x.id for x in mine.spots], f"give_{team_id}")
        gets = pick(right, "You get", [x.id for x in theirs.spots], f"get_{other_id}")
    else:
        st.info("Comparing any players. Connect your league and pick your team to see what a trade "
                "does to both lineups.")
        gives = pick(left, "You give", list(names), "give_any")
        gets = pick(right, "You get", list(names), "get_any")
    if not gives or not gets:
        st.write("Pick at least one player on each side.")
        return
    if set(gives) & set(gets):
        st.warning("The same player is on both sides.")
        return

    ids = set(gives) | set(gets)
    free: list[int] = []
    if mine:
        free = sorted((p for p in league.status if p in names), key=typical.get,
                      reverse=True)[:FREE_AGENTS]
        ids |= {x.id for t in (mine, theirs) for x in t.spots} | set(free)
    key = (*version, today, len(games), frozenset(ids))
    planner = remember("trade_planner", key, lambda: Planner(
        outlook(nba, typical, ids, games, today), fits(nba), league.starters if league else {}))

    number = st.column_config.NumberColumn(format="%.1f")
    if mine:
        weeks = max((games["date"].max() - today).days + 1, 7) / 7
        notes = []
        for team, out, into in ((mine, set(gives), set(gets)), (theirs, set(gets), set(gives))):
            roster = {x.id for x in team.spots}
            after, added, dropped = planner.after_trade(roster, out, into, free)
            change = (planner.total(after) - planner.total(roster)) / weeks
            st.markdown(verdict("You" if team is mine else team.name, change))
            who = "you" if team is mine else team.name
            if added:
                notes.append(f"{who} would pick up {', '.join(names[p] for p in added)}")
            if dropped:
                notes.append(f"{who} would drop {', '.join(names.get(p, '?') for p in dropped)}")
        if notes:
            st.caption(f"To keep rosters the same size, this assumes {'; '.join(notes)}.")
    st.dataframe(comparison(nba, tracker, typical, planner, gives, gets), hide_index=True,
                 width="stretch", column_config={"Per game": number, "Season avg": number,
                                "Rest of season": st.column_config.NumberColumn(format="%.0f")})
    last = games["date"].max()
    st.caption(f"Through {last:%B} {last.day}. Per game is points per minute times expected minutes, "
               "which has been closer to the rest of the season than season average. Players who "
               "are out count from the day ESPN expects them back. Lineup points only count days a "
               "player would make the best lineup.")
