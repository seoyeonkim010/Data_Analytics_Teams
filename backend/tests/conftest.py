import pytest
from backend.app.config import ROOT, Settings
from backend.app.models import RunRequest
from backend.app.store import Store
from backend.app.workspace import snapshot


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, data_root=ROOT, runtime_dir=tmp_path / "runtime", openai_api_key="", agent_timeout_seconds=30)


@pytest.fixture
def prepared(settings):
    store = Store(settings.runtime_dir / "test.sqlite3")
    request = RunRequest(goal="Investigate the synthetic yield change", mode="demo").model_dump()
    run_id = store.create_run(request)
    snapshot(settings, run_id, request)
    return settings, store, run_id
