# Fantasy NBA pickups

Ranks free agents by projected fantasy points for a chosen day, using ESPN data.

## Run it
From this folder:

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/streamlit run app.py

## Connect your ESPN league
1. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml`.
2. Open your league on ESPN and copy the number after `leagueId=` in the address into `league_id`.
3. Private leagues also need two cookies. While signed in to ESPN in Chrome, open
   View > Developer > Developer Tools > Application > Cookies > `https://fantasy.espn.com`,
   then copy the values of `espn_s2` and `SWID`.
4. Restart the app.

Keep `secrets.toml` to yourself: those cookies give access to your ESPN account.

## The formula
Projection = Baseline x Star boost x Team strength x Defense

- **Baseline:** 50% season average, 30% last 15 games, 20% last 7 games
- **Star boost:** goes up when a top-2 teammate is newly out, down when one returns
- **Team strength:** the same for other rotation players
- **Defense:** 60% points allowed to the position, 40% overall defensive rating

The code is in `fantasy/projection.py`. ESPN calls are in `fantasy/espn.py`; those feeds are
unofficial, so if ESPN changes them, that is the file to fix.

## Tests

    .venv/bin/python -m pytest
