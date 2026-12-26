# Results

Made by `train.py` on 2026-12-26. Don't edit by hand.

Each season was predicted by a model that only learned from earlier seasons. 2026-27 (so far) also had no part in the automatic choice of ingredients.

- **Average miss:** fantasy points away from the real result. Lower is better.
- **Pickups:** the same, for players averaging under 25.
- **Top 5:** what the five highest-projected pickups each day really scored. Higher is better.

| Season | Version | Average miss | Pickups | Top 5 |
|---|---|---|---|---|
| 2023-24 | Season average | 10.74 | 9.82 | 24.9 |
| 2023-24 | Original formula | 10.52 | 9.48 | 28.3 |
| 2023-24 | Learned formula | 10.35 | 9.26 | 29.0 |
| 2023-24 | Decision trees | 10.34 | 9.24 | 28.7 |
| 2024-25 | Season average | 10.68 | 9.90 | 24.5 |
| 2024-25 | Original formula | 10.47 | 9.61 | 26.4 |
| 2024-25 | Learned formula | 10.30 | 9.44 | 27.5 |
| 2024-25 | Decision trees | 10.29 | 9.39 | 26.9 |
| 2025-26 | Season average | 10.60 | 9.89 | 24.7 |
| 2025-26 | Original formula | 10.38 | 9.57 | 27.0 |
| 2025-26 | Learned formula | 10.19 | 9.41 | 27.9 |
| 2025-26 | Decision trees | 10.16 | 9.34 | 27.8 |
| 2026-27 | Season average | 10.35 | 9.60 | 24.2 |
| 2026-27 | Original formula | 10.32 | 9.46 | 25.8 |
| 2026-27 | Learned formula | 10.16 | 9.34 | 26.2 |
| 2026-27 | Decision trees | 10.07 | 9.25 | 26.6 |

## The formula

Learned from 2021-22 to 2025-26: 90,611 games. Multiply each ingredient by its weight and add them up.

| Ingredient | Weight |
|---|---|
| Points per minute × season minutes | 0.256 |
| Points per minute × recent minutes | 0.475 |
| Average of last 15 games | 0.154 |
| Average of last 7 games | 0.067 |
| A star teammate is newly out | 0.506 |
| Extra if that star plays the same position | 0.636 |
| Other rotation teammates newly out | 0.496 |
| Fantasy points the opponent allows | 1.180 |
| Playing at home | 0.031 |
| First game after time off | -0.161 |
| Started last game, more than usual | 0.070 |

## Other scoring rules

The same weights on 2025-26 with different scoring (no shooting stats, fewer points for steals and blocks): original formula 7.98, learned formula 7.83. The weights came from standard scoring and earlier seasons.
