"""The daily guesses: saved before games, frozen once they start, checked afterward."""
import pandas as pd
import pytest

from fantasy import espn, record

DAY = 86400


def at(fake, now):
    return espn.fetch_nba(fake.season, now), now


@pytest.fixture
def noon(fake):
    """When today's games start."""
    return fake.games[-1]["date"] / 1000


def test_guess_then_check(fake, noon, tmp_path):
    fake.injure(205, "DAY_TO_DAY", "He is questionable.")
    n = record.save_guesses(*at(fake, noon - 3600), tmp_path)
    file, = (tmp_path / "guesses").glob("*.csv")
    g = pd.read_csv(file).set_index("id")
    assert n == len(g) > 20 and 100 not in g.index                 # out, so no guess
    assert (g.loc[205, "news"], g.loc[205, "chance"]) == ("questionable", .5)
    assert record.save_results(*at(fake, noon + 3600), tmp_path) == []   # not over yet

    for p in fake.players:      # one player ends up sitting out
        if p["id"] == 205:
            p["player"]["stats"].pop()
    nba, later = at(fake, noon + DAY)
    assert record.save_results(nba, later, tmp_path) == [file.stem]
    r = pd.read_csv(tmp_path / "results" / file.name).set_index("id")
    assert r.loc[205, "played"] == 0 == r.loc[205, "points"] and r["played"].sum() == n - 1
    real = espn.score(nba, espn.DEFAULT_SCORING).query("id == 206").iloc[-1]
    assert r.loc[206, "points"] == pytest.approx(real["fp"], abs=.01)
    assert record.save_results(nba, later, tmp_path) == []         # only once

    record.write_scoreboard(tmp_path)
    text = (tmp_path / "scoreboard.md").read_text()
    assert "**1 day**" in text and "questionable" in text and "nan" not in text


def test_a_guess_never_changes_after_the_game_starts(fake, noon, tmp_path):
    early, late = fake.games[-2:]
    late["date"] += 3600_000 * 4
    record.save_guesses(*at(fake, noon - 3600), tmp_path)
    file, = (tmp_path / "guesses").glob("*.csv")
    before = pd.read_csv(file)
    record.save_guesses(*at(fake, noon + 3600), tmp_path)
    after = pd.read_csv(file)
    assert len(after) == len(before)
    changed = after.merge(before, on=["gid", "id"])
    moved = changed["saved_at_x"] != changed["saved_at_y"]
    assert set(changed.loc[moved, "gid"]) == {late["id"]}
    assert set(changed.loc[~moved, "gid"]) == {early["id"]}


def test_nothing_is_saved_without_games(fake, noon, tmp_path):
    assert record.save_guesses(*at(fake, noon + 1), tmp_path) == 0
    record.write_scoreboard(tmp_path)
    assert "No finished days yet" in (tmp_path / "scoreboard.md").read_text()
