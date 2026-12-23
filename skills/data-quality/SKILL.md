---
name: data-quality
description: Verify grain, missingness, time coverage, keys, joins, units, and measurement reliability.
---

# Data reliability

Use before trusting a trend or comparison. Profile every relevant input file:
row count, column names/types, null rates, distinct keys, duplicates, time range,
units and impossible values. Identify the observational grain and denominator.
Check key uniqueness and join cardinality before and after joins; quantify lost
rows and many-to-many expansion. Investigate schema drift, timestamp offsets,
time zones, delayed ingestion, missing periods, outliers and censoring.

Separate real process change from test definitions, measurement calibration,
retesting, bin reclassification, aggregation, product mix, sample selection, and
logging changes. Compare missingness and sample counts across key cohorts/time
windows. Do not silently drop missing or anomalous data. Explain exclusions and
show sensitivity where feasible. Produce a quality summary that names which
comparisons are credible and which require more evidence. Do not assume a file
is reliable because it is supplied or because several agents agree.
