import base64
from html.parser import HTMLParser

import pytest

from backend.app.reports import write_report


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a3ioAAAAASUVORK5CYII=")


class Elements(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.tags = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


@pytest.fixture
def report_workspace(tmp_path):
    run_dir = tmp_path / "run-1"
    for agent in ("main", "analyst-1"):
        output = run_dir / "workspaces" / agent / "output" / "task-1"
        output.mkdir(parents=True)
        (output / "cohort chart.png").write_bytes(PNG)
    run = {"id": "run-1", "request": {"mode": "live", "analyst_count": 2}}
    return run_dir, run


def generate(workspace, body, tasks=None):
    run_dir, run = workspace
    write_report(run_dir, run, {
        "title": "Cohort comparison <executive>",
        "summary": "Investigate the measured difference before acting.",
        "markdown": body,
    }, tasks or [])
    return (run_dir / "reports" / "report.html").read_text()


@pytest.mark.parametrize("path", [
    "output/task-1/cohort%20chart.png",
    "main/output/task-1/cohort%20chart.png",
    "analyst-1/output/task-1/cohort%20chart.png",
    "peer_artifacts/analyst-1/output/task-1/cohort%20chart.png",
    "/api/runs/run-1/artifacts/analyst-1/output/task-1/cohort%20chart.png",
])
def test_local_charts_embedded_in_portable_html(report_workspace, path):
    page = generate(report_workspace, f"![Measured difference]({path})\n\nSource: task-1, data/cohorts.csv.")
    images = [attrs for tag, attrs in Elements(page).tags if tag == "img"]
    assert len(images) == 1
    assert images[0]["alt"] == "Measured difference"
    assert base64.b64decode(images[0]["src"].split(",", 1)[1]) == PNG
    assert "Source: task-1, data/cohorts.csv." in page
    assert "Chart unavailable:" not in page
    assert path in (report_workspace[0] / "reports" / "report.md").read_text()


@pytest.mark.parametrize("path", [
    "https://example.com/tracker.png", "//example.com/tracker.png",
    "data:image/png;base64,AAAA", "javascript:alert(1)",
    "/api/runs/another-run/artifacts/analyst-1/output/task-1/cohort%20chart.png",
    "../outside.png", "main/output/../../../outside.png",
    "main/output/%2e%2e/%2e%2e/outside.png", "main/data/input.png",
    "analyst-9/output/task-1/cohort%20chart.png", "output/task-1/missing.png",
    "output/task-1/chart.svg",
])
def test_untrusted_or_unavailable_images_show_notice(report_workspace, path):
    page = generate(report_workspace, f'![Missing evidence]({path})')
    assert not [attrs for tag, attrs in Elements(page).tags if tag == "img"]
    assert "Chart unavailable: Missing evidence" in page


def test_images_cannot_escape_via_symlinks_or_fake_rasters(report_workspace, tmp_path):
    output = report_workspace[0] / "workspaces" / "main" / "output"
    outside = tmp_path / "private.png"
    outside.write_bytes(PNG)
    (output / "linked.png").symlink_to(outside)
    (output / "fake.png").write_text('<svg onload="alert(1)"></svg>')
    page = generate(report_workspace, "![Linked](output/linked.png)\n\n![Fake](output/fake.png)")
    assert not [attrs for tag, attrs in Elements(page).tags if tag == "img"]
    assert page.count('class="chart-unavailable"') == 2


def test_image_size_limits(report_workspace):
    output = report_workspace[0] / "workspaces" / "main" / "output"
    (output / "large.png").write_bytes(PNG + b"\0" * (5 * 1024 * 1024))
    page = generate(report_workspace, "![Oversized](output/large.png)")
    assert "Chart unavailable: Oversized" in page
    (output / "bounded.png").write_bytes(PNG + b"\0" * (5 * 1024 * 1024 - len(PNG)))
    page = generate(report_workspace, "\n\n".join(f"![Chart {i}](output/bounded.png)" for i in range(5)))
    assert len([attrs for tag, attrs in Elements(page).tags if tag == "img"]) == 4
    assert "Chart unavailable: Chart 4" in page


def test_evidence_tables_audit_and_sanitization(report_workspace):
    task = {"title": "Compare cohorts", "id": "task-1", "kind": "analysis",
            "agent": "analyst-1", "status": "completed", "result": {"assessment": "inconclusive"}}
    page = generate(report_workspace, """## Evidence

| Finding | Baseline | Current | Source |
| --- | --- | --- | --- |
| Outcome | 40% (n=10) | 50% (n=10) | task-1 |

<script>alert(1)</script><img src="output/task-1/cohort%20chart.png" onerror="alert(1)" alt="&quot; onload=&quot;bad">
[Bad link](javascript:alert(1))
""", [task])
    tags = Elements(page).tags
    assert any(tag == "table" for tag, _ in tags)
    assert ("div", {"class": "table-wrap"}) in tags
    assert "40% (n=10)" in page and "50% (n=10)" in page
    assert "Cohort comparison &lt;executive&gt;" in page
    assert "executive-summary" in page
    assert ("details", {}) in tags  # Audit is collapsed, without an open attribute.
    assert "Task and review audit · 1 task" in page
    assert "inconclusive" in page
    assert all(tag != "script" for tag, _ in tags)
    assert all(not key.startswith("on") for _, attrs in tags for key in attrs)
    assert all(not attrs.get("href", "").startswith("javascript:") for _, attrs in tags)
    markdown = (report_workspace[0] / "reports" / "report.md").read_text()
    assert "## Task and review audit" in markdown and '"assessment": "inconclusive"' in markdown
