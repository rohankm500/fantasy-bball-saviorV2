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
**Projection = Baseline × Who's out × Defense**

- **Baseline:** 50% season average, 30% last 15 games, 20% last 7 games. A player is Hot or Cold when
  their last 7 are at least 15% above or below their season average.
- **Who's out:** teammates get a boost when a star (top 2 on the team, 28+ minutes) is newly out, and
  more if they share a position. The rest of the rotation counts the same way, with less weight. A team
  that's healthier than usual gives a small cut. Limited to -15% and +25%.
- **Defense:** 60% fantasy points allowed to the position, 40% points allowed per 100 possessions, both
  against league average. Position numbers are eased toward average early in the season.

The **Test the formula** tab has sliders for these and shows how each step would have done this season.

## Check how it did
1. Before the games, press **Save these projections** on Daily pickups. It downloads a small file.
2. The next day, open the **Check results** tab and add that file. It pulls the real box scores from
   ESPN and shows projected, actual and the difference for each player.

Forgot to save? Pick a past day instead and the app rebuilds that day's projections from the games
before it. Rebuilt numbers use who actually sat out, so they can differ from what you saw that day.
The app doesn't keep your saved files, so hold on to them.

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
