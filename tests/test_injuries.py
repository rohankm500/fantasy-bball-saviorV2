import datetime as dt

import pytest

from fantasy import espn
from fantasy.injuries import DAY_TO_DAY, JUST_BACK, chance, news_word

TODAY = dt.date(2026, 1, 10)


def on(days, status="DAY_TO_DAY", word="", back=None):
    returns = None if back is None else TODAY + dt.timedelta(back)
    return chance(status, word, returns, TODAY + dt.timedelta(days), TODAY)


def test_news_words():
    assert news_word("Upgraded from doubtful to questionable for Friday.") == "questionable"
    assert news_word("Ruled out for Friday.") == "" == news_word(None)


def test_healthy_and_day_to_day():
    assert on(0, "ACTIVE") == 1
    assert on(0) == DAY_TO_DAY and on(0, word="probable") == .9 and on(0, word="doubtful") == .15
    assert on(0, back=1) == 0                              # already ruled out today
    assert on(1, back=1) == DAY_TO_DAY
    assert on(0) < on(4) < on(10) == 1                     # more likely to be back later


def test_out_players_come_back_when_espn_expects():
    assert on(0, "OUT") == on(30, "OUT") == 0              # no return date
    assert on(4, "OUT", back=5) == 0 and on(5, "OUT", back=5) == JUST_BACK
    assert on(20, "OUT", back=5) == 1
    assert on(0, "OUT", back=-2) == 0                      # an old guess that was wrong


def test_reads_injury_news(fake):
    fake.injure(205, "DAY_TO_DAY", "Upgraded to probable for today.", TODAY)
    p = espn.fetch_nba(fake.season).players.set_index("id")
    assert p.loc[205, "word"] == "probable" and p.loc[205, "returns"] == TODAY
    assert p.loc[206, "word"] == "" and p.loc[206, "returns"] is None


@pytest.mark.parametrize("bad", [[None], [{"athlete": {}}], "nonsense"])
def test_bad_injury_news_never_breaks_the_app(fake, bad):
    fake.injuries = bad
    assert len(espn.fetch_nba(fake.season).players) == 36
