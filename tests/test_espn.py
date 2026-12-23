import pytest

from fantasy import espn

from .fake_espn import COOKIES, DAYS


def test_reads_the_season(fake, monkeypatch):
    monkeypatch.setattr(espn, "PAGE_SIZE", 10)   # so it has to read several pages
    now = fake.games[2 * DAYS]["date"] / 1000 + 60     # today's games have only just started
    nba = espn.fetch_nba(fake.season, now)
    assert len(nba.players) == 36
    assert nba.logs["period"].max() == DAYS      # so they are left out
    assert len(nba.logs) == len(nba.stats) == 36 * DAYS


def test_scoring_uses_league_rules(fake):
    nba = espn.fetch_nba(fake.season)
    logs = espn.score(nba, {"0": 2.0, "999": 50})
    assert (logs["fp"] == logs["pts"] * 2).all()


def test_last_season_rates(fake):
    nba = espn.fetch_nba(fake.season)
    last = espn.last_season(nba, {"0": 2.0})
    assert len(last.rates) == 32 and 108 not in last.rates   # no rookies
    assert last.rates[101] == pytest.approx(1.0) == last.typical


def test_league_keeps_only_available_players(fake):
    league = espn.fetch_league(fake.season, espn.Login.from_input("111"))
    assert league.name == "League 111" and len(league.status) == 24 and 100 not in league.status


@pytest.mark.parametrize("league,cookies,words", [
    ("222", ("", ""), "private"), ("222", ("old", "{OLD}"), "expired"),
    ("999", ("", ""), "can't find"), ("999999999999", ("", ""), "can't find"),
    ("333", ("", ""), "category")])
def test_clear_league_errors(fake, league, cookies, words):
    with pytest.raises(espn.EspnError, match=words):
        espn.fetch_league(fake.season, espn.Login.from_input(league, *cookies))


@pytest.mark.parametrize("bad", [("12/../34",), ("abc",), ("",), ("1", "only-one"),
                                 ("1", "a b", "{x}"), ("1", "a;b", "{x}"), ("1", "a\nb", "{x}")])
def test_bad_input_never_reaches_espn(fake, bad):
    with pytest.raises(espn.EspnError):
        espn.Login.from_input(*bad)


def test_espn_down(fake):
    fake.down = True
    with pytest.raises(espn.EspnError, match="reach ESPN"):
        espn.fetch_nba(fake.season)


def test_cookies_stay_hidden(fake):
    login = espn.Login.from_input("222", COOKIES["espn_s2"], "SECRET-SWID")
    assert "secret" not in repr(login).lower()
    espn.fetch_league(fake.season, login)
    sent = [c for c in fake.calls if c["cookies"]]
    assert sent and not any(c["redirects"] for c in sent)
    assert all(c["url"].startswith("https://lm-api-reads.fantasy.espn.com/") for c in sent)
