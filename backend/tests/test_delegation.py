"""Manager-directed follow-ups retain the original investigation guarantees."""
import asyncio
import json
import pytest
from backend.app import prompts
from backend.app.engine import Investigation
from backend.app.models import Plan
from backend.app.store import Store
from backend.tests.test_workflow import FastRuntime


def followup(index=1):
    return {
        "title": f"Check unexpected interaction {index}",
        "hypothesis": f"An unexpected chamber and time interaction explains subset {index}",
        "approach": "Stratify the measured outcomes by chamber and time, then compare cohorts",
        "category": "exploratory",
        "falsification": "Verify whether the interaction disappears within comparable cohorts",
    }


def test_manager_uses_reviewed_results_to_delegate_followup(prepared):
    settings, store, run_id = prepared

    class ReplanningRuntime(FastRuntime):
        calls = []

        async def execute(self, name, instructions, prompt, output_type, reviewer=None):
            payload = json.loads(prompt)
            if instructions == prompts.ANALYST:
                assert set(payload) == {"goal", "objective", "task", "task_id", "output_directory"}
            if reviewer and payload["task"]["title"].startswith("Check unexpected"):
                assert len(payload["peer_findings"]) == 3
                assert payload["finding"]["hypothesis"] == payload["task"]["hypothesis"]
            result = await super().execute(name, instructions, prompt, output_type, reviewer)
            if instructions == prompts.ANALYST:
                result["hypothesis"] = payload["task"]["hypothesis"]
                result["conclusion"] = "Unexpected chamber and time interaction needs a focused check"
            return result

        async def coordinate(self, prompt, delegate):
            payload = await self.investigate(prompt, delegate)
            assert all(b["complete"] for b in payload["delegation_batches"])
            assert sum(t["kind"] == "review" for t in payload["task_updates"]) == 3
            assert sum(t["kind"] == "reconciliation" for t in payload["task_updates"]) == 3
            assert any("Unexpected chamber" in t["result"].get("conclusion", "") for t in payload["task_updates"])
            count = len(self.calls)
            # Replaying an already completed tool call consumes no child calls.
            replay = await delegate.resume_batch(1)
            assert replay["status"] == "completed" and len(self.calls) == count
            assert replay["task_updates"] == []
            result = await delegate([followup()], "Investigate the unexpected interaction in the measured findings")
            assert result["remaining_hypotheses"] == 8
            payload.update(result)
            return await super().coordinate(json.dumps(payload), delegate)

    asyncio.run(Investigation(settings, store, run_id, ReplanningRuntime).execute())
    assert store.run(run_id)["status"] == "completed"
    tasks = store.tasks(run_id)
    assert len(tasks) == 14
    assert all(t["status"] == "completed" and t["attempts"] == 1 for t in tasks)
    added = next(t for t in tasks if t["kind"] == "analysis" and t["title"] == followup()["title"])
    peer = next(t for t in tasks if t["kind"] == "review" and t["payload"]["task"] == followup())
    assert added["agent"] != peer["agent"]
    count = len(ReplanningRuntime.calls)
    asyncio.run(Investigation(settings, store, run_id, ReplanningRuntime).execute())
    assert len(ReplanningRuntime.calls) == count


def test_tool_enforces_initial_batch_immutability_and_total_capacity(prepared):
    settings, store, run_id = prepared

    class PolicyRuntime(FastRuntime):
        calls = []

        async def coordinate(self, prompt, delegate):
            payload = json.loads(prompt)
            rejected = await delegate([followup()], "Attempting to skip required initial planning")
            assert rejected["status"] == "rejected" and not self.calls
            payload = await self.investigate(prompt, delegate)
            initial = self.store.delegation_batches(self.run_id)[0]
            count = len(self.calls)
            changed = [{**initial["specs"][0], "approach": "Silently replace the original method"}]
            assert (await delegate(changed, "Try rewriting an accepted hypothesis"))["status"] == "rejected"
            assert (await delegate([followup(), followup()], "Duplicated proposed hypotheses"))["status"] == "rejected"
            assert len(self.calls) == count
            result = await delegate([followup(i) for i in range(9)], "Investigate nine distinct evidence gaps from the initial results")
            assert result["remaining_hypotheses"] == 0
            count = len(self.calls)
            rejected = await delegate([followup(99)], "Attempt to exceed the overall hypothesis limit")
            assert rejected["status"] == "rejected" and len(self.calls) == count
            assert len(self.store.delegation_batches(self.run_id)) == 2
            payload.update(result)
            return await super().coordinate(json.dumps(payload), delegate)

    asyncio.run(Investigation(settings, store, run_id, PolicyRuntime).execute())
    assert len([t for t in store.tasks(run_id) if t["kind"] == "analysis"]) == 12
    assert all(t["status"] == "completed" for t in store.tasks(run_id))


def test_manager_cannot_finalize_before_required_work(prepared):
    settings, store, run_id = prepared

    class PrematureRuntime(FastRuntime):
        async def coordinate(self, prompt, delegate):
            return {"title": "Premature report", "summary": "No evidence", "markdown": "Skipped all analysts"}

    with pytest.raises(RuntimeError, match="validation"):
        asyncio.run(Investigation(settings, store, run_id, PrematureRuntime).execute())
    tasks = store.tasks(run_id)
    assert next(t for t in tasks if t["kind"] == "report")["status"] == "failed"
    assert next(t for t in tasks if t["kind"] == "plan")["status"] == "failed"
    assert all(t["status"] == "pending" and t["attempts"] == 0 for t in tasks if t["kind"] == "analysis")
    assert not (settings.runtime_dir / "runs" / run_id / "reports" / "report.html").exists()


def test_legacy_run_without_batch_journal_reuses_its_completed_analysis(prepared):
    settings, store, run_id = prepared
    investigation = Investigation(settings, store, run_id, FastRuntime)
    plan = asyncio.run(investigation.task("plan", "plan", "Existing initial plan", "main", {}, prompts.PLANNER, Plan))
    jobs = investigation.analysis_jobs(plan["tasks"])
    asyncio.run(jobs[0][1]())
    completed = {t["id"] for t in store.tasks(run_id) if t["status"] == "completed"}
    # Simulate opening a database created by the original implementation.
    with store.connect() as db:
        db.execute("DROP TABLE delegation_batches")
    store = Store(store.path)
    asyncio.run(Investigation(settings, store, run_id, FastRuntime).execute())
    assert store.run(run_id)["status"] == "completed"
    assert len(store.delegation_batches(run_id)) == 1
    assert all(t["attempts"] == 1 for t in store.tasks(run_id) if t["id"] in completed)


@pytest.mark.parametrize("interruption", ["child_failure", "after_journal", "after_complete"])
def test_followup_recovery_preserves_accepted_work_and_completed_children(prepared, interruption):
    settings, store, run_id = prepared

    class InterruptedRuntime(FastRuntime):
        calls = []
        fail_once = False

        async def coordinate(self, prompt, delegate):
            payload = json.loads(prompt)
            if payload["plan"]["status"] != "completed":
                await self.investigate(prompt, delegate)
                if interruption == "after_journal":
                    self.store.add_delegation_batch(self.run_id, [followup()], "Persist accepted follow-up before registering its task rows")
                else:
                    type(self).fail_once = interruption == "child_failure"
                    await delegate([followup()], "Investigate the unexpected interaction found in the initial results")
                raise RuntimeError("Simulate interrupted main agent")
            assert payload["delegation_batches"][0]["complete"]
            assert payload["delegation_batches"][1]["hypothesis_count"] == 1
            assert self.store.delegation_batches(self.run_id)[1]["specs"] == [followup()]
            return await super().coordinate(prompt, delegate)

    with pytest.raises(RuntimeError):
        asyncio.run(Investigation(settings, store, run_id, InterruptedRuntime).execute())
    completed_ids = {t["id"] for t in store.tasks(run_id) if t["status"] == "completed"}
    assert len(store.delegation_batches(run_id)) == 2
    if interruption == "after_journal":
        assert len([t for t in store.tasks(run_id) if t["kind"] == "analysis"]) == 3
    store.recover()
    store.reset_unfinished(run_id)
    asyncio.run(Investigation(settings, store, run_id, InterruptedRuntime).execute())
    tasks = store.tasks(run_id)
    assert store.run(run_id)["status"] == "completed" and len(tasks) == 14
    assert all(t["attempts"] == 1 for t in tasks if t["id"] in completed_ids)
    assert all(t["status"] == "completed" for t in tasks)
    assert next(t for t in tasks if t["kind"] == "report")["attempts"] == 2
    retried_children = [t for t in tasks if t["kind"] != "report" and t["attempts"] == 2]
    assert len(retried_children) == (1 if interruption == "child_failure" else 0)


def test_cancelling_manager_cancels_active_children_and_preserves_pending_work(prepared):
    settings, store, run_id = prepared

    async def scenario():
        ready, release = asyncio.Event(), asyncio.Event()
        active = set()

        class BlockingRuntime(FastRuntime):
            async def execute(self, name, instructions, prompt, output_type, reviewer=None):
                if output_type.__name__ == "Plan":
                    plan = await super().execute(name, instructions, prompt, output_type, reviewer)
                    plan["tasks"] = [{**plan["tasks"][i % 3], "hypothesis": f"Distinct initial explanation for cohort {i}"} for i in range(9)]
                    return plan
                if instructions == prompts.ANALYST:
                    active.add(name)
                    if len(active) == 3:
                        ready.set()
                    try:
                        await release.wait()
                    finally:
                        active.remove(name)
                return await super().execute(name, instructions, prompt, output_type, reviewer)

        work = asyncio.create_task(Investigation(settings, store, run_id, BlockingRuntime).execute())
        try:
            await asyncio.wait_for(ready.wait(), timeout=2)
            work.cancel()
            with pytest.raises(asyncio.CancelledError):
                await work
            assert not active
            tasks = store.tasks(run_id)
            assert not any(t["status"] == "running" for t in tasks)
            assert sum(t["status"] == "pending" and t["attempts"] == 0 for t in tasks) == 6
            assert sum(t["status"] == "failed" for t in tasks) == 4  # Three children and their manager.
            store.reset_unfinished(run_id)
            release.set()
            await Investigation(settings, store, run_id, BlockingRuntime).execute()
            assert store.run(run_id)["status"] == "completed"
            assert all(t["status"] == "completed" for t in store.tasks(run_id))
        finally:
            release.set()
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)

    asyncio.run(scenario())
