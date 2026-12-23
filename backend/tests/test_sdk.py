"""Run the real SDK and real Unix-local tools with a directly assigned reviewer.
No OpenAI requests or API credentials are needed.
"""
from backend.tests.review_fixtures import review_checks
import asyncio
import json
import re
import os
import pytest
from uuid import uuid4
from agents.items import ModelResponse
from agents.models.interface import Model
from agents.usage import Usage, InputTokensDetails
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
from backend.app.models import Review
from backend.app.sdk_runtime import SDKRuntime


class ScriptedModel(Model):
    def __init__(self):
        self.model = "gpt-6-luna"
        self.calls = 0
        self.tool_output = ""
        self.saw_skills = False
        self.exec_count = 0

    async def get_response(self, system_instructions, input, model_settings, tools, output_schema, handoffs, tracing, **kwargs):
        self.calls += 1
        self.saw_skills |= "scientific-inquiry" in (system_instructions or "")
        assert not handoffs, "Review must not invoke SDK handoffs or an author-side routing model"
        if any(item.get("type") == "function_call_output" and "Process exited with code 0\nOutput:\nWORKSPACE_OK" in str(item.get("output")) for item in input):
            self.tool_output = json.dumps(input)
            report = {**review_checks({"source": "output/verified.txt", "observation": "336 records with and without excluding missing lot identifiers", "method": "pd.read_csv, len(df), and df.lot_id.notna().sum() in reviewer workspace", "supports": True}), "verdict": "agree", "summary": "Real sandbox command executed", "reproduced_checks": [{"source": "data/yield_*.csv", "observation": "336 lot records", "method": "pd.read_csv and len(df) executed in reviewer workspace", "supports": True}], "contradictions": [], "required_followup": []}
            output = ResponseOutputMessage(id=uuid4().hex, type="message", role="assistant", status="completed", content=[ResponseOutputText(type="output_text", text=json.dumps(report), annotations=[])])
        elif input[-1].get("type") == "function_call_output" and "Process running with session ID" in input[-1].get("output", ""):
            session_id = int(re.search(r"Process running with session ID (\d+)", input[-1]["output"])[1])
            output = ResponseFunctionToolCall(id=uuid4().hex, call_id=uuid4().hex, name="write_stdin", arguments=json.dumps({"session_id": session_id, "chars": "", "yield_time_ms": 10000}), type="function_call")
        else:
            if input[-1].get("type") == "function_call_output":
                assert "Process exited with code" not in input[-1].get("output", ""), input[-1]
            self.exec_count += 1
            assert any(t.name == "exec_command" for t in tools)
            command = "python -c \"import os,pathlib; import pandas as pd; import scipy.stats; import matplotlib.pyplot as plt; assert 'OPENAI_API_KEY' not in os.environ; df=pd.concat([pd.read_csv(p) for p in sorted(pathlib.Path('data').glob('yield_*.csv'))], ignore_index=True); assert len(df)==336; assert df.lot_id.notna().sum()==336; df.groupby('chamber').passed.sum().plot.bar(); plt.savefig('output/chambers.png'); pathlib.Path('output/verified.txt').write_text(str(pathlib.Path.cwd())); print('WORKSPACE_OK')\""
            output = ResponseFunctionToolCall(id=uuid4().hex, call_id=uuid4().hex, name="exec_command", arguments=json.dumps({"cmd": command, "login": False, "yield_time_ms": 10000}), type="function_call")
        return ModelResponse(output=[output], usage=Usage(requests=1, input_tokens=1000,
            input_tokens_details=InputTokensDetails(cached_tokens=200, cache_write_tokens=300),
            output_tokens=100, total_tokens=1100), response_id=uuid4().hex)

    async def stream_response(self, *args, **kwargs):
        raise NotImplementedError
        yield


def test_real_sdk_direct_review_uses_peer_workspace_and_no_host_key(prepared, monkeypatch):
    settings, store, run_id = prepared
    monkeypatch.setenv("PATH", os.environ["PATH"])
    monkeypatch.setenv("OPENAI_API_KEY", "host-sentinel-not-a-real-key")
    model = ScriptedModel()
    settings = settings.model_copy(update={"openai_main_model": model, "openai_analyst_model": model, "openai_api_key": "unused-scripted-model"})

    async def check():
        runtime = SDKRuntime(settings, store, run_id, store.run(run_id)["request"])
        try:
            result = await runtime.execute("analyst-1", "Independently review the original dataset", "Review the calculation", Review, reviewer="analyst-2")
            assert result["verdict"] == "agree"
            assert set(runtime.sessions) == {"analyst-2"}
            root = settings.runtime_dir / "runs" / run_id / "workspaces"
            marker = root / "analyst-2" / "output" / "verified.txt"
            assert marker.exists(), model.tool_output
            assert marker.read_text() == str(root / "analyst-2")
            assert (root / "analyst-2" / "output" / "chambers.png").stat().st_size > 1000
            assert not (root / "analyst-1" / "output" / "verified.txt").exists()
            context = await runtime.synthesis_context()
            assert any(item["path"].endswith("verified.txt") for item in context["artifacts"])
            assert (root / "main" / "peer_artifacts" / "analyst-2" / "output" / "verified.txt").exists()
        finally:
            await runtime.close()
    asyncio.run(check())
    assert model.calls >= 2 and model.exec_count == 1 and model.saw_skills
    assert (settings.runtime_dir / "runs" / run_id / "workspaces" / "analyst-2" / "output" / "verified.txt").exists()
    assert "WORKSPACE_OK" in model.tool_output
    events = store.events(run_id)
    assert not any(e["kind"] == "handoff" for e in events)
    assignment = next(e for e in events if e["kind"] == "review_assignment")
    assert assignment["agent"] == "analyst-2" and assignment["data"] == {"from": "analyst-1", "to": "analyst-2"}
    usage = store.usage_summary(run_id, include_calls=True)
    assert usage["model_calls"] == model.calls
    assert usage["known_cost_usd"] > 0
    assert usage["by_agent"][1]["model_calls"] == 0  # No author-side routing invocation.
    assert usage["by_agent"][2]["model_calls"] == model.calls
    assert all(call["agent"] == "analyst-2" for call in usage["calls"])
    assert all(c["pricing"]["model"] == "gpt-6-luna" for c in usage["calls"])


def test_role_models_are_used_for_agents_and_direct_reviewer(prepared, monkeypatch):
    settings, store, run_id = prepared
    monkeypatch.setenv("PATH", os.environ["PATH"])
    settings = settings.model_copy(update={"openai_main_model": "gpt-6-sol", "openai_analyst_model": "gpt-6-luna"})

    async def check():
        runtime = SDKRuntime(settings, store, run_id, store.run(run_id)["request"])
        try:
            main = await runtime.agent("main", "Plan the investigation", Review)
            analyst = await runtime.agent("analyst-1", "Investigate", Review)
            assert main.model == "gpt-6-sol"
            assert analyst.model == "gpt-6-luna"

            invocations = []

            async def inspect_reviewer(agent, session, prompt, output_type):
                invocations.append(agent.name)
                assert agent.name == "analyst-2" and agent.model == "gpt-6-luna"
                assert agent.handoffs == [] and agent.model_settings.tool_choice is None
                assert session is runtime.sessions["analyst-2"]
                return {"reviewer": "verified"}

            monkeypatch.setattr(runtime, "_run", inspect_reviewer)
            assert await runtime.execute("analyst-1", "Review", "Review the result", Review, reviewer="analyst-2") == {"reviewer": "verified"}
            assert invocations == ["analyst-2"]
            with pytest.raises(ValueError, match="different analyst"):
                await runtime.execute("analyst-1", "Review", "Review the result", Review, reviewer="analyst-1")
            assert invocations == ["analyst-2"]
        finally:
            await runtime.close()

    asyncio.run(check())
