import time
from fastapi.testclient import TestClient
from backend.app.main import create_app


def test_api_demo_stop_resume_and_report_download(settings):
    app = create_app(settings)
    with TestClient(app) as client:
        config = client.get('/api/config').json()
        assert config['api_key_configured'] is False
        assert config['sandbox'] == 'UnixLocalSandboxClient'
        assert config['main_model'] == 'gpt-6-sol'
        assert config['analyst_model'] == 'gpt-6-luna'
        body = {'goal': 'Investigate the synthetic yield change', 'mode': 'demo', 'analyst_count': 2}
        assert client.post('/api/runs', json={**body, 'analyst_count': 7}).status_code == 422
        assert client.post('/api/runs', json={**body, 'mode': 'live'}).status_code == 400
        assert client.post('/api/runs', json=body, headers={'Origin': 'https://untrusted.example'}).status_code == 403
        assert client.get('/api/config', headers={'Host': 'untrusted.example'}).status_code == 403
        response = client.post('/api/runs', json=body)
        assert response.status_code == 201
        run_id = response.json()['id']
        assert client.post(f'/api/runs/{run_id}/resume').status_code == 409
        assert client.get(f'/api/runs/{run_id}/reports/report.html').status_code == 404
        assert client.post(f'/api/runs/{run_id}/stop').status_code == 200
        assert client.get(f'/api/runs/{run_id}').json()['status'] == 'cancelled'
        assert client.post(f'/api/runs/{run_id}/resume').status_code == 200
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            run = client.get(f'/api/runs/{run_id}').json()
            if run['status'] in {'completed', 'failed'}:
                break
            time.sleep(.05)
        assert run['status'] == 'completed', run
        assert run['report_ready'] and len(run['tasks']) == 14
        assert run['usage']['coverage'] == 'demo'
        assert run['usage']['model_calls'] == 0
        costs = client.get(f'/api/runs/{run_id}/usage?download=true')
        assert costs.status_code == 200 and 'attachment' in costs.headers['content-disposition']
        assert costs.json()['known_cost_usd'] == 0
        assert len(costs.json()['by_agent']) == 3
        assert costs.json()['calls'] == []
        assert len(run['inventory']) == 5
        assert len([item for item in run['inventory'] if item['path'].endswith('.csv')]) == 4
        assert all(t['status'] == 'completed' for t in run['tasks'])
        assignments = [event for event in run['events'] if event['kind'] == 'review_assignment']
        assert len(assignments) == 4
        assert all(event['data']['from'] != event['data']['to'] for event in assignments)
        assert not any(event['kind'] == 'handoff' for event in run['events'])
        assert client.post(f'/api/runs/{run_id}/resume').status_code == 409
        report = client.get(f'/api/runs/{run_id}/reports/report.html?download=true')
        assert report.status_code == 200 and 'DEMO' in report.text
        assert 'attachment' in report.headers['content-disposition']
        assert 'sandbox' in report.headers['content-security-policy']
        assert "img-src data:" in report.headers['content-security-policy']
        assert "default-src 'none'" in report.headers['content-security-policy']
        assert '<table>' in report.text and 'data:image/png;base64,' in report.text
        assert 'Illustrative quantitative evidence' in report.text
        assert 'fictional' in report.text and '96.0%' in report.text and '90.0%' in report.text
        assert 'Chart unavailable:' not in report.text
        artifacts = client.get(f'/api/runs/{run_id}/artifacts').json()
        csv_path = next(item['path'] for item in artifacts if item['path'].endswith('illustrative_data.csv'))
        fixture = client.get(f'/api/runs/{run_id}/artifacts/{csv_path}')
        assert fixture.status_code == 200 and 'fictional demo fixture' in fixture.text
        metrics_path = next(item['path'] for item in artifacts if item['path'].endswith('fixture_metrics.json'))
        assert client.get(f'/api/runs/{run_id}/artifacts/{metrics_path}').json()['change_pp'] == -6.0
        assert client.get(f'/api/runs/{run_id}/reports/evidence.json').json()['mode'] == 'demo'
        assert client.get(f'/api/runs/{run_id}/artifacts/main/data/yield_2026-09-01_2026-09-07.csv').status_code == 404
        assert client.get('/api/runs/does-not-exist').status_code == 404


def test_api_rejects_bad_inputs_without_launching(settings):
    with TestClient(create_app(settings)) as client:
        body = {'goal': 'Investigate a data change', 'mode': 'demo'}
        for change in [{'data_folder': '/etc'}, {'data_folder': 'missing'}, {'skills': ['../escape']}]:
            response = client.post('/api/runs', json={**body, **change})
            assert response.status_code == 400
        assert not client.app.state.manager.active()


def test_folder_browser_bounds_and_navigation(settings, tmp_path):
    from backend.app.config import Settings
    root = tmp_path / "data"
    root.mkdir()
    (root / "measurements" / "September").mkdir(parents=True)
    (root / ".private").mkdir()
    (root / "measurements.csv").write_text("value\n1\n")
    (root / "outside").symlink_to(tmp_path, target_is_directory=True)
    runtime = root / "runtime"
    options = Settings(_env_file=None, data_root=root, runtime_dir=runtime, openai_api_key="")
    with TestClient(create_app(options)) as client:
        response = client.get('/api/folders')
        assert response.status_code == 200
        assert response.json() == {
            'path': '.', 'parent': None,
            'folders': [{'name': 'measurements', 'path': 'measurements'}],
        }
        nested = client.get('/api/folders', params={'path': 'measurements/September'}).json()
        assert nested == {'path': 'measurements/September', 'parent': 'measurements', 'folders': []}
        absolute = client.get('/api/folders', params={'path': str(root / 'measurements')}).json()
        assert absolute['folders'] == [{'name': 'September', 'path': 'measurements/September'}]
        for path in ['..', str(tmp_path), 'outside', 'runtime', 'missing', 'measurements.csv']:
            assert client.get('/api/folders', params={'path': path}).status_code == 400


def test_multiple_investigations_run_and_resume_independently(settings, monkeypatch):
    import asyncio
    import threading
    from backend.app.main import Investigation
    started = [threading.Event(), threading.Event(), threading.Event()]
    calls = []

    async def execute(self):
        index = len(calls)
        calls.append(self.run_id)
        self.store.set_run(self.run_id, 'running', 'Working')
        self.store.event(self.run_id, 'main', 'status', f'Working on {self.run_id}')
        started[index].set()
        await asyncio.Event().wait()

    monkeypatch.setattr(Investigation, 'execute', execute)
    app = create_app(settings)
    with TestClient(app) as client:
        body = {'goal': 'Investigate the first change', 'mode': 'demo', 'analyst_count': 2}
        first = client.post('/api/runs', json=body)
        assert first.status_code == 201
        first_id = first.json()['id']
        assert started[0].wait(2)
        second = client.post('/api/runs', json={**body, 'goal': 'Investigate another change'})
        assert second.status_code == 201
        second_id = second.json()['id']
        assert started[1].wait(2)
        assert first_id != second_id
        for run_id in [first_id, second_id]:
            detail = client.get(f'/api/runs/{run_id}').json()
            assert detail['status'] == 'running'
            assert detail['events'][-1]['message'] == f'Working on {run_id}'
            assert client.post(f'/api/runs/{run_id}/resume').status_code == 409
        assert client.post(f'/api/runs/{first_id}/stop').status_code == 200
        assert client.get(f'/api/runs/{first_id}').json()['status'] == 'cancelled'
        assert client.get(f'/api/runs/{second_id}').json()['status'] == 'running'
        assert client.post(f'/api/runs/{first_id}/resume').status_code == 200
        assert started[2].wait(2)
        assert calls == [first_id, second_id, first_id]
        for run_id in [first_id, second_id]:
            assert client.get(f'/api/runs/{run_id}').json()['status'] == 'running'
            assert (settings.runtime_dir / 'runs' / run_id / 'inventory.json').is_file()
