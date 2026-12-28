# Fantasy NBA helper

Helps you win an ESPN points league. Anyone can use it: type in a league ID, then pick your team.

- **Daily pickups:** free agents ranked by projected fantasy points for one day, and how many points
  each would add to your lineup. If your lineup is already full of better players, that's 0.
- **Win chances** (in Rest of matchup): your odds this week and everyone else's, from playing out the
  games left 10,000 times. [`tests/win_odds/check.py`](tests/win_odds/check.py) replays a league's
  finished matchups to see whether the odds were honest.
- **Rest of matchup:** the same for every game left in your matchup, so players with more games get
  credit for them. Enter how many adds you have left, and **Plan your pickups** gives you a day-by-day
  plan of who to add, who to drop and when.
- **My team:** who to add and who to drop, in order, plus your best lineup for each day.
- **Trades:** what would help your team most, trades to offer that the other manager might really
  accept, and a calculator for any trade with as many players as you like.

**Hover over any player's name** to see their ESPN photo, position rank, average, minutes, season total
and how many leagues they're rostered in. It works in tables, dropdowns and sentences. On a phone, tap
the name. The rank, average and total use your league's scoring.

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
- **Starting:** a small boost for a player who just moved into the starting lineup.
- **Home court**, and a cut for the first game after time off.

The weights are in `fantasy/learned_formula.json`. The model that learns them is in
[`tests/formula_model`](tests/formula_model), with its [results](tests/formula_model/results.md).

### Injuries
Each projection is multiplied by the player's chance to play: 90% if the news says probable, 50% for
questionable, 15% for doubtful and 60% for plain day-to-day. Players who are out count as 0 until the
day ESPN expects them back. These percentages are starting guesses, in `fantasy/injuries.py`. The track
record shows how often each group really plays, so they can be corrected.

### Trades
**Find trades** tries every trade with up to two players a side and shows two lists:

- **Realistic small wins:** you gain, and it still looks fair to them.
- **Helps both teams:** their team gets better for the rest of the season too. Sometimes there are none.

The best mix of points for you and a chance of a yes comes first. Each offer is judged four ways:

- **Is it good for you?** A formula learned from past seasons adds up part of the change in your best
  lineups and part of the change in all your players' points. It also counts on players missing some
  games.
- **What does it do for them?** The same formula, for their team. A team with 3 or more players out also
  cares about the next two weeks, so they may sell a hurt star for healthy players.
- **Does it look fair to them?** **Trade value** is how much better than a free agent a player is when
  they play, times the games they should play, out of 100, the most valuable player in your league.
  Players lose some for games they've already missed. Players hurt most of the season are judged partly
  by last season, less 9%, because that's
  [what players coming back like that gave](tests/trade_model/comebacks.py). Hurt players on a team with 3
  or more players out are 15% cheaper, or 25% if 3 or more of them have been out at least two weeks.
- **Will they accept?** Likely yes, maybe or long shot. It's a guess learned from
  [made-up managers](tests/trade_model/accept_results.md), so it doesn't know your friends.

**Labels** point out good times to deal:

- 🔥 **Sell high:** your player is on a hot streak in about the same minutes, so it probably won't last.
- 🛒 **Buy low:** another team's player is on a cold streak like that, or is a hurt star on a team with 3
  or more players out.

Pick **Players you want to trade** to only see deals that include them, or **Players you want** to see the
best deals that get them. Each backup offer is fairer to the other team and does at least as much for them.

The model that learns the formula is in [`tests/trade_model`](tests/trade_model), with its
[results](tests/trade_model/results.md). `accept.py` there picks the rules for which offers to show.

**My team** lists every player with their trade value, what the formula expects from them, and how much
they beat the best free agent by for the rest of the season. Pick **Players you're holding** and no tab
will suggest dropping or trading them.

**My team** uses a simpler typical game to compare players: points per minute times 70% season minutes
and 30% recent minutes.

### The original formula
The app no longer uses this one. The daily [track record](track_record) still scores it, to compare with
the learned formula.

**Projection = Baseline × Who's out × Defense**

- **Baseline:** 50% season average, 30% last 15 games, 20% last 7 games. A player is Hot or Cold when
  their last 7 are at least 15% above or below their season average.
- **Who's out:** teammates get a boost when a star (top 2 on the team, 28+ minutes) is newly out, and
  more if they share a position. The rest of the rotation counts the same way, with less weight. A team
  that's healthier than usual gives a small cut. Limited to -15% and +25%.
- **Defense:** 60% fantasy points allowed to the position, 40% points allowed per 100 possessions, both
  against league average. Position numbers are eased toward average early in the season.


## Track record
The [`track_record`](track_record) folder has every real guess, saved before the games and checked
the next day, plus every test of the formula on past seasons. GitHub updates it twice a day.

## Run it on your computer
```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

Tests: `.venv/bin/pip install pytest`, then `.venv/bin/python -m pytest`. GitHub also runs them on every
pull request.

## Good to know
ESPN's feeds are unofficial and could change without notice. If the app stops loading data,
`fantasy/espn.py` is the file to fix.
