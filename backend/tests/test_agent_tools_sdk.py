"""Real SDK manager loop, nested agent tools and Unix-local execution; no API calls."""
from backend.tests.review_fixtures import review_checks
import asyncio
import json
import os
import re
import shlex
from uuid import uuid4
import pytest
from agents.items import ModelResponse
from agents.models.interface import Model
from agents.sandbox import SandboxAgent
from agents.usage import Usage
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
from backend.app.engine import Investigation
from backend.app.sdk_runtime import SDKRuntime
from backend.tests.test_delegation import followup


def message(value):
    return ResponseOutputMessage(id=uuid4().hex, type="message", role="assistant", status="completed",
        content=[ResponseOutputText(type="output_text", text=json.dumps(value), annotations=[])])


def call(name, arguments):
    return ResponseFunctionToolCall(id=uuid4().hex, call_id=uuid4().hex, name=name,
        arguments=json.dumps(arguments), type="function_call")


def response(output):
    return ModelResponse(output=[output], response_id=uuid4().hex,
        usage=Usage(requests=1, input_tokens=1000, output_tokens=100, total_tokens=1100))


def input_payload(items):
    return json.loads(next(i["content"] for i in items if i.get("role") == "user"))


class ManagerModel(Model):
    model = "gpt-6-sol"

    def __init__(self, replan=True, fail_final_once=False):
        self.calls, self.tool_results, self.replan = 0, [], replan
        self.fail_final_once, self.full_reads = fail_final_once, 0

    async def get_response(self, system_instructions, input, model_settings, tools, output_schema, handoffs, tracing, **kwargs):
        self.calls += 1
        assert output_schema.output_type.__name__ == "Report", "Planning must share the main manager run"
        assert not handoffs, "Main must retain ownership of its conversation"
        assert {"submit_plan", "run_analysts", "resume_batch", "get_evidence", "get_investigation_state"} <= {t.name for t in tools}
        assert model_settings.parallel_tool_calls is False
        payload = input_payload(input)
        results = [json.loads(i["output"]) for i in input if i.get("type") == "function_call_output"]
        if not results:
            if payload["plan"]["status"] != "completed":
                assert model_settings.tool_choice is None, "Initial planning must be able to inspect data before delegation"
                return response(call("submit_plan", {"plan": {"rationale": "Test three competing explanations", "tasks": [
                    {**followup(i), "category": category} for i, category in enumerate(
                        ["data_quality", "alternative", "exploratory"])]}}))
            pending = next((b for b in payload["delegation_batches"] if not b["complete"]), None)
            if pending:
                assert model_settings.tool_choice == "resume_batch"
                return response(call("resume_batch", {"sequence": pending["sequence"]}))
            # A restarted main run receives summaries; fetch the full evidence
            # needed for synthesis without rerunning completed analysts.
            return response(call("get_evidence", {"task_ids": [t["id"] for t in payload["task_summaries"]
                if t["kind"] == "analysis" and t["status"] == "completed"]}))
        latest = results[-1]
        assert latest["status"] == "completed"
        if latest.get("context_mode") == "delta":
            assert "task_ledger" not in latest and "task_summaries" not in latest
            assert all("tasks" not in b for b in latest["delegation_batches"])
            self.tool_results.append(latest)
            if self.replan and len(latest["delegation_batches"]) == 1:
                assert all(t["status"] == "completed" for t in latest["task_updates"])
                assert sum(t["kind"] == "review" for t in latest["task_updates"]) == 3
                assert any("Unexpected interaction" in t["result"].get("conclusion", "") for t in latest["task_updates"])
                return response(call("run_analysts", {"tasks": [followup(50)],
                    "rationale": "Test the unexpected interaction reported by the analyst tools"}))
            assert all(b["complete"] for b in latest["delegation_batches"])
        else:
            assert latest["tasks"] and all(t["result"]["evidence"] for t in latest["tasks"])
            self.full_reads += 1
        if self.fail_final_once:
            self.fail_final_once = False
            raise RuntimeError("Scripted synthesis model failure")
        return response(message({"title": "Reviewed investigation", "summary": "Main retained control and inspected reviewed evidence",
            "markdown": "Scripted integration test; no scientific inference is established."}))

    async def stream_response(self, *args, **kwargs):
        raise NotImplementedError
        yield


class AnalystModel(Model):
    model = "gpt-6-luna"

    def __init__(self, fail_once=False):
        self.calls, self.commands, self.fail_once, self.peer_reads = 0, 0, fail_once, 0

    async def get_response(self, system_instructions, input, model_settings, tools, output_schema, handoffs, tracing, **kwargs):
        self.calls += 1
        assert not handoffs, "Analysts and reviewers must run directly as tools"
        if self.fail_once and output_schema.output_type.__name__ == "Finding":
            self.fail_once = False
            raise RuntimeError("Scripted transient model failure")
        payload = input_payload(input)
        outputs = [i.get("output", "") for i in input if i.get("type") == "function_call_output"]
        if any("Process exited with code 0\nOutput:\nCHECK_OK" in out for out in outputs):
            artifact = f'{payload["output_directory"]}/workspace.json'
            evidence = {"source": "data/yield_*.csv", "observation": "336 rows reproduced",
                "method": artifact, "supports": True}
            if output_schema.output_type.__name__ == "Review":
                return response(message({**review_checks(evidence), "verdict": "agree", "summary": "Independently recomputed row count",
                    "reproduced_checks": [evidence], "contradictions": [], "required_followup": []}))
            assert "all_independent_findings" not in payload
            return response(message({"hypothesis": payload["task"]["hypothesis"],
                "conclusion": "Unexpected interaction warrants a focused follow-up", "assessment": "inconclusive",
                "evidence": [evidence], "counter_evidence": [], "limitations": ["Scripted model"],
                "alternatives": [], "artifacts": [artifact]}))
        if outputs and "Process running with session ID" in outputs[-1]:
            session_id = int(re.search(r"Process running with session ID (\d+)", outputs[-1])[1])
            return response(call("write_stdin", {"session_id": session_id, "chars": "", "yield_time_ms": 10000}))
        if "peer_findings" in payload:
            assert any(t.name == "get_peer_evidence" for t in tools)
            retrieved = [json.loads(out) for out in outputs if "\"tasks\"" in out]
            if not retrieved and payload["peer_findings"]:
                return response(call("get_peer_evidence", {"task_ids": [payload["peer_findings"][0]["id"]]}))
            if retrieved:
                assert retrieved[-1]["status"] == "completed"
                assert retrieved[-1]["tasks"][0]["id"] == payload["peer_findings"][0]["id"]
                assert retrieved[-1]["tasks"][0]["result"]["evidence"]
                self.peer_reads += 1
        else:
            assert not any(t.name == "get_peer_evidence" for t in tools)
        assert all("tasks" in json.loads(out) for out in outputs), outputs
        self.commands += 1
        script = (
            "import csv,json,os,pathlib; assert 'OPENAI_API_KEY' not in os.environ; "
            "assert not pathlib.Path('peer_artifacts').exists(); "
            "files=sorted(pathlib.Path('data').glob('yield_*.csv')); assert len(files)==4; rows=[r for p in files for r in csv.DictReader(p.open())]; assert len(rows)==336; assert sum(bool(r['lot_id']) for r in rows)==336; "
            f"out=pathlib.Path({payload['output_directory']!r}); out.mkdir(parents=True,exist_ok=True); "
            "(out/'workspace.json').write_text(json.dumps({'cwd':str(pathlib.Path.cwd()),'rows':len(rows),'identified_rows':sum(bool(r['lot_id']) for r in rows)})); "
            "print('CHECK_OK')"
        )
        return response(call("exec_command", {"cmd": "python -c " + shlex.quote(script), "login": False, "yield_time_ms": 10000}))

    async def stream_response(self, *args, **kwargs):
        raise NotImplementedError
        yield


@pytest.mark.parametrize("retry_stage", [None, "analysis", "synthesis"])
def test_real_manager_calls_agent_tools_replans_and_preserves_workspace_and_usage(prepared, monkeypatch, retry_stage):
    settings, store, run_id = prepared
    monkeypatch.setenv("PATH", os.environ["PATH"])
    monkeypatch.setenv("OPENAI_API_KEY", "host-sentinel-not-a-real-key")
    manager, analyst = ManagerModel(fail_final_once=retry_stage == "synthesis"), AnalystModel(fail_once=retry_stage == "analysis")
    settings = settings.model_copy(update={"openai_main_model": manager, "openai_analyst_model": analyst,
        "openai_api_key": "unused-scripted-model"})
    request = store.run(run_id)["request"]
    request["mode"] = "live"
    with store.connect() as db:
        db.execute("UPDATE runs SET request=? WHERE id=?", (json.dumps(request), run_id))
    agent_tools = []
    original = SandboxAgent.as_tool

    def record_as_tool(self, *args, **kwargs):
        agent_tools.append((self.name, kwargs["hooks"].task["id"]))
        assert kwargs["max_turns"] == settings.max_agent_turns
        assert kwargs["run_config"].sandbox.session is not None
        assert kwargs["failure_error_function"] is None
        return original(self, *args, **kwargs)

    monkeypatch.setattr(SandboxAgent, "as_tool", record_as_tool)
    completed_ids = set()
    if retry_stage:
        with pytest.raises(RuntimeError):
            asyncio.run(Investigation(settings, store, run_id, SDKRuntime).execute())
        completed_ids = {t["id"] for t in store.tasks(run_id) if t["status"] == "completed"}
        assert len(completed_ids) == (3 if retry_stage == "analysis" else 9)
        if retry_stage == "analysis":
            assert not any(t["kind"] == "review" for t in store.tasks(run_id))
        assert not any("Scripted transient" in e["message"] for e in store.events(run_id))
        store.reset_unfinished(run_id)
    asyncio.run(Investigation(settings, store, run_id, SDKRuntime).execute())
    assert store.run(run_id)["status"] == "completed"
    tasks = store.tasks(run_id)
    assert len([t for t in tasks if t["kind"] == "analysis"]) == 4
    assert len([t for t in tasks if t["kind"] == "review"]) == 4
    assert not any(t["kind"] == "reconciliation" for t in tasks)
    assert all(t["attempts"] == 1 for t in tasks if t["id"] in completed_ids)
    assert len(agent_tools) == 8 + int(retry_stage == "analysis") and analyst.commands == 8
    assert analyst.peer_reads == 4
    assert manager.full_reads == int(retry_stage == "synthesis")
    # Two batches now need submit-plan, follow-up and synthesis: three main
    # model steps instead of the former plan + dispatch + follow-up + synthesis.
    assert manager.calls == 3 + {None: 0, "analysis": 1, "synthesis": 2}[retry_stage]
    assert len(manager.tool_results) == 2 and manager.tool_results[-1]["remaining_hypotheses"] == 8
    first, second = manager.tool_results
    assert {t["id"] for t in first["task_updates"]}.isdisjoint(t["id"] for t in second["task_updates"])
    assert len(first["artifact_context"]["artifacts"]) == (4 if retry_stage == "analysis" else 6)
    assert len(second["artifact_context"]["artifacts"]) == 2
    root = settings.runtime_dir / "runs" / run_id / "workspaces"
    for task in tasks:
        if task["kind"] not in {"analysis", "review"}:
            continue
        path = root / task["agent"] / "output" / task["id"] / "workspace.json"
        assert json.loads(path.read_text()) == {"cwd": str(root / task["agent"]), "rows": 336, "identified_rows": 336}
        assert (root / "main" / "peer_artifacts" / path.relative_to(root)).exists()
        assert not (root / "main" / "output" / task["id"] / "workspace.json").exists()
    usage = store.usage_summary(run_id, include_calls=True)
    assert usage["coverage"] == ("partial" if retry_stage else "recorded")
    assert usage["unavailable_calls"] == int(bool(retry_stage))
    assert usage["model_calls"] == manager.calls + analyst.calls  # Nested usage is not counted twice.
    assert usage["by_agent"][0]["model_calls"] == manager.calls
    assert next(p for p in usage["by_phase"] if p["phase"] == "plan")["model_calls"] == 1
    assert next(p for p in usage["by_phase"] if p["phase"] == "report")["model_calls"] == 2 + {None: 0, "analysis": 1, "synthesis": 2}[retry_stage]
    assert sum(a["model_calls"] for a in usage["by_agent"][1:]) == analyst.calls
    task_by_id = {t["id"]: t for t in tasks}
    assert all(c["agent"] == "main" for c in usage["calls"] if task_by_id[c["task_id"]]["kind"] in {"plan", "report"})
    assert all(c["agent"] != "main" for c in usage["calls"] if task_by_id[c["task_id"]]["kind"] in {"analysis", "review"})
    assignments = [e for e in store.events(run_id) if e["kind"] == "review_assignment"]
    assert len(assignments) == 4
    assert all(e["data"]["from"] != e["data"]["to"] for e in assignments)
    assert not any(e["kind"] == "handoff" for e in store.events(run_id))
    review_calls = [c for c in usage["calls"] if task_by_id[c["task_id"]]["kind"] == "review"]
    assert all(c["agent"] == task_by_id[c["task_id"]]["agent"] for c in review_calls)
    # Each review needs a peer-evidence read, sandbox command and final result;
    # the former fourth step solely for routing has been removed.
    assert len(review_calls) == 12
    before = manager.calls + analyst.calls
    asyncio.run(Investigation(settings, store, run_id, SDKRuntime).execute())
    assert manager.calls + analyst.calls == before


@pytest.mark.parametrize("cancel", [False, True])
def test_manager_wait_budget_and_cancellation(prepared, monkeypatch, cancel):
    settings, store, run_id = prepared
    monkeypatch.setenv("PATH", os.environ["PATH"])
    model = ManagerModel(replan=False)
    settings = settings.model_copy(update={"openai_main_model": model, "agent_timeout_seconds": .15,
        "openai_api_key": "unused-scripted-model"})

    async def scenario():
        runtime = SDKRuntime(settings, store, run_id, store.run(run_id)["request"])
        entered, stopped = asyncio.Event(), asyncio.Event()

        class WaitingDelegate:
            def active_task(self):
                return None

            async def resume_batch(self, sequence):
                entered.set()
                try:
                    await asyncio.sleep(1 if cancel else .3)
                    return {"status": "completed", "context_mode": "delta", "task_updates": [],
                        "delegation_batches": [{"complete": True}]}
                finally:
                    stopped.set()

        batch = {"sequence": 1, "complete": False}
        work = asyncio.create_task(runtime.coordinate(json.dumps({"plan": {"status": "completed"},
            "delegation_batches": [batch]}), WaitingDelegate()))
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            if cancel:
                work.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await work
            else:
                result = await asyncio.wait_for(work, timeout=2)
                assert result["title"] == "Reviewed investigation"
            assert stopped.is_set()
            assert store.usage_summary(run_id)["in_progress_calls"] == 0
        finally:
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
            await runtime.close()

    asyncio.run(scenario())


def test_combined_manager_keeps_separate_planning_and_reporting_time_budgets(prepared, monkeypatch):
    settings, store, run_id = prepared
    monkeypatch.setenv("PATH", os.environ["PATH"])

    class DelayedModel(ManagerModel):
        async def get_response(self, *args, **kwargs):
            await asyncio.sleep(.23)
            return await super().get_response(*args, **kwargs)

    model = DelayedModel(replan=False)
    settings = settings.model_copy(update={"openai_main_model": model, "agent_timeout_seconds": .35,
        "openai_api_key": "unused-scripted-model"})

    async def scenario():
        plan = store.ensure_task(run_id, "plan", "plan", "Inspect and plan", "main", {})
        report = store.ensure_task(run_id, "report", "report", "Assess and synthesize", "main", {})
        assert store.claim(plan["id"]) and store.claim(report["id"])
        runtime = SDKRuntime(settings, store, run_id, store.run(run_id)["request"])

        class PhaseDelegate:
            def active_task(self):
                row = store.task(plan["id"])
                return row if row["status"] != "completed" else store.task(report["id"])

            async def submit_plan(self, proposal):
                store.complete(plan["id"], proposal)
                await asyncio.sleep(.4)
                return {"status": "completed", "context_mode": "delta", "task_updates": [],
                    "delegation_batches": [{"complete": True}]}

        try:
            result = await runtime.coordinate(json.dumps({"plan": {"status": "running"}, "delegation_batches": []}), PhaseDelegate())
            assert result["title"] == "Reviewed investigation" and model.calls == 2
        finally:
            await runtime.close()

    asyncio.run(scenario())
