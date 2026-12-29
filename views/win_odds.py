"""Win chances for this week's matchups, from playing out the rest of them thousands of times."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import streamlit as st

from fantasy.espn import EASTERN, League, Matchup, NbaData
from fantasy.injuries import chance
from fantasy.projection import Settings, upcoming
from fantasy.win_odds import GAME_LENGTH, RUNS, Game, chance_to_win, last_day, play_out

from .league import fits, remember, slots_left, tracker_now, typical_games


def simulate(nba: NbaData, tracker, league: League, settings: Settings, now: float,
             end: dt.date) -> tuple[dict[int, np.ndarray], dict[int, dict[dt.date, float]]]:
    """Every team's final score in every run, starting from what ESPN showed at `now`, and the
    average points each team adds on each day that still has games."""
    today = dt.datetime.fromtimestamp(now, EASTERN).date()
    s = nba.schedule
    games = s[(s["start"] > now - GAME_LENGTH) & (s["date"] <= end)]
    days: dict[dt.date, dict[int, Game]] = {}
    live: dict[int, Game] = {}
    live_date = games.loc[games["start"] <= now, "date"].max()   # only used if one is under way
    if not games.empty:
        f = upcoming(tracker, nba.players, games, settings, today)
        guess = ({(p, d): x for p, d, x in zip(f["id"], f["date"], f["projection"])}
                 if not f.empty else {})
        usual = typical_games(nba, tracker)   # for anyone who has hardly played this season
        rostered = {x.id for t in league.teams.values() for x in t.spots}
        players = nba.players[nba.players["id"].isin(rostered)].to_dict("records")
        for g in games.itertuples():
            left = min(1.0, 1 - (now - g.start) / GAME_LENGTH)
            for p in players:
                if p["team"] not in (g.home, g.away):
                    continue
                plays = chance(p["injury"], p["word"], p["returns"], g.date, today)
                points = guess.get((p["id"], g.date), usual.get(p["id"], 0.0))
                if plays and points > 0:
                    if g.start <= now:
                        live[p["id"]] = Game(points, left=left)
                    else:
                        days.setdefault(g.date, {})[p["id"]] = Game(points, plays)
    can_play, rng, totals = fits(nba), np.random.default_rng(1), {}
    daily: dict[int, dict[dt.date, float]] = {}
    for m in league.matchups:
        for team_id, score in zip(m.teams, m.scores):
            team = league.teams[team_id]
            starting = {x.id: live[x.id] for x in team.active
                        if x.slot in league.starters and x.id in live}
            by_day: dict[dt.date | None, float] = {}
            totals[team_id] = play_out(
                score, [x.id for x in team.active], days, can_play, league.starters, rng,
                slots_on={today: slots_left(nba, league, team, today, now)}, playing=starting,
                by_day=by_day)
            under_way = by_day.pop(None)
            daily[team_id] = {d: by_day.get(d, 0.0) + (under_way if d == live_date else 0.0)
                              for d in sorted(set(games["date"]))}
    return totals, daily


def percent(x: float) -> str:
    """Never quite 0% or 100% while there's still a chance."""
    return "Over 99%" if .995 <= x < 1 else "Under 1%" if 0 < x < .005 else f"{x:.0%}"


def score(points: float) -> str:
    return f"{points:,.1f}".removesuffix(".0")


def show_mine(m: Matchup, team_id: int, league: League, totals: dict[int, np.ndarray]) -> None:
    if len(m.teams) == 1:
        st.write("You have this week off, so there's no matchup to simulate.")
        return
    me = m.teams.index(team_id)
    other = m.teams[1 - me]
    win = chance_to_win(totals[team_id], totals[other])
    st.progress(win, text=f"**{percent(win)} chance you beat {league.teams[other].name}**")
    for column, side, name in zip(st.columns(2), (me, 1 - me),
                                  ("You", league.teams[other].name)):
        final = totals[m.teams[side]]
        low, high = np.percentile(final, [10, 90])
        with column.container(border=True):
            st.markdown(f"**{name}**")
            a, b = st.columns(2)
            a.metric("Score now", score(m.scores[side]))
            b.metric("Projected final", f"{final.mean():,.0f}")
            st.caption(f"Most likely between {low:,.0f} and {high:,.0f}")


def show_days(m: Matchup, team_id: int, league: League,
              daily: dict[int, dict[dt.date, float]], today: dt.date) -> None:
    """What each side should score on each day that still has games."""
    if len(m.teams) == 1 or not daily[team_id]:
        return
    other = m.teams[1 - m.teams.index(team_id)]
    st.markdown("**Projected points per day**")
    st.dataframe(pd.DataFrame([{
        "Day": f"{d:%a} {d.month}/{d.day}" + (" (what's left)" if d <= today else ""),
        "You": mine, league.teams[other].name: daily[other][d],
        "Difference": mine - daily[other][d],
    } for d, mine in daily[team_id].items()]), hide_index=True, width="stretch", column_config={
        "You": st.column_config.NumberColumn(format="%.1f"),
        league.teams[other].name: st.column_config.NumberColumn(format="%.1f"),
        "Difference": st.column_config.NumberColumn(format="%+.1f")})
    st.caption("Add these to the score now and you get the projected final.")


def show_league(matchups: list[Matchup], league: League, totals: dict[int, np.ndarray]) -> None:
    rows, off = [], []
    for m in matchups:
        if len(m.teams) == 1:
            off.append(league.teams[m.teams[0]].name)
            continue
        win = chance_to_win(*(totals[t] for t in m.teams))
        order = (0, 1) if win >= .5 else (1, 0)
        names = [league.teams[m.teams[i]].name for i in order]
        rows.append((max(win, 1 - win), {
            "Favorite": names[0], "Win chance": percent(max(win, 1 - win)), "Underdog": names[1],
            "Their chance": percent(min(win, 1 - win)),
            "Score now": " to ".join(score(m.scores[i]) for i in order),
            "Projected final": " to ".join(f"{totals[m.teams[i]].mean():,.0f}" for i in order)}))
    if rows:
        rows.sort(key=lambda r: -r[0])
        st.dataframe(pd.DataFrame([r for _, r in rows]), hide_index=True, width="stretch")
    if off:
        st.caption(f"Off this week: {', '.join(off)}.")


def render(nba: NbaData, logs: pd.DataFrame, last_season: dict, league: League | None,
           team_id: int | None, version: tuple, settings: Settings) -> None:
    st.subheader("Win chances", anchor=False)
    if league is None:
        st.info("Connect your league in the sidebar to see who's likely to win each matchup.")
        st.divider()
        return
    if not league.matchups or league.matchup_began is None:
        st.write("ESPN isn't showing any matchups for your league right now.")
        st.divider()
        return
    now = st.session_state.league_loaded
    _, end = last_day(nba.schedule, league.matchup_began, league.matchup_weeks)
    period, tracker = tracker_now(nba, logs, last_season, version)
    with st.spinner("Playing out every matchup…"):
        totals, daily = remember("win_odds_by_day", (*version, period, now, end, settings),
                                 lambda: simulate(nba, tracker, league, settings, now, end))
    mine = next((m for m in league.matchups if team_id in m.teams), None)
    if mine:
        show_mine(mine, team_id, league, totals)
        show_days(mine, team_id, league, daily, dt.datetime.fromtimestamp(now, EASTERN).date())
    else:
        st.info("Pick your team in the sidebar to see your own matchup up close.")
    others = [m for m in league.matchups if m is not mine]
    if others:
        st.markdown("**Rest of the league**" if mine else "**Every matchup**")
        show_league(others, league, totals)
    at = dt.datetime.fromtimestamp(now, EASTERN)
    st.caption(
        f"From {RUNS:,} simulations of every game left through {end:%A, %B} {end.day}, using "
        f"scores from {at.strftime('%I:%M %p').lstrip('0')} ET. Press **Refresh data** for newer "
        "ones. It assumes every team keeps its roster and starts its best players each day, so a "
        "pickup by either side changes the odds.")
    st.divider()
