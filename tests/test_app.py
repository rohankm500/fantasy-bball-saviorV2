"""Runs the real page against the made-up season."""
import datetime as dt
import json

import pandas as pd
from streamlit.testing.v1 import AppTest

from fantasy import espn

from .fake_espn import COOKIES


def open_app(**query):
    at = AppTest.from_file("../app.py", default_timeout=60)
    at.query_params.update(query)
    at.run()
    assert not at.exception
    return at


def press(at, label):
    return next(b for b in at.button if b.label == label)


def connect(at, league, s2="", swid=""):
    at.text_input(key="league_id").input(league)
    at.text_input(key="espn_s2").input(s2)
    at.text_input(key="swid").input(swid)
    press(at, "Connect").click().run()
    assert not at.exception
    return at


def tables(at):
    """Every table with players in it, the way someone reading the page sees it. Numbers stay
    numbers, and photos are left out."""
    found = []
    for e in at.main.get("bidi_component"):
        data = json.loads(e.proto.json)
        if "columns" not in data:       # the hover card
            continue
        read = lambda c: ("".join(p if isinstance(p, str) else p[1] for p in c["parts"])  # noqa: E731
                          if "parts" in c else c.get("value", c["text"]))
        found.append(pd.DataFrame([[read(c) for c in row] for row in data["rows"]],
                                  columns=[c["name"] for c in data["columns"]]))
    return found


def table(at):
    return tables(at)[0]


def test_demo_then_connect(fake):
    at = open_app()
    assert "Demo" in at.info[0].value
    assert table(at)["Projected"].is_monotonic_decreasing
    connect(at, "111")
    assert not at.info and at.sidebar.subheader[0].value == "League 111"
    assert len(table(at)) == 24
    assert at.query_params["league"] in ("111", ["111"])
    assert table(at)["Why"].str.contains("Player 100 out").any()


def test_bookmark_and_errors(fake):
    assert open_app(league="111").sidebar.subheader[0].value == "League 111"
    at = open_app(league="222")
    assert "private" in at.error[0].value and "Demo" in at.info[0].value
    assert "can't find" in connect(open_app(), "999").error[0].value


def test_visitors_never_see_each_others_league(fake):
    owner = connect(open_app(), "222", COOKIES["espn_s2"], COOKIES["SWID"])
    assert list(table(owner)["Player"]) == ["Player 205"]
    assert "secret" not in str(dict(owner.query_params)).lower()
    stranger = open_app(league="222")   # same link, no cookies
    assert "private" in stranger.error[0].value
    assert "league" not in stranger.session_state and "login" not in stranger.session_state
    assert "Demo" in stranger.info[0].value
    owner.run()
    assert list(table(owner)["Player"]) == ["Player 205"]


def test_disconnect_forgets_everything(fake):
    at = connect(open_app(), "222", COOKIES["espn_s2"], COOKIES["SWID"])
    press(at, "Use a different league").click().run()
    assert not at.exception and "login" not in at.session_state
    assert not at.text_input(key="espn_s2").value and "Demo" in at.info[0].value


def test_always_uses_the_learned_formula(fake):
    at = open_app()
    assert [t.label for t in at.tabs] == ["Daily pickups", "Rest of matchup", "My team", "Trades"]
    assert not at.slider and not at.radio


def open_matchup(fake, league="111"):
    """Moves today's games to tomorrow and the day after, so there are always some left."""
    today = dt.datetime.now(espn.EASTERN).date()
    extra = [g | {"id": g["id"] + 500, "scoringPeriodId": g["scoringPeriodId"] + 2,
                  "date": g["date"] + 2 * 86400_000} for g in fake.games[-1:]]
    for g in fake.games[-2:]:
        g["date"] += 86400_000
        g["scoringPeriodId"] += 1
    fake.games += extra
    at = open_app(league=league)
    at.session_state["tab"] = "Rest of matchup"
    at.run()
    at.date_input(key=f"matchup_end_{today}").set_value(today + dt.timedelta(days=2)).run()
    assert not at.exception
    return at


def test_rest_of_matchup(fake):
    at = open_matchup(fake)
    f = next(d for d in tables(at) if "Matchup total" in d)
    assert f["Matchup total"].is_monotonic_decreasing and len(f) == 24
    assert set(f["Games left"]) == {1, 2}            # two teams play twice
    assert (f["Schedule"].str.count(",") + 1 == f["Games left"]).all()
    assert (abs(f["Per game"] * f["Games left"] - f["Matchup total"]) < 1e-6).all()
    assert "Player 100" not in set(f["Player"])      # out
    today = dt.datetime.now(espn.EASTERN).date()
    end = at.date_input(key=f"matchup_end_{today}")
    end.set_value(today + dt.timedelta(days=8)).run()
    f = next(d for d in tables(at) if "Matchup total" in d)
    assert f["Schedule"].str.contains("/").all()     # dates, once it's over a week
    end.set_value(today).run()
    assert not at.exception and any("No NBA games are left" in w.value for w in at.warning)


def test_win_chances(fake):
    at = open_matchup(fake)
    assert any("Pick your team" in i.value for i in at.info)
    table = next(d.value for d in at.dataframe if "Favorite" in d.value)
    assert len(table) == 1 and set(table.iloc[0][["Favorite", "Underdog"]]) == {"Squad 1", "Squad 2"}
    at.selectbox(key="team").select(1).run()
    assert not at.exception
    assert not any("Favorite" in d.value for d in at.dataframe)      # that was the only matchup
    scores = [m.value for m in at.metric if m.label == "Score now"]
    assert scores == ["105", "95"]                                   # the live ones
    finals = [m.value for m in at.metric if m.label == "Projected final"]
    assert all(float(f.replace(",", "")) > float(s) for f, s in zip(finals, scores))
    days = next(d.value for d in at.dataframe if "Difference" in d.value)
    assert list(days.columns) == ["Day", "You", "Squad 2", "Difference"] and len(days) >= 1
    for name, now, final in zip(("You", "Squad 2"), scores, finals):
        assert abs(float(now) + days[name].sum() - float(final.replace(",", ""))) <= .51
    assert any("10,000 simulations" in c.value for c in at.caption)


def test_league_still_loads_without_scores(fake, monkeypatch):
    real = fake.get

    def get(url, params, **more):
        if params["view"] == "mMatchupScore":
            raise espn.requests.ConnectionError("down")
        return real(url, params=params, **more)
    monkeypatch.setattr(espn.requests, "get", get)
    at = open_matchup(fake)
    assert at.sidebar.subheader[0].value == "League 111"
    assert any("isn't showing any matchups" in m.value for m in at.markdown)


def click_name(at, key, row):
    """What clicking a player's name does. The test tool can't click inside a table."""
    at.session_state["clicked"] = (key, row)
    at.run()
    assert not at.exception
    return [m.value for m in at.markdown]


def test_player_popup(fake):
    today = dt.datetime.now(espn.EASTERN).date()
    at = open_app(league="111")
    streak = lambda text: any(m.endswith(" streak") for m in text)
    assert not streak([m.value for m in at.markdown])        # nothing until a name is clicked
    text = click_name(at, f"table_{today}_", 1)
    assert streak(text) and any("Last 7 games" in m for m in text)
    at.run()
    assert not streak([m.value for m in at.markdown])        # and it doesn't come back by itself


def test_player_cards(fake):
    at = open_app(league="111")
    cards = next(d for e in at.main.get("bidi_component")
                 if "players" in (d := json.loads(e.proto.json)))
    shown = {p["name"]: dict(zip(cards["labels"], p["stats"])) for _, p in cards["players"]}
    assert set(table(at)["Player"]) < set(shown)
    season = espn.current_season(dt.datetime.now(espn.EASTERN).date())
    assert list(shown["Player 205"]) == ["POS RANK", "Avg fpts", "Min", f"{season} fpts", "% rost"]
    f = table(at).set_index("Player")
    # Not exactly the same, because the card also counts games that finished today.
    assert abs(float(shown["Player 205"]["Avg fpts"]) - f["Season avg"]["Player 205"]) < 1


def test_matchup_popup(fake):
    at = open_matchup(fake)
    end = dt.datetime.now(espn.EASTERN).date() + dt.timedelta(days=2)
    assert any(m.endswith(" streak") for m in click_name(at, f"matchup_{end}_", 0))
    assert len(at.table[0].value) == 2                       # one line per game
    assert not any("This assumes injuries" in c.value for c in at.caption)


def test_espn_down(fake):
    fake.down = True
    assert "Couldn't reach ESPN" in open_app().error[0].value


def test_no_games_today(fake):
    for g in fake.games[-2:]:
        g["date"] += 86400_000
    assert "No NBA games" in open_app().warning[0].value


def test_picking_a_team(fake):
    at = open_app(league="111", team="1")
    assert at.selectbox(key="team").value == 1 and at.query_params["team"] in ("1", ["1"])
    assert "Adds to your lineup" not in table(open_app(league="111"))
    assert open_app(league="111", team="99").selectbox(key="team").value is None
    assert open_app(league="111", team="x").selectbox(key="team").value is None
    press(at, "Use a different league").click().run()
    assert "team" not in at.session_state and "team" not in at.query_params


def open_tab(at, name):
    at.session_state["tab"] = name
    at.run()
    assert not at.exception
    return at


def test_my_team(fake):
    assert any("pick your team" in i.value for i in open_tab(open_matchup(fake), "My team").info)
    at = open_app(league="111", team="1")
    today = dt.datetime.now(espn.EASTERN).date()
    open_tab(at, "My team")
    at.date_input(key=f"team_end_{today}").set_value(today + dt.timedelta(days=2)).run()
    assert not at.exception
    names = at.multiselect(key="keep_1").options
    assert "Player 200" not in names and "Player 100" not in names   # undroppable, and on IR
    at.multiselect(key="keep_1").set_value([]).run()
    assert not at.exception
    moves = next(d for d in tables(at) if "Drop" in d)
    assert (moves["Points gained"] >= 1).all()
    assert not {"Player 100", "Player 200"} & set(moves["Drop"])
    lineup = next(d for d in tables(at) if "Slot" in d)
    assert (lineup["Slot"] != "Bench").sum() <= 4


def test_trades(fake):
    at = open_tab(open_matchup(fake), "Trades")                      # no team picked
    at.multiselect(key="give_any").set_value([101])
    at.multiselect(key="get_any").set_value([300]).run()
    assert not at.exception
    f = next(d for d in tables(at) if "Side" in d)
    assert list(f["Player"]) == ["Player 101", "Player 300"]
    assert f["Per game"][1] > f["Per game"][0] > 0
    at = open_tab(open_app(league="111", team="1"), "Trades")
    at.multiselect(key="give_1").set_value([102, 202])
    at.multiselect(key="get_2").set_value([300]).run()
    assert not at.exception
    text = [m.value for m in at.markdown]
    # Two good players for one: fewer points in all, and only one small forward to start.
    assert any(t.startswith("**You:** worse") for t in text)
    assert any(t.startswith("**Squad 2:**") for t in text)
    assert any("Squad 2 would drop" in c.value for c in at.caption)
    assert any(t.startswith("**Trade value:** you give") for t in text)
    f = next(d for d in tables(at) if "Side" in d)
    assert list(f["Side"]) == ["You give", "You give", "You get"] and "Trade value" in f
    assert (f["Total so far"] > f["Season avg"]).all()
    for title in ("Total points so far", "Rest of season"):
        assert any(t.startswith(f"**{title}:** you give") for t in text)
    assert any(t.startswith("**Players out:** 1 for you, 0 for Squad 2") for t in text)


def test_trade_ideas(fake):
    at = open_matchup(fake)
    at = open_app(league="111", team="1")
    open_tab(at, "Trades")
    assert any("Get" in m.value or "No big hole" in m.value for m in at.markdown)
    assert not any("Check:" in b.label for b in at.button)       # nothing until it's asked for
    press(at, "Find trades").click().run()
    assert not at.exception
    said = [m.value for m in at.markdown]
    offers = [t for t in tables(at) if "For them" in t]
    if offers:
        assert any("needs:**" in m and "start them" in m for m in said)
        assert any("Helps both teams" in m for m in said) and any("small wins" in m for m in said)
    for t in offers:
        assert t["Will they accept?"].isin(["Likely yes", "Maybe", "Long shot"]).all()
        assert not t["For you"].str.startswith("-").any()
        assert t["Total points so far"].str.contains(" for ").all()
    checks = [b for b in at.button if b.label.startswith("Check:")]
    if checks:                                                   # loads the offer below
        checks[0].click().run()
        assert not at.exception
        assert at.multiselect(key="give_1").value and at.multiselect(key="get_2").value
        assert any(m.value.startswith("**You:**") for m in at.markdown)
    else:
        assert any("No trade here" in m.value for m in at.markdown)


def test_buy_low_and_sell_high():
    from types import SimpleNamespace

    from fantasy.projection import Tracker
    from views.trades import BUY_LOW, SELL_HIGH, label_players
    t = Tracker({5: (70, 2000, 2800.0)})
    for pid, last in ((1, 45.0), (2, 15.0), (3, 45.0), (4, 30.0)):
        t.team[pid] = 1
        t.games[pid] = [{"fp": 30.0, "min": 30.0}] * 14 + [{"fp": last, "min": 30.0}] * 7
    nba = SimpleNamespace(players=pd.DataFrame(
        {"id": range(1, 8), "returns": [None] * 4 + [dt.date(2027, 1, 9)] + [None] * 2}))
    looks = {1: 35.0, 2: 25.0, 3: 35.0, 4: 30.0, 5: 30.0, 6: 5.0, 7: 5.0}
    rosters = {1: {1, 2}, 2: {3, 4, 5, 6, 7}}
    sell, buy = label_players(nba, t, looks, rosters, {1: set(), 2: {5, 6, 7}})
    assert set(sell) == {1, 3} and sell[1].name == SELL_HIGH and "45 a game" in sell[1].why
    assert set(buy) == {2, 5} and buy[5].name == BUY_LOW                 # 40 a game last season
    assert "3 players out" in buy[5].why and "1/9" in buy[5].why
    _, buy = label_players(nba, t, looks, rosters, {1: set(), 2: {5}})   # one injury isn't many
    assert set(buy) == {2}


def test_players_you_want_to_trade(fake):
    open_matchup(fake)
    at = open_tab(open_app(league="111", team="1"), "Trades")
    at.multiselect(key="offering_1").set_value([102]).run()
    press(at, "Find trades").click().run()
    assert not at.exception
    offers = [t for t in tables(at) if "You give (value)" in t]
    assert all(t["You give (value)"].str.contains("Player 102").all() for t in offers)
    said = [m.value for m in at.markdown]
    assert any(("Best returns for Player 102" if offers else "No trade with Player 102") in m
               for m in said)
    at.multiselect(key="untouchable_1").set_value([102]).run()
    assert not at.exception and any("both lists" in w.value for w in at.warning)


def test_players_you_want(fake):
    open_matchup(fake)
    at = open_tab(open_app(league="111", team="1"), "Trades")
    box = at.multiselect(key="wanting_1_None")
    assert "Player 300 (Squad 2)" in box.options and not any("Player 101" in o for o in box.options)
    box.set_value([300]).run()
    press(at, "Find trades").click().run()
    assert not at.exception
    offers = [t for t in tables(at) if "You get (value)" in t]
    assert all(t["You get (value)"].str.contains("Player 300").all() for t in offers)
    said = [m.value for m in at.markdown] + [w.value for w in at.warning]
    assert any("Player 300" in m and ("Best deals to get" in m or "No realistic deal" in m) if offers
               else "couldn't find a deal for Player 300" in m for m in said)


def test_day_to_day_lowers_the_projection(fake):
    before = table(open_app(league="111")).set_index("Player")["Projected"]["Player 205"]
    fake.injure(205, "DAY_TO_DAY", "Listed as questionable.")
    f = table(refreshed(fake)).set_index("Player").loc["Player 205"]
    assert abs(f["Projected"] - before / 2) < .01 and "Questionable (50% to play)" in f["Heads up"]


def refreshed(fake):
    import streamlit as st
    st.cache_resource.clear()
    return open_app(league="111")


def test_plan_your_pickups(fake):
    at = open_matchup(fake)
    assert any("day-by-day plan" in i.value for i in at.info)       # no team picked yet
    today = dt.datetime.now(espn.EASTERN).date()
    at = open_tab(open_app(league="111", team="1"), "Rest of matchup")
    end = today + dt.timedelta(days=2)
    at.date_input(key=f"matchup_end_{today}").set_value(end).run()
    assert not at.exception
    key = f"adds_left_1_{today}_{end}"
    # One add a day since Monday, minus the two ESPN counted this matchup.
    assert at.number_input(key=key).value == max(today.weekday() + 3 - 2, 0)
    at.multiselect(key="plan_keep_1").set_value([])
    at.number_input(key=key).set_value(2).run()
    assert not at.exception
    plan = next(d for d in tables(at) if "Games you get" in d)
    assert 1 <= len(plan) <= 2 and (plan["Points gained"].sum() > 0)
    assert not {"Player 100", "Player 200"} & set(plan["Drop"])     # on IR, and undroppable
    assert plan["Games you get"].str.len().min() > 0
    at.number_input(key=key).set_value(0).run()
    assert not at.exception and any("no adds left" in m.value for m in at.markdown)
    at.date_input(key=f"matchup_end_{today}").set_value(today).run()
    box = [c for c in at.checkbox if c.key == f"plan_today_{today}"]
    if box:     # there are still games today
        box[0].set_value(False).run()
        assert not at.exception and any("Only today's games" in m.value for m in at.markdown)
    at.date_input(key=f"matchup_end_{today}").set_value(end).run()
    at.selectbox(key="plan_for").set_value("Next matchup").run()
    assert not at.exception and any("No games are left" in m.value for m in at.markdown)


def test_try_your_own_picks(fake):
    open_matchup(fake)
    today = dt.datetime.now(espn.EASTERN).date()
    end = today + dt.timedelta(days=2)
    at = open_tab(open_app(league="111", team="1"), "Rest of matchup")
    at.date_input(key=f"matchup_end_{today}").set_value(end).run()
    at.multiselect(key="plan_keep_1").set_value([])
    at.number_input(key=f"adds_left_1_{today}_{end}").set_value(2).run()
    metric = lambda name: next(m for m in at.metric if m.label == name)     # noqa: E731
    picks = lambda: next(m for m in at.multiselect      # noqa: E731
                         if m.label == "Players to add that day")
    assert abs(float(metric("With your picks").delta)) < .05        # the suggestion, until changed

    worst = [p for p in (108, 208, 308, 408) if p not in picks().value][0]
    picks().set_value([worst]).run()
    assert not at.exception and float(metric("With your picks").delta) <= 0
    plan = [d for d in tables(at) if "Games you get" in d][-1]
    assert f"Player {worst} (your pick)" in set(plan["Add"])
    drop = next(b for b in at.selectbox if b.label == f"Drop for Player {worst}")
    drop.set_value(101).run()
    plan = [d for d in tables(at) if "Games you get" in d][-1].set_index("Add")
    assert not at.exception and plan.loc[f"Player {worst} (your pick)", "Drop"] == "Player 101"

    picks().set_value([worst, 107]).run()
    for b in [b for b in at.selectbox if b.label.startswith("Drop for")]:
        b.set_value(101)
    at.run()
    assert not at.exception and any("same roster spot" in e.value for e in at.error)
    picks().set_value([]).run()
    assert not at.exception
    # Then fewer adds left than picks
    picks().set_value([worst, 107]).run()
    at.number_input(key=f"adds_left_1_{today}_{end}").set_value(1).run()
    assert not at.exception
    at.number_input(key=f"adds_left_1_{today}_{end}").set_value(0).run()
    assert not at.exception and not any(m.label == "With your picks" for m in at.metric)


def test_warns_about_players_with_no_spot(fake, monkeypatch):
    open_matchup(fake)
    today = dt.datetime.now(espn.EASTERN).date()
    one_spot = espn.League.starters.fget
    monkeypatch.setattr(espn.League, "starters",
                        property(lambda self: {11: one_spot(self)[11]}))
    at = open_tab(open_app(league="111", team="1"), "Rest of matchup")
    end = today + dt.timedelta(days=2)
    at.date_input(key=f"matchup_end_{today}").set_value(end).run()
    at.number_input(key=f"adds_left_1_{today}_{end}").set_value(0).run()    # even with none left
    assert not at.exception
    assert any("No lineup spot" in w.value and "Player 10" in w.value for w in at.warning)


def test_your_players_and_holding(fake):
    open_matchup(fake)      # adds games still to come
    at = open_tab(open_app(league="111", team="1"), "My team")
    players = next(d for d in tables(at) if "Trade value" in d)
    assert {"Player 100", "Player 101", "Player 200"} <= set(players["Player"])     # IR too
    assert players["Outlook"].str.contains("Keep|Close call|Could upgrade").all()
    assert players["Trade value"].is_monotonic_decreasing
    values = dict(zip(players["Player"], players["Trade value"]))

    today = dt.datetime.now(espn.EASTERN).date()
    at.date_input(key=f"team_end_{today}").set_value(today + dt.timedelta(days=2)).run()
    at.multiselect(key="holding_1").set_value([101, 102]).run()
    assert not at.exception and at.query_params["hold"] in ("101-102", ["101-102"])
    never = next(m for m in at.multiselect if m.key.startswith("keep_1"))
    assert not {"Player 101", "Player 102"} & set(never.options)
    players = next(d for d in tables(at) if "Trade value" in d)
    assert players["Outlook"].str.contains("📌").sum() == 2

    open_tab(at, "Rest of matchup")
    never = [m for m in at.multiselect if m.key.startswith("plan_keep_1")]
    assert all(not {"Player 101", "Player 102"} & set(m.options) for m in never)
    open_tab(at, "Trades")
    wont = next(m for m in at.multiselect if m.key.startswith("untouchable_1"))
    assert not {"Player 101", "Player 102"} & set(wont.options)
    at.multiselect(key="give_1").set_value([101])
    at.multiselect(key="get_2").set_value([300]).run()
    f = next(d for d in tables(at) if "Side" in d)
    assert f["Trade value"][0] == values["Player 101"]      # the same number on both tabs
    open_tab(at, "My team")
    assert set(at.multiselect(key="holding_1").value) == {101, 102}

    again = open_tab(open_app(league="111", team="1", hold="102-x-"), "My team")   # a bookmark
    assert again.multiselect(key="holding_1").value == [102]
