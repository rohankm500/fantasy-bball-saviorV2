"""Test the formula against games that already happened."""
from __future__ import annotations

import streamlit as st

from fantasy import backtest
from fantasy.projection import Settings

from . import shared


def render(data: shared.Data, settings: Settings) -> None:
    st.title("Test the formula")
    st.write("This replays the season one day at a time, using only games played before each day, "
             "and compares projections with what players scored. Move the sliders to test changes.")
    features = shared.replay(data.logs, data.loaded_at)
    if features.empty:
        st.warning("There aren't enough games played yet to test the formula.")
        return

    first, last = features["date"].min(), features["date"].max()
    c1, c2, c3 = st.columns([2, 2, 1])
    if first < last:
        start, end = c1.slider("Dates", first, last, (first, last), format="MMM D")
    else:
        start, end = first, last
    group = c2.segmented_control("Players", ["Likely free agents", "All rotation players"],
                                 default="Likely free agents", required=True,
                                 help="Likely free agents are rostered in under 50% of ESPN leagues today.")
    top_n = c3.number_input("Daily top picks", 1, 20, 5)

    if group == "Likely free agents":
        low = data.players.loc[data.players["rostered"] < shared.DEMO_ROSTERED_LIMIT, "id"]
        features = features[features["id"].isin(low)]
    results = backtest.evaluate(features[features["date"].between(start, end)], settings)
    if results.empty:
        st.warning("No games match. Try a wider date range.")
        return

    table = backtest.summary(results, top_n)
    simple, full = table.iloc[0], table.iloc[-1]
    a, b, c = st.columns(3)
    a.metric(f"Top {top_n} picks, points per game", f"{full['Top picks: actual']:.1f}",
             f"{full['Top picks: actual'] - simple['Top picks: actual']:+.1f} vs season average")
    b.metric("Average miss (lower is better)", f"{full['Average miss']:.2f}",
             f"{full['Average miss'] - simple['Average miss']:+.2f} vs season average",
             delta_color="inverse")
    c.metric("Projections tested", f"{len(results):,}")

    one = st.column_config.NumberColumn(format="%.1f")
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "Average miss": st.column_config.NumberColumn(
            format="%.2f", help="How far projections were from the actual score, in fantasy points."),
        "Bias": st.column_config.NumberColumn(
            format="%+.2f", help="Above zero means projections ran too high."),
        "Top picks: actual": one, "Top picks: projected": one})

    st.caption(
        "**Read this with care.** Single games are very random, so differences of a few hundredths "
        "in average miss mean little. Results are slightly generous: the replay knows who actually "
        "sat out, only counts players who played, and uses today's roster percentages. If you tune "
        "sliders on some dates, check them on others.")

    with st.expander("Every projection"):
        show = results[["date", "name", "gp", "season", "baseline", "projection", "actual", "tag"]]
        st.dataframe(show.sort_values(["date", "projection"], ascending=False).rename(columns={
            "date": "Date", "name": "Player", "gp": "Games before", "season": "Season avg",
            "baseline": "Baseline", "projection": "Projected", "actual": "Actual", "tag": "Form"}),
            hide_index=True, width="stretch",
            column_config={k: one for k in ("Season avg", "Baseline", "Projected", "Actual")})
