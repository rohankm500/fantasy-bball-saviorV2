# Fantasy NBA helper

Ranks free agents in your ESPN points league by projected fantasy points for one day.
Anyone can use it: type in a league ID and it shows that league's free agents.

## Put it online for free (Streamlit Community Cloud)
1. Go to [share.streamlit.io](https://share.streamlit.io) and sign in with GitHub.
2. Create an app from this repository. Pick the branch the code is on, and `app.py` as the main file.
3. Deploy, then check in the app's sharing settings that it's public. Share the link.

There are no secrets or settings to fill in.

## Connect a league
Open the app and enter the number after `leagueId=` in your league's web address.

**Private leagues** also need two cookies from fantasy.espn.com (`espn_s2` and `SWID`). The app shows
where to find them. They work like a password, so only enter them on an app you trust. This app keeps
them in memory for your visit, sends them only to ESPN, and never saves them. To skip cookies, a league
manager can make the league viewable to the public in ESPN's league settings.

## The formula
The app uses a formula that machine learning wrote from five past seasons. It multiplies each of these
by a learned weight and adds them up:

- **Minutes:** the player's fantasy points per minute (steadied by last season) times their recent and
  season minutes. Recent minutes count the most.
- **Form:** their last 15 games.
- **Who's out:** a boost when teammates are newly out, and more for a star at the same position.
- **Opponent:** how many fantasy points the other team usually allows.
- **Home court**, and a cut for the first game after time off.

Each projection comes with an **80% confidence interval**: if the player plays, their score should land
in it about 8 times out of 10. It's wider for bigger projections and for leagues whose scoring swings
more from game to game.

The weights are in `fantasy/learned_formula.json`. The model that learns them is in
[`tests/formula_model`](tests/formula_model), with its [results](tests/formula_model/results.md).

### The original formula
You can switch back to this one, and adjust it, in the **Test the formula** tab.

**Projection = Baseline × Who's out × Defense**

- **Baseline:** 50% season average, 30% last 15 games, 20% last 7 games. A player is Hot or Cold when
  their last 7 are at least 15% above or below their season average.
- **Who's out:** teammates get a boost when a star (top 2 on the team, 28+ minutes) is newly out, and
  more if they share a position. The rest of the rotation counts the same way, with less weight. A team
  that's healthier than usual gives a small cut. Limited to -15% and +25%.
- **Defense:** 60% fantasy points allowed to the position, 40% points allowed per 100 possessions, both
  against league average. Position numbers are eased toward average early in the season.

The tab also shows how both formulas would have done this season.

## Run it on your computer
```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

Tests: `.venv/bin/pip install pytest`, then `.venv/bin/python -m pytest`.

## Good to know
ESPN's feeds are unofficial and could change without notice. If the app stops loading data,
`fantasy/espn.py` is the file to fix.
