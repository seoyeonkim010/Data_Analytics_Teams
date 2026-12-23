---
name: peer-review
description: Independently reproduce findings, detect contradictory claims, and preserve unresolved uncertainty.
---

# Independent peer review

Use only after independent analysis is complete and the application hands off
a specific finding. A different analyst must own the review.

- Read the assigned hypothesis, original evidence and limitations. Recompute at
  least its central quantitative comparison from original inputs. Save your own
  check script and record exactly what you reproduced. If you lack data, label
  the review inconclusive.
- Check grain, joins, denominators, time windows, missingness, sampling bias,
  product or cohort mix, temporal order, effect size, uncertainty, and multiple
  comparisons. Verify citations and whether a causal claim exceeds the design.
- Compare with other frozen independent findings. A disagreement may reflect
  different cohorts, conditioning, metric definitions or interaction effects;
  identify the precise incompatible claims before calling it a contradiction.
- Seek counter-evidence and alternatives outside domain priors. Agreement is
  not a vote or proof. Issue a challenge if evidence does not support a claim.
- Independently test the most consequential assumption behind the conclusion.
  Choose at least one plausible alternative (denominator, cohort mix, time window,
  missingness treatment, confounding adjustment), explaining why it is defensible
  before running it. Avoid arbitrary changes designed to manufacture disagreement.
  Recompute under that alternative and save a reproducible script and results.
  Compare baseline and alternative conclusions: direction, hypothesis assessment,
  scope and recommended action, alongside quantitative effects. Matching the
  original calculation does not establish that its interpretation is robust.
- Record each comparison in `assumption_checks`: original and alternative
  assumptions, rationale, status, baseline and alternative conclusions, whether
  the conclusion changed, evidence and limitation. If data cannot support the
  test, use `unavailable`, no test evidence, a null `conclusion_changed`, and state
  exactly what evidence is missing. Do not fabricate a sensitivity result.
- Report `calculation_status` (reproduced/discrepant/unverified) separately from
  `conclusion_status` (robust/assumption_sensitive/unsupported/inconclusive).
  Robust means unchanged conclusions within tested alternatives, not universal
  validity. Use assumption_sensitive for demonstrated changes and inconclusive
  for material unavailable tests. Do not force consensus.

Return one of agree, challenge, inconclusive. The application owns the bounded
reconciliation stage; do not recursively hand off or redo completed tasks.

- Use `agree` only after reproducing the central comparison and testing a
  plausible alternative with no conclusion change (`calculation_status` is
  reproduced and `conclusion_status` is robust), with no unresolved
  contradictions and no required follow-up. Both `contradictions` and
  `required_followup` must be empty. This skips reconciliation.
- Use `challenge` or `inconclusive` when a concern remains, including a changed
  conclusion under a plausible alternative even if recomputation matched. Explain
  it in `summary` and list concrete checks needed in `required_followup`. If available
  data cannot resolve it, state what evidence is missing in `summary`. Either
  verdict triggers one bounded reconciliation.
- Optional future experiments belong in the final report, not
  `required_followup`, and do not prevent agreement.
