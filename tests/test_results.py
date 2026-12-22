import io

import pandas as pd
import pytest

from fantasy import backtest, espn, results
from fantasy.projection import Settings, project

from .fake_espn import DAYS
from .test_app import connect, open_app, table


@pytest.fixture
def nba(fake):
    return espn.fetch_nba(fake.season)


def saved(day, scoring=espn.DEFAULT_SCORING):
    f = pd.DataFrame({"id": [100, 101, 205], "name": ["A", "B", "C"], "team": [1, 1, 2],
                      "projection": [30.0, 20.0, 10.0]})
    return results.to_csv(f, day, "Jan 01, 05:00 PM ET", scoring)


def test_saved_file_is_scored_with_its_own_rules(nba):
    day = nba.logs["date"].max()
    f, when, _, scoring = results.from_csv(io.BytesIO(saved(day, {"0": 3.0})))
    assert when == day and scoring == {"0": 3.0}
    logs = espn.score(nba, scoring)
    out = results.compare(f, logs, nba.schedule, day, nba.loaded_at).set_index("id")
    pts = nba.logs[nba.logs["date"] == day].set_index("id")["pts"]
    assert out.loc[101, "actual"] == 3 * pts[101]
    assert out.loc[101, "difference"] == 3 * pts[101] - 20


def test_notes_say_why_there_is_no_score(nba):
    day = nba.logs["date"].max()
    f, *_ = results.from_csv(io.BytesIO(saved(day)))
    logs = espn.score(nba, espn.DEFAULT_SCORING)
    empty = logs[logs["id"] != 100]
    start = nba.schedule.loc[nba.schedule["date"] == day, "start"].min()
    notes = lambda l, s, now: results.compare(f, l, s, day, now).set_index("id")["note"]
    assert notes(empty, nba.schedule, nba.loaded_at)[100] == results.DID_NOT_PLAY
    assert notes(empty, nba.schedule, nba.loaded_at)[101] == results.PLAYED
    assert notes(empty, nba.schedule, start + 60)[100] == results.NOT_FINAL
    assert notes(empty, nba.schedule.iloc[:0], nba.loaded_at)[100] == results.NO_GAME


@pytest.mark.parametrize("bad", [
    b"", b"a,b\n1,2\n", b"\xff\xfe\x00", ",".join(results.COLUMNS).encode(),
    b"Date,Player,Team,Projected,Player ID,Data from,Scoring\n2026-01-01,A,BOS,x,1,now,{}\n",
    b"Date,Player,Team,Projected,Player ID,Data from,Scoring\n2026-01-01,A,BOS,5,1,now,7\n"])
def test_wrong_file_is_explained(bad):
    with pytest.raises(espn.EspnError, match="saved from Daily pickups"):
        results.from_csv(io.BytesIO(bad))


def test_rebuild_matches_the_backtest(nba):
    logs = espn.score(nba, espn.DEFAULT_SCORING)
    day = logs["date"].max()
    a = results.rebuild(logs, day, Settings()).set_index("id")["projection"]
    b = project(backtest.replay(logs))
    b = b[b["period"] == DAYS].set_index("id")["projection"]
    pd.testing.assert_series_equal(a[b.index], b)


def test_results_tab(fake):
    at = open_app()
    at.session_state["tab"] = "Check results"
    at.run()
    assert not at.exception
    shown = next(d.value for d in at.dataframe if "Actual" in d.value)
    assert len(shown) == 36 and shown["Actual"].notna().all()
    at.toggle(key="results_available").set_value(True).run()
    assert not at.exception
    assert len(next(d.value for d in at.dataframe if "Actual" in d.value)) < 36


def test_save_then_check_in_the_app(fake):
    at = connect(open_app(), "111")
    at.session_state["tab"] = "Check results"
    at.run()
    day = espn.fetch_nba(fake.season).logs["date"].max()
    at.file_uploader[0].upload("p.csv", saved(day), "text/csv").run()
    assert not at.exception
    assert len(next(d.value for d in at.dataframe if "Actual" in d.value)) == 3
