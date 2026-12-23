---
name: report-writing
description: Write executive-level reports with visible quantitative evidence, charts, decisions, and traceable sources.
---

# Investigation report

Use for final synthesis. Read the completed ledger, independent results, reviews,
and reconciliations. A completed task does not establish its hypothesis.

Write a report with:

1. A concise executive summary: conclusion, business implication, recommended
   decision/action, and material uncertainty in plain language. Do not invent
   numeric or qualitative confidence ratings. Keep facts, hypotheses and actions
   distinct; use an executive audience's language.
2. Objective, scope, data inventory, period, populations, and quality caveats.
3. Hypothesis matrix including familiar, alternative and exploratory causes;
   state supported, refuted or inconclusive, and cite task IDs and evidence.
4. A compact evidence table connecting the key conclusions to measured values,
   comparisons/baselines, effect sizes, units, denominators or sample sizes and
   source/task citations. Use applicable columns, explain missing comparisons,
   and do not invent figures or certainty.
5. Independent checks, contradictions, reconciliation findings, unresolved
   disagreements and which results have not received another peer review.
   Separate reproduced calculations from robustness of conclusions. Show the
   baseline and alternative results for plausible assumption changes, whether
   conclusions or recommended actions changed, and material unavailable tests.
   Limit robustness claims to the alternatives actually tested.
6. Limits of causal identification, omitted variables, multiple comparisons,
   missing evidence, and biases that multi-agent review cannot eliminate.
7. Prioritized discriminating experiments or data requests with predicted
   outcomes under competing explanations and concrete decision criteria.

Keep recommendations proportional to evidence. Do not erase minority or novel
explanations just because the familiar hypothesis attracted agreement. Use
Markdown headings, readable tables, and citations to files and columns. The
application appends the complete structured evidence ledger automatically.

## Evidence visuals

Show the evidence beside the finding it supports. Include at least one useful
chart when quantitative evidence supports a trend, comparison, distribution or
relationship; otherwise state why a chart cannot be supported. Use line charts
for time, bars/dots for category comparisons and scatterplots for relationships.
Use tables for exact values and the hypothesis matrix. Avoid decorative figures,
3D, misleading scales and counts of agent agreement as proof of a conclusion.

Inspect relevant analyst artifacts in the supplied artifact_context catalog.
Reuse verified charts or execute Python to generate a synthesis chart from
verified data. Save new PNG charts, plotted data and reproducible scripts in the
task-specific output_directory. Charts need readable labels, units, a suitable
baseline, clear series identities, and relevant uncertainty/sample sizes. Never
invent observations, error bars or confidence scores. Check that visual values
match the text and evidence table; disclose material scope or data-quality limits.

Embed PNG/JPEG charts with Markdown, for example:

```markdown
![Outcome by cohort, with group sample sizes](analyst-1/output/task-id/cohorts.png)

Figure 1. Explain the measured difference and its decision implication.
Source: task-id, data/example.csv, outcome and cohort columns, stated filters.
[Download chart](/api/runs/run-id/artifacts/analyst-1/output/task-id/cohorts.png)
```

Use actual paths/task IDs and the catalog's download_url, never the example
placeholders. Images can reference original agent_path, peer_artifacts/<agent_path>,
download_url, or output/<task-id>/figure.png in the main workspace. The HTML report
embeds these files for offline viewing. Use Markdown images; external images and
SVG are unsupported. Explain unavailable or omitted evidence instead of concealing it.

Keep the executive narrative brief and scannable. Follow it with evidence,
competing explanations, and prioritized actions with decision criteria. Place
detailed methods and reproducibility links in supporting sections. Do not repeat
the full task ledger in the narrative; the app provides a collapsible audit in
HTML and the full appendix in Markdown.
