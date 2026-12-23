"""Runs the real page against the made-up season."""
from streamlit.testing.v1 import AppTest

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


def table(at):
    return at.dataframe[0].value


def test_demo_then_connect(fake):
    at = open_app()
    assert "Demo" in at.info[0].value
    assert table(at)["Projected"].is_monotonic_decreasing
    first = table(at).iloc[0]
    low, high = map(int, first["80% confidence interval"].split(" to "))
    assert low <= round(first["Projected"]) <= high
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


def test_sliders_change_pickups(fake):
    at = open_app()
    assert at.slider(key="f_season").disabled      # the learned formula is on by default
    learned = table(at)["Projected"].max()
    at.radio(key="f_mode").set_value("My own sliders").run()
    before = table(at)["Projected"].max()
    assert before != learned
    at.slider(key="f_season").set_value(0)
    at.slider(key="f_l15").set_value(0).run()
    assert not at.exception and table(at)["Projected"].max() != before


def test_espn_down(fake):
    fake.down = True
    assert "Couldn't reach ESPN" in open_app().error[0].value


def test_no_games_today(fake):
    for g in fake.games[-2:]:
        g["date"] += 86400_000
    assert "No NBA games" in open_app().warning[0].value
