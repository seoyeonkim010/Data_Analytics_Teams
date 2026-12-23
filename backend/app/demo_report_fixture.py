"""Reproduce illustrative demo visuals. Never reads investigation input files."""
import csv
import json
import sys
from pathlib import Path


def generate(output: Path):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    output.mkdir(parents=True, exist_ok=True)
    rows = [
        {"week": i + 1, "period": "Baseline" if i < 3 else "Current",
         "tested": 1000, "passed": passed, "provenance": "fictional demo fixture"}
        for i, passed in enumerate([960, 950, 970, 900, 890, 910])
    ]
    with (output / "illustrative_data.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    metrics = {}
    for period in ("Baseline", "Current"):
        tested = sum(row["tested"] for row in rows if row["period"] == period)
        passed = sum(row["passed"] for row in rows if row["period"] == period)
        metrics[period] = {"tested": tested, "passed": passed, "rate_pct": 100 * passed / tested}
    metrics["change_pp"] = metrics["Current"]["rate_pct"] - metrics["Baseline"]["rate_pct"]
    metrics["provenance"] = "Fictional demo fixture; not derived from selected input files."
    (output / "fixture_metrics.json").write_text(json.dumps(metrics, indent=2))

    fig = Figure(figsize=(10, 5.2), layout="constrained", facecolor="white")
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    values = [metrics[period]["rate_pct"] for period in ("Baseline", "Current")]
    ax.bar(["Baseline · weeks 1–3", "Current · weeks 4–6"], values,
           color=["#13856b", "#8abcb0"], width=0.55, zorder=3)
    ax.set(ylim=(0, 108), ylabel="Passed / tested (%)", yticks=[0, 20, 40, 60, 80, 100])
    ax.set_title("Illustrative outcome comparison", loc="left", fontsize=17, pad=38, fontweight="bold")
    ax.text(0, 1.04, "FICTIONAL DEMO DATA · NOT FROM SELECTED FILES", transform=ax.transAxes,
            fontsize=10, color="#667b74")
    for index, value in enumerate(values):
        ax.text(index, value + 1.5, f"{value:.1f}% · n=3,000 tested", ha="center", fontsize=12)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.grid(axis="y", color="#e4ece7", zorder=0)
    ax.tick_params(axis="both", length=0, pad=9)
    fig.savefig(output / "illustrative_comparison.png", dpi=150)
    return metrics


if __name__ == "__main__":
    generate(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent)
