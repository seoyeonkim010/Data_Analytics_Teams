"""Executive report fixture shared by new demos and explicit demo refreshes."""
from pathlib import Path

from .demo_report_fixture import generate


def build_demo_report(run_dir: Path, run: dict, task_id: str, tasks: list[dict]):
    if run["request"]["mode"] != "demo":
        raise ValueError("Illustrative reports are only available for demo runs")
    if not task_id or Path(task_id).name != task_id or task_id in {".", ".."}:
        raise ValueError("Invalid report task ID")
    relative = f"main/output/{task_id}/demo-report"
    output = run_dir / "workspaces" / relative
    metrics = generate(output)
    (output / "reproduce_demo.py").write_text(Path(__file__).with_name("demo_report_fixture.py").read_text())
    base = f"/api/runs/{run['id']}/artifacts/{relative}"
    baseline, current = metrics["Baseline"], metrics["Current"]
    analyses = [task for task in tasks if task["kind"] == "analysis"]
    reviews = [task for task in tasks if task["kind"] == "review"]
    resolutions = [task for task in tasks if task["kind"] == "reconciliation"]
    # Ledger titles are untrusted text, not Markdown table syntax.
    def cell(value):
        return str(value).replace("|", "&#124;").replace("\n", " ").replace("\r", " ")

    matrix = "\n".join(
        f"| {cell(task['title'])} | Inconclusive | `{task['id']}` | Source-data analysis required |"
        for task in analyses
    ) or "| No analysis tasks recorded | Inconclusive | — | Run a live investigation |"
    evidence_rows = "\n".join(
        f"| {period} | Weeks {'1–3' if period == 'Baseline' else '4–6'} | {value['passed']:,} / {value['tested']:,} | {value['rate_pct']:.1f}% |"
        for period, value in (("Baseline", baseline), ("Current", current))
    )
    return {
        "title": "Executive investigation report · demo simulation",
        "summary": (
            f"Illustrative scenario: the pass rate decreases from {baseline['rate_pct']:.1f}% to "
            f"{current['rate_pct']:.1f}% ({metrics['change_pp']:.1f} percentage points). "
            "This fictional example demonstrates how evidence supports an executive decision. "
            "It does not analyze your selected files or establish a cause. For a real decision, "
            "validate the decline and compare like-for-like cohorts in live mode before changing operations."
        ),
        "markdown": f"""## Decision and business implication

**Demo takeaway:** a lower measured outcome is a signal to investigate; it does
not identify which process to change. A real report would quantify the impact,
test competing explanations and recommend an action proportional to the evidence.
The values below come exclusively from a fixed fictional fixture, independent of
your investigation goal and selected data.

## Illustrative quantitative evidence

| Fictional period | Scope | Passed / tested units | Pass rate |
| --- | --- | --- | --- |
{evidence_rows}

**Observed fixture difference: {metrics['change_pp']:.1f} percentage points.**
Each period contains three fictional weeks and 3,000 tested units. No statistical
uncertainty or causal effect is estimated from this presentation fixture.

![Fictional demo data: baseline pass rate 96.0% versus current 90.0%, with 3,000 tested units per period]({relative}/illustrative_comparison.png)

Figure 1. The fictional comparison shows the size of the outcome gap. It does
not distinguish process, measurement, composition or timing effects.
Source: [illustrative_data.csv]({base}/illustrative_data.csv), `period`, `tested`
and `passed`; all six fixture rows, grouped by period. Report task: `{task_id}`.
[Download chart]({base}/illustrative_comparison.png).

## Competing explanations and review status

The demo routed {len(analyses)} hypothesis tasks, {len(reviews)} simulated peer
reviews and {len(resolutions)} bounded reconciliation tasks. These are workflow
counts from the task ledger, not evidence for any explanation. No independent
source-data checks were reproduced; all explanations remain inconclusive.

| Hypothesis / investigation task | Assessment | Task reference | Evidence needed |
| --- | --- | --- | --- |
{matrix}

Simulated peer challenges require real analysis to resolve. Reconciliation does
not establish consensus, and reconciled results receive no second peer review.
The audit below preserves the recorded task results.

## Prioritized next actions

| Priority | Action for a real investigation | Decision criterion |
| --- | --- | --- |
| 1 | Add an API key in local settings, select the intended source data and start live mode. | Results cite executed calculations and original source columns. |
| 2 | Verify outcome definitions, missingness, denominators and comparable periods. | The measured difference survives material data-quality corrections. |
| 3 | Compare matched product, equipment and time cohorts; test competing causes. | The explanation survives confounding checks and independent reproduction; otherwise retain uncertainty. |
| 4 | Design a discriminating experiment before choosing a process intervention. | Predefined outcomes separate the leading explanation from alternatives. |

## Source notes, reproducibility and limitations

This demo makes no model calls and performs no analysis of your selected input
files. Its chart and table are calculated only from a small, explicitly fictional
fixture. They are illustrative and cannot support an operational or causal claim.
Input snapshot metadata and simulated task outputs remain in the evidence ledger.

The fixture rate is `100 × sum(passed) / sum(tested)`, grouped by period; the
change is current minus baseline in percentage points. No rows are filtered out.
Download the [fixture data]({base}/illustrative_data.csv),
[calculated fixture metrics]({base}/fixture_metrics.json) and
[reproduction script]({base}/reproduce_demo.py). Run
`python reproduce_demo.py` in an environment with matplotlib to regenerate these
artifacts beside the script. The full task and review audit follows below.
""",
    }
