# Synthetic yield data

336 lot-level observations across September 1–28, 2026. Each row is a lot.
The data is split into four seven-day tables, each containing 84 lots:

| File | Dates (inclusive) |
| --- | --- |
| `yield_2026-09-01_2026-09-07.csv` | September 1–7 |
| `yield_2026-09-08_2026-09-14.csv` | September 8–14 |
| `yield_2026-09-15_2026-09-21.csv` | September 15–21 |
| `yield_2026-09-22_2026-09-28.csv` | September 22–28 |

Weeks are seven-day blocks starting September 1, rather than calendar weeks.
All files share the same columns. Concatenate every `yield_*.csv` for a full-period
analysis; the app includes all four files when using `examples/data`.
For example, in an agent workspace:

```python
from pathlib import Path
import pandas as pd

df = pd.concat(
    [pd.read_csv(path) for path in sorted(Path("data").glob("yield_*.csv"))],
    ignore_index=True,
)
```

`tested` and `passed` are counts; calculate aggregate yield as sum(passed) /
sum(tested). `humidity_pct` is relative humidity in percent. Product, chamber,
test program and process recipe are recorded categories. These records are
synthetic; no real manufacturing data is included.

Suggested goal: Investigate why yield dropped in the second half of September.
Suggested objective: Compare plausible causes, check confounding, and recommend
a discriminating confirmation experiment. Avoid assuming that an engineering
change caused the drop just because its timing coincides.

The synthetic dataset is available under the [MIT License](../../LICENSE).
