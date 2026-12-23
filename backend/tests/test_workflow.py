from backend.tests.review_fixtures import review_checks
import asyncio
import json
import pytest
from backend.app.demo import DemoRuntime
from backend.app.engine import Investigation
from backend.app.models import Finding
from backend.app.workspace import safe_file, snapshot, source_folder


class FastRuntime(DemoRuntime):
    calls = []
    fail_once = False

    async def execute(self, name, instructions, prompt, output_type, reviewer=None):
        self.calls.append((name, output_type.__name__, reviewer))
        if output_type.__name__ == "Finding" and type(self).fail_once:
            type(self).fail_once = False
            raise RuntimeError("Deliberate failure")
        # Avoid wall-clock delay without patching asyncio globally.
        if output_type.__name__ == "Plan":
            return {"rationale": "Test diverse hypotheses", "tasks": [{"title": title, "hypothesis": hypothesis, "category": category, "approach": "Recompute the measured outcome by cohort", "falsification": "Verify that the predicted pattern is absent"} for title, hypothesis, category in [("Check quality", "Measurement differences may explain the change", "data_quality"), ("Test alternative", "Product composition may explain the change", "alternative"), ("Explore parameters", "An unknown interaction may explain the change", "exploratory")]]}
        if output_type.__name__ == "Finding":
            return {"hypothesis": "A competing explanation", "conclusion": "Insufficient evidence", "assessment": "inconclusive", "evidence": [], "counter_evidence": [], "limitations": ["Test data"], "alternatives": [], "artifacts": []}
        if output_type.__name__ == "Review":
            assert name != reviewer
            self.store.event(self.run_id, reviewer, "review_assignment", "test peer review assignment", {"from": name, "to": reviewer})
            return {**review_checks({"source": "test", "observation": "Synthetic sensitivity result", "method": "Test fixture", "supports": True}, changed=True), "verdict": "challenge", "summary": "Needs a further check", "reproduced_checks": [{"source": "test", "observation": "Synthetic baseline reproduced", "method": "Test fixture", "supports": True}], "contradictions": [], "required_followup": ["Discriminating comparison"]}
        return {"title": "Test report", "summary": "Uncertainty is preserved", "markdown": "## Findings\n\nNo causal inference established. <script>alert(1)</script> [bad](javascript:alert(1))"}

    async def close(self):
        pass


def test_checkpointed_pipeline_and_resume(prepared):
    settings, store, run_id = prepared
    FastRuntime.calls = []
    asyncio.run(Investigation(settings, store, run_id, FastRuntime).execute())
    assert store.run(run_id)["status"] == "completed"
    tasks = store.tasks(run_id)
    assert len(tasks) == 11  # plan + 3 analyses + 3 peer reviews + 3 resolutions + report
    assert all(t["status"] == "completed" and t["attempts"] == 1 for t in tasks)
    assert all(t["result"]["assessment"] == "inconclusive" for t in tasks if t["kind"] == "analysis")
    # Matching calculations still require reconciliation when an assumption
    # changes the conclusion, without a separate cross-hypothesis contradiction.
    for task in tasks:
        if task["kind"] == "reconciliation":
            review = task["payload"]["review"]
            assert review["calculation_status"] == "reproduced"
            assert review["conclusion_status"] == "assumption_sensitive"
            assert review["assumption_checks"][0]["conclusion_changed"] is True
            assert review["contradictions"] == []
    first_review = next(i for i, c in enumerate(FastRuntime.calls) if c[1] == "Review")
    assert sum(c[1] == "Finding" for c in FastRuntime.calls[:first_review]) == 3
    assert len([c for c in FastRuntime.calls if c[1] == "Review" and c[0] != c[2]]) == 3
    calls = len(FastRuntime.calls)
    asyncio.run(Investigation(settings, store, run_id, FastRuntime).execute())
    assert len(FastRuntime.calls) == calls
    assert all(t["attempts"] == 1 for t in store.tasks(run_id))
    page = (settings.runtime_dir / "runs" / run_id / "reports" / "report.html").read_text()
    assert "<script>" not in page and 'href="javascript:' not in page
    assert "DEMO" in page and "Task and review audit" in page
    exported = json.loads((settings.runtime_dir / "runs" / run_id / "reports" / "evidence.json").read_text())
    assert all(t["result"]["assumption_checks"][0]["conclusion_changed"] is True
        for t in exported["tasks"] if t["kind"] == "review")


@pytest.mark.parametrize("verdicts, expected_resolutions", [
    (["agree", "agree", "agree"], 0),
    (["agree", "challenge", "inconclusive"], 2),
])
def test_reconciliation_only_runs_for_unresolved_reviews(prepared, verdicts, expected_resolutions):
    class ReviewRuntime(FastRuntime):
        async def execute(self, name, instructions, prompt, output_type, reviewer=None):
            if output_type.__name__ != "Review":
                return await super().execute(name, instructions, prompt, output_type, reviewer)
            title = json.loads(prompt)["task"]["title"]
            index = ["Check quality", "Test alternative", "Explore parameters"].index(title)
            verdict = verdicts[index]
            return {
                **review_checks({"source": "test", "observation": "Synthetic sensitivity result", "method": "Test fixture", "supports": True}, changed=verdict == "challenge"),
                "verdict": verdict,
                "summary": "Checks reproduced" if verdict == "agree" else "A further check is needed",
                "reproduced_checks": [{
                    "source": "data/example.csv", "observation": "Test comparison reproduced",
                    "method": "Test runtime", "supports": True,
                }],
                "contradictions": [],
                "required_followup": [] if verdict == "agree" else ["Recheck missing values"],
            }

    settings, store, run_id = prepared
    asyncio.run(Investigation(settings, store, run_id, ReviewRuntime).execute())
    tasks = store.tasks(run_id)
    assert store.run(run_id)["status"] == "completed"
    assert len([t for t in tasks if t["kind"] == "review"]) == 3
    resolutions = [t for t in tasks if t["kind"] == "reconciliation"]
    assert len(resolutions) == expected_resolutions
    assert all(t["payload"]["review"]["verdict"] != "agree" for t in resolutions)
    assert all(t["status"] == "completed" for t in tasks)


def test_failure_keeps_completed_sibling_results(prepared):
    settings, store, run_id = prepared
    FastRuntime.calls = []
    FastRuntime.fail_once = True
    with pytest.raises(RuntimeError):
        asyncio.run(Investigation(settings, store, run_id, FastRuntime).execute())
    before = store.tasks(run_id)
    completed_ids = {t["id"] for t in before if t["status"] == "completed"}
    assert len(completed_ids) == 3
    store.reset_unfinished(run_id)
    asyncio.run(Investigation(settings, store, run_id, FastRuntime).execute())
    assert store.run(run_id)["status"] == "completed"
    assert all(t["attempts"] == 1 for t in store.tasks(run_id) if t["id"] in completed_ids)
    # Resume restarts the unfinished manager run as well as the failed analyst;
    # completed child checkpoints are never re-executed.
    assert sorted(t["kind"] for t in store.tasks(run_id) if t["attempts"] == 2) == ["analysis", "report"]


def test_atomic_claim_and_recovery(prepared):
    settings, store, run_id = prepared
    t = store.ensure_task(run_id, "unique", "analysis", "A check", "analyst-1", {})
    assert store.claim(t["id"])
    assert not store.claim(t["id"])
    duplicate = store.ensure_task(run_id, "unique", "analysis", "A check", "analyst-1", {})
    assert duplicate["id"] == t["id"]
    store.set_run(run_id, "running", "Analysis")
    store.recover()
    assert store.run(run_id)["status"] == "interrupted"
    assert store.task(t["id"])["status"] == "pending"
    assert store.claim(t["id"])
    store.complete(t["id"], {"assessment": "refuted"})
    store.reset_unfinished(run_id)
    assert not store.claim(t["id"])


def test_input_and_artifact_boundaries(settings, tmp_path):
    settings = settings.model_copy(update={"data_root": tmp_path})
    data = tmp_path / "data"
    data.mkdir()
    (data / "data.csv").write_text("x\n1")
    (data / ".env").write_text("SECRET=never-copy")
    (data / "secret.txt").symlink_to(data / ".env")
    request = {"data_folder": "data", "skills": ["scientific-inquiry"]}
    result = snapshot(settings, "boundary-test", request)
    assert [r["path"] for r in result] == ["data.csv"]
    assert len(result[0]["sha256"]) == 64
    (data / "data.csv").write_text("x\n999")
    assert snapshot(settings, "boundary-test", request) == result
    with pytest.raises(ValueError):
        source_folder(settings, "/etc")
    with pytest.raises(ValueError):
        safe_file(data, "../data/.env/../../etc/passwd")
    with pytest.raises(ValueError):
        safe_file(data, "secret.txt")


def test_nine_tasks_advance_independently_and_preserve_phase_order(prepared):
    from backend.app import prompts

    settings, store, run_id = prepared
    FastRuntime.calls = []

    async def scenario():
        release_slow_agents = asyncio.Event()
        fast_agent_finished = asyncio.Event()
        starts = {f"analyst-{i}": [] for i in range(1, 4)}
        active = {}
        finished = set()

        class ControlledRuntime(FastRuntime):
            async def execute(self, name, instructions, prompt, output_type, reviewer=None):
                payload = json.loads(prompt)
                if output_type.__name__ == "Plan":
                    base = await super().execute(name, instructions, prompt, output_type, reviewer)
                    base["tasks"] = [{**base["tasks"][i % 3],
                        "title": f"Check hypothesis {i + 1}",
                        "hypothesis": f"Independent explanation for observed slice {i + 1}",
                    } for i in range(9)]
                    return base
                owner = reviewer or name
                active[owner] = active.get(owner, 0) + 1
                assert active[owner] == 1, "An analyst must execute only one queued job at a time"
                assert sum(active.values()) <= 3
                try:
                    if instructions == prompts.ANALYST:
                        title = payload["task"]["title"]
                        starts[name].append(title)
                        if name != "analyst-2":
                            await release_slow_agents.wait()
                    elif output_type.__name__ == "Review":
                        assert len(finished) == 9, "Peer review must wait for all independent findings"
                        assert payload["finding"]["hypothesis"] == payload["task"]["title"]
                        assert [f["hypothesis"] for f in payload["peer_findings"]] == [
                            f"Check hypothesis {i + 1}" for i in range(9)
                            if f"Check hypothesis {i + 1}" != payload["task"]["title"]]
                        assert all(f["details_available"] for f in payload["peer_findings"])
                    result = await super().execute(name, instructions, prompt, output_type, reviewer)
                    if instructions == prompts.ANALYST:
                        result["hypothesis"] = title
                        finished.add(title)
                        if name == "analyst-2" and len(starts[name]) == 3:
                            fast_agent_finished.set()
                    return result
                finally:
                    active[owner] -= 1

        investigation = Investigation(settings, store, run_id, ControlledRuntime)
        workflow = asyncio.create_task(investigation.execute())
        try:
            await asyncio.wait_for(fast_agent_finished.wait(), timeout=2)
            assert starts["analyst-2"] == ["Check hypothesis 2", "Check hypothesis 5", "Check hypothesis 8"]
            assert starts["analyst-1"] == ["Check hypothesis 1"]
            assert starts["analyst-3"] == ["Check hypothesis 3"]
            ledger = store.tasks(run_id)
            analyses = [task for task in ledger if task["kind"] == "analysis"]
            assert len(analyses) == 9  # All queues are visible to the main agent/UI.
            assert sum(t["status"] == "completed" for t in analyses) == 3
            assert sum(t["status"] == "running" for t in analyses) == 2
            assert sum(t["status"] == "pending" and t["attempts"] == 0 for t in analyses) == 4
            assert not any(t["kind"] == "review" for t in ledger)
        finally:
            release_slow_agents.set()
            await asyncio.wait_for(workflow, timeout=2)
        assert starts["analyst-1"] == ["Check hypothesis 1", "Check hypothesis 4", "Check hypothesis 7"]
        assert starts["analyst-3"] == ["Check hypothesis 3", "Check hypothesis 6", "Check hypothesis 9"]
        assert all(value == 0 for value in active.values())
        assert store.run(run_id)["status"] == "completed"
        assert len(store.tasks(run_id)) == 29  # plan + 9 analyses/reviews/resolutions + report
        assert all(t["status"] == "completed" for t in store.tasks(run_id))
        calls = len(FastRuntime.calls)
        await Investigation(settings, store, run_id, ControlledRuntime).execute()
        assert len(FastRuntime.calls) == calls, "Resume must reuse completed queue results"

    asyncio.run(scenario())


def test_cancelling_queues_leaves_unstarted_work_pending(prepared):
    settings, store, run_id = prepared

    async def scenario():
        all_workers_started = asyncio.Event()
        block = asyncio.Event()
        started = set()

        class BlockingRuntime(FastRuntime):
            async def execute(self, name, instructions, prompt, output_type, reviewer=None):
                started.add(name)
                if len(started) == 3:
                    all_workers_started.set()
                await block.wait()
                return await super().execute(name, instructions, prompt, output_type, reviewer)

        investigation = Investigation(settings, store, run_id, BlockingRuntime)
        jobs = [investigation.queued_task(f"cancel:{i}", "analysis", f"Queued check {i}",
            f"analyst-{i % 3 + 1}", {"task": {"hypothesis": f"Check {i}"}}, "Investigate", Finding)
            for i in range(9)]
        work = asyncio.create_task(investigation.batch(jobs))
        await asyncio.wait_for(all_workers_started.wait(), timeout=2)
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
        tasks = store.tasks(run_id)
        assert len(tasks) == 9
        assert sum(t["status"] == "failed" and t["attempts"] == 1 for t in tasks) == 3
        assert sum(t["status"] == "pending" and t["attempts"] == 0 for t in tasks) == 6
        assert not any(t["status"] == "running" for t in tasks)
        store.reset_unfinished(run_id)
        block.set()
        await investigation.batch(jobs)
        assert all(t["status"] == "completed" for t in store.tasks(run_id))
        assert sum(t["attempts"] == 2 for t in store.tasks(run_id)) == 3

    asyncio.run(scenario())
