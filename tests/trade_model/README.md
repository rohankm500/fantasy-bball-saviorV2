# The trade model

A separate machine learning project that works out how good a trade really is. It goes back to past
NBA seasons, lets the app suggest trades using only what was known then, and checks what happened.
[results.md](results.md) shows how it did.

**The score:** points a week your lineup really scored after the trade, minus what your old lineup
really would have scored.

## Run it
From the main folder:
```
.venv/bin/pip install -r requirements.txt -r tests/formula_model/requirements.txt
.venv/bin/python tests/trade_model/train.py
```
That only tests, and updates `results.md`. It takes about 4 minutes. Add `--save` to also give the new
formula to the app. It refuses unless the new formula clearly beats the original, helps in every season
it's tested on, and guesses players better too.

`comebacks.py` measures how players do after missing nearly all season so far. It takes a few seconds,
and the `COMEBACK` numbers in `fantasy/projection.py` come from it.

`accept.py` learns which offers are worth sending: good for you, and likely to get a yes. It makes up
managers who judge trades in different ways, tries hundreds of rules on earlier seasons, and tests the
winner once on the last one. It takes about 4 minutes, writes [accept_results.md](accept_results.md), and
with `--save` updates `fantasy/trade_accept.json`, which the app uses.

Past seasons are shared with the [formula model](../formula_model). A dated copy of every test goes in
`track_record/trade_tests/`.

## Try a new idea
1. Measure it in `Tracker.trade_terms` in `fantasy/projection.py`, using only past games.
2. Add it to `TRADE_TERMS` in the same file.
3. Run `train.py`. It drops ingredients that don't help, so check whether yours made the table.

## Good to know
- The leagues are made up: 11 teams, drafted from real players, with standard scoring. Real managers
  may draft and value players differently.
- Nobody knows whether real people would accept these trades. The managers in `accept.py` are made up.
- There are no old injury reports, so `train.py` only trades players who had played in the last 10 days.
  `accept.py` works out who was hurt from the games they missed.
- It assumes nobody makes any other moves for the rest of the season.
- The way trades are found was designed while looking at the same past seasons, so expect real results
  to be a bit worse. The current season is a fresher check, but a small one.
