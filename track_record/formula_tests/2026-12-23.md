# Results

Made by `train.py` on 2026-12-23. Don't edit by hand.

Each season was predicted by a model that only learned from earlier seasons. 2026-27 (so far) also had no part in choosing the ingredients.

- **Average miss:** fantasy points away from the real result. Lower is better.
- **Pickups:** the same, for players averaging under 25.
- **Top 5:** what the five highest-projected pickups each day really scored. Higher is better.

| Season | Version | Average miss | Pickups | Top 5 |
|---|---|---|---|---|
| 2023-24 | Season average | 10.74 | 9.82 | 24.9 |
| 2023-24 | Original formula | 10.52 | 9.48 | 28.3 |
| 2023-24 | Learned formula | 10.36 | 9.27 | 29.0 |
| 2023-24 | Decision trees | 10.34 | 9.23 | 28.8 |
| 2024-25 | Season average | 10.68 | 9.90 | 24.5 |
| 2024-25 | Original formula | 10.47 | 9.61 | 26.4 |
| 2024-25 | Learned formula | 10.32 | 9.45 | 27.2 |
| 2024-25 | Decision trees | 10.29 | 9.39 | 27.2 |
| 2025-26 | Season average | 10.60 | 9.89 | 24.7 |
| 2025-26 | Original formula | 10.38 | 9.57 | 27.0 |
| 2025-26 | Learned formula | 10.19 | 9.41 | 28.0 |
| 2025-26 | Decision trees | 10.16 | 9.34 | 28.1 |
| 2026-27 | Season average | 10.32 | 9.60 | 24.5 |
| 2026-27 | Original formula | 10.28 | 9.46 | 25.7 |
| 2026-27 | Learned formula | 10.11 | 9.32 | 26.4 |
| 2026-27 | Decision trees | 10.03 | 9.24 | 26.4 |

## The formula

Learned from 2021-22 to 2025-26: 90,611 games. Multiply each ingredient by its weight and add them up.

| Ingredient | Weight |
|---|---|
| Points per minute × season minutes | 0.155 |
| Points per minute × recent minutes | 0.591 |
| Average of last 15 games | 0.207 |
| A star teammate is newly out | 0.506 |
| Extra if that star plays the same position | 0.675 |
| Other rotation teammates newly out | 0.504 |
| Fantasy points the opponent allows | 1.182 |
| Playing at home | 0.030 |
| First game after time off | -0.150 |

## Other scoring rules

The same weights on 2025-26 with different scoring (no shooting stats, fewer points for steals and blocks): original formula 7.98, learned formula 7.84. The weights came from standard scoring and earlier seasons.
