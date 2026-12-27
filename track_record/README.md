# Track record

Everything that shows how good the projections are.

- **[scoreboard.md](scoreboard.md):** how the real guesses have done so far.
- **`guesses/`:** one file per day, saved before the games. A guess is never changed after its game
  starts, and the commit history shows when each file was saved.
- **`results/`:** what really happened, added the next day.
- **`trade_tests/`:** every test of the trade formula: what suggested trades in past seasons really did.
- **`formula_tests/`:** every test of the formula on past seasons, by date, including ideas that didn't
  work.

## How it works
GitHub runs `python -m fantasy.record` twice a day (`.github/workflows/daily.yml`). It covers players
averaging 15+ minutes, with ESPN's standard scoring. It only uses public NBA data. No one's league,
team or cookies are ever saved here.

The past-season tests assume you knew exactly who would sit out. The real guesses only use the injury
news at the time, so they're the honest number.

## Reading a guesses file
- `news` and `chance`: the injury news, and the chance to play the app gave it.
- `season_avg`, `original`, `learned`: each version's projection if the player plays. Multiply by
  `chance` to get the number the app shows.
