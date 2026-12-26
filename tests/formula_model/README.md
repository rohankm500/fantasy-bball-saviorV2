# The formula model

A separate machine learning model that writes the app's projection formula. It studies past NBA
seasons, finds the weights with the smallest average miss, and tests them on seasons it hasn't seen.
[results.md](results.md) shows how it did.

## Run it
From the main folder:
```
.venv/bin/pip install -r requirements.txt -r tests/formula_model/requirements.txt
.venv/bin/python tests/formula_model/train.py
```
That only tests, and updates `results.md`. Add `--save` to also give the new formula to the app. It
refuses if the new formula doesn't beat the original one in every season it's tested on.

Once a season is enough, after the last game. The first run downloads past seasons from ESPN into
`data/`, which stays off GitHub.

## Try a new idea
1. Measure it in `Tracker.ingredients` in `fantasy/projection.py`, using only past games.
2. Add it to `TERMS` and `terms()` in the same file, in fantasy points.
3. Run `train.py`. It drops ingredients that don't help, so check whether yours made the table.

The app and the model share that code, so the formula works the same in both.

Every run also saves a dated copy of the results in `track_record/formula_tests/`. Ideas that have
already been tried are written up there too.

## Good to know
- The decision trees are there for comparison. They're a little more accurate, but can't be written as
  a formula, so the app doesn't use them.
- It assumes injury news is perfect, so real results will be a little worse.
- It learns from ESPN's standard scoring.
