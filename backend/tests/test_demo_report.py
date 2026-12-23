import csv
import json
import subprocess
import sys

import pytest

from backend.app.demo_report import build_demo_report
from backend.app.models import Report
from backend.app.reports import write_report


def test_demo_report_fixture_is_reproducible_and_input_independent(prepared, tmp_path):
    settings, store, run_id = prepared
    run = store.run(run_id)
    root = settings.runtime_dir / 'runs' / run_id
    input_bytes = {path: path.read_bytes() for path in (root / 'input').rglob('*') if path.is_file()}
    task = {'kind': 'analysis', 'title': 'Check timing | cohort effects', 'id': 'analysis-1'}
    report = Report.model_validate(build_demo_report(root, run, 'report-1', [task])).model_dump()
    assert 'fictional' in report['summary']
    assert '| Check timing &#124; cohort effects | Inconclusive |' in report['markdown']
    output = root / 'workspaces' / 'main' / 'output' / 'report-1' / 'demo-report'
    with (output / 'illustrative_data.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    rates = []
    for period in ('Baseline', 'Current'):
        cohort = [row for row in rows if row['period'] == period]
        rates.append(100 * sum(int(row['passed']) for row in cohort) / sum(int(row['tested']) for row in cohort))
    assert rates == [96.0, 90.0]
    expected_metrics = json.loads((output / 'fixture_metrics.json').read_text())
    assert expected_metrics['change_pp'] == rates[1] - rates[0]
    assert (output / 'illustrative_comparison.png').read_bytes().startswith(b'\x89PNG')
    reproduced = tmp_path / 'reproduced'
    subprocess.run([sys.executable, str(output / 'reproduce_demo.py'), str(reproduced)], check=True)
    assert json.loads((reproduced / 'fixture_metrics.json').read_text()) == expected_metrics
    assert (reproduced / 'illustrative_data.csv').read_bytes() == (output / 'illustrative_data.csv').read_bytes()
    assert all(path.read_bytes() == data for path, data in input_bytes.items())
    write_report(root, run, report, [])
    page = (root / 'reports' / 'report.html').read_text()
    assert 'data:image/png;base64,' in page and '<table>' in page
    assert 'Chart unavailable:' not in page
    assert f'/api/runs/{run_id}/artifacts/main/output/report-1/demo-report/illustrative_data.csv' in page


def test_demo_fixture_cannot_replace_live_analysis(prepared):
    settings, store, run_id = prepared
    run = store.run(run_id)
    run['request']['mode'] = 'live'
    with pytest.raises(ValueError, match='only available for demo'):
        build_demo_report(settings.runtime_dir / 'runs' / run_id, run, 'report-1', [])
