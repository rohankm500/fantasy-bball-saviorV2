# Fantasy NBA helper

Ranks free agents in your ESPN points league by projected fantasy points, for one day or for the
rest of your matchup.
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
**Projection = Recent minutes × Points per minute × 0.95 × (1 + Who's out + Defense)**

- **Recent minutes:** a weighted average where each older game counts 70% as much as the next one.
- **Points per minute:** this season's rate, steadied with 200 minutes of last season's. Players with
  under 15 games last season use the average rate of players rostered in under 50% of leagues.
- **Who's out:** 0.7 × newly missing star production (top 2 on the team, 28+ minutes), plus 0.6 × the
  part at the same position, plus 0.8 × the rest of the rotation. "Newly" means compared with who's
  usually been missing lately. A healthier team than usual gives a cut.
- **Defense:** 0.7 × fantasy points allowed to the position, plus 1.0 × points allowed per 100
  possessions, both against league average. Position numbers are eased toward average early on.

**Matchup total** adds up the projection for every game a player has left before the matchup ends
(Sunday unless you change it). A player is Hot or Cold when their last 7 games are at least 15% above
or below their season average. That's only a label and doesn't change the projection.

The **Test the formula** tab has sliders for these and shows how each step would have done this season.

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
