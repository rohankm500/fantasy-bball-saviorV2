# Results

Made by `train.py` on 2026-12-27. Don't edit by hand.

Every number is fantasy points a week for your lineup: what it really scored after the trade, minus what your old lineup really would have scored.

## Do the suggested trades work?

2023-24 to 2025-26, each judged by formulas that only learned from earlier seasons.

| Trades | Tried | Promised | Really gained | Helped |
|---|---|---|---|---|
| Original | 790 | +20.3 | +8.6 ± 4.6 | 56% |
| Season average | 810 | +16.0 | +2.4 ± 5.8 | 54% |
| Learned formula | 809 | +23.4 | +19.4 ± 6.5 | 64% |
| Random trades | 3,510 | – | +2.2 ± 1.1 | 52% |

- **Original:** the app's first formula. It only counted lineup points and assumed everyone plays every game. (The first app also only suggested trades that helped both teams' lineups.)
- **Season average:** the learned mix below, but guessing with season averages.
- **Random trades:** any two teams swapping one or two players of similar value.
- The ± is the standard error. The true average is probably within about twice that.

The learned formula by season: 2023-24 +10.4, 2024-25 +14.7, 2025-26 +32.9.

### 2026-27 so far

Trades made 20 and 30 game days in, scored on the games since. Only two days, so this is a rough check.

| Trades | Tried | Promised | Really gained | Helped |
|---|---|---|---|---|
| Original | 180 | +32.8 | +16.1 ± 13.9 | 61% |
| Season average | 180 | +24.5 | +9.4 ± 4.7 | 58% |
| Learned formula | 180 | +31.6 | +28.5 ± 7.3 | 69% |
| Random trades | 780 | – | +5.7 ± 5.7 | 54% |

## The formula

Learned from 2021-22 to 2025-26.

**1. What a player gives you per team game,** counting missed games as zero:

| Ingredient | Weight |
|---|---|
| Points per minute × recent minutes | 0.331 |
| Season average | 0.216 |
| Average of last 15 games | 0.102 |
| Last season's average | 0.170 |
| Points lost to the share of games missed | -0.254 |

**2. What a trade gives you a week:**

| Ingredient | Weight |
|---|---|
| Change in your best lineups | 0.317 |
| Change in all your players' points | 0.547 |

## What the trades showed

From 9,750 ordinary trades:

- When the lineup got better but you gave up more points in total, you really gained +0.1 ± 4.5 (72 trades).
- When both got better, you really gained +30.2 ± 1.4 (4,401 trades).

## Guessing a player's rest of the season

The typical miss in points per team game, with big misses counting more. Lower is better. Every version is scaled for missed games.

| Season | Season average | Original | Learned | Decision trees |
|---|---|---|---|---|
| 2023-24 | 8.85 | 8.69 | 8.58 | 8.72 |
| 2024-25 | 8.97 | 8.89 | 8.78 | 8.99 |
| 2025-26 | 8.67 | 8.46 | 8.30 | 8.47 |
