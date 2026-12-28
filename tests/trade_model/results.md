# Results

Made by `train.py` on 2026-12-28. Don't edit by hand.

Every number is fantasy points a week for your lineup: what it really scored after the trade, minus what your old lineup really would have scored. The trades are the ones the app would show, so they also had to look good enough to the other team.

## Do the suggested trades work?

2023-24 to 2025-26, each judged by formulas that only learned from earlier seasons.

| Trades | Tried | Promised | Really gained | Helped |
|---|---|---|---|---|
| Original | 676 | +13.6 | -1.5 ± 5.0 | 49% |
| Season average | 635 | +9.7 | -3.3 ± 5.4 | 47% |
| Learned formula | 603 | +10.6 | +7.8 ± 7.4 | 57% |
| Random trades | 3,510 | – | +2.2 ± 1.1 | 52% |

- **Original:** the app's first formula. It only counted lineup points and assumed everyone plays every game.
- **Season average:** the learned mix below, but guessing with season averages.
- **Random trades:** any two teams swapping one or two players of similar value.
- The ± is the standard error. The true average is probably within about twice that.

The learned formula by season: 2023-24 +8.9, 2024-25 -6.8, 2025-26 +20.6.

### 2026-27 so far

Trades made 20 and 30 game days in, scored on the games since. Only two days, so this is a rough check.

| Trades | Tried | Promised | Really gained | Helped |
|---|---|---|---|---|
| Original | 173 | +22.5 | +0.0 ± 1.6 | 55% |
| Season average | 155 | +13.5 | -0.9 ± 17.1 | 48% |
| Learned formula | 147 | +14.0 | +17.6 ± 14.2 | 63% |
| Random trades | 780 | – | +5.8 ± 6.1 | 53% |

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
