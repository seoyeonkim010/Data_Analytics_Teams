"""Cost optimizations retain full evidence, scope boundaries and recovery."""
import asyncio
import json
import pytest
from backend.app import prompts
from backend.app.delegation import AnalystDelegation
from backend.app.engine import Investigation
from backend.app.evidence import read_evidence, task_summary
from backend.app.models import Plan
from backend.tests.test_delegation import followup
from backend.tests.test_workflow import FastRuntime


def long_finding(hypothesis="A testable explanation"):
    return {
        "hypothesis": hypothesis,
        "conclusion": "A measured association requires careful checks. " * 50,
        "assessment": "inconclusive",
        "evidence": [{"source": "data/yield_*.csv: chamber, product, time",
            "observation": f"Measured comparison {i}: " + "quantitative evidence " * 80,
            "method": "Reproducible verification details " * 30, "supports": i % 2 == 0} for i in range(5)],
        "counter_evidence": ["Potential counter-evidence " * 30] * 3,
        "limitations": ["A documented limitation " * 30] * 3,
        "alternatives": ["An alternative explanation"], "artifacts": [],
    }


def completed_task(store, run_id, key, result):
    row = store.ensure_task(run_id, key, "analysis", "Inspect a measured comparison", "analyst-1", {})
    assert store.claim(row["id"])
    store.complete(row["id"], result)
    return store.task(row["id"])


def test_lossy_index_is_bounded_and_full_evidence_is_scoped(prepared):
    _, store, run_id = prepared
    finding = long_finding()
    row = completed_task(store, run_id, "analysis:one", finding)
    other = completed_task(store, run_id, "analysis:two", finding)
    summary = task_summary(row)
    assert summary["summary_truncated"] and summary["details_available"]
    assert summary["evidence_count"] == 5 and len(summary["evidence_preview"]) == 2
    assert len(json.dumps(summary)) < len(json.dumps(finding)) / 4
    result = read_evidence(store, run_id, [row["id"]], {row["id"]})
    assert result["tasks"][0]["result"] == finding
    assert read_evidence(store, run_id, [other["id"]], {row["id"]})["status"] == "rejected"
    assert read_evidence(store, run_id, [row["id"], other["id"]], {row["id"]})["status"] == "rejected"
    alien_id = store.create_run(store.run(run_id)["request"])
    alien = completed_task(store, alien_id, "analysis:alien", finding)
    assert read_evidence(store, run_id, [alien["id"]])["status"] == "rejected"
    pending = store.ensure_task(run_id, "analysis:pending", "analysis", "Unfinished evidence", "analyst-2", {})
    assert read_evidence(store, run_id, [pending["id"]])["status"] == "rejected"
    assert read_evidence(store, run_id, [row["id"], row["id"]])["status"] == "rejected"


def test_review_context_is_smaller_without_losing_assigned_or_retrievable_evidence(prepared):
    settings, store, run_id = prepared
    sizes = []

    class EvidenceRuntime(FastRuntime):
        async def execute(self, name, instructions, prompt, output_type, reviewer=None):
            payload = json.loads(prompt)
            if instructions == prompts.ANALYST:
                assert "peer_findings" not in payload
                return long_finding(payload["task"]["hypothesis"])
            if reviewer:
                assert payload["finding"] == long_finding(payload["task"]["hypothesis"])
                peers = payload["peer_findings"]
                assert len(peers) == 2 and all(p["summary_truncated"] for p in peers)
                full = read_evidence(self.store, self.run_id, [p["id"] for p in peers], {p["id"] for p in peers})
                assert full["status"] == "completed"
                assert all(len(t["result"]["evidence"]) == 5 for t in full["tasks"])
                old_payload = {k: v for k, v in payload.items() if k != "peer_findings"}
                old_payload["all_independent_findings"] = [payload["finding"], *[t["result"] for t in full["tasks"]]]
                sizes.append((len(prompt), len(json.dumps(old_payload))))
            return await super().execute(name, instructions, prompt, output_type, reviewer)

    asyncio.run(Investigation(settings, store, run_id, EvidenceRuntime).execute())
    assert len(sizes) == 3 and all(new < old * .6 for new, old in sizes)
    exported = json.loads((settings.runtime_dir / "runs" / run_id / "reports" / "evidence.json").read_text())
    assert all(len(t["result"]["evidence"]) == 5 for t in exported["tasks"] if t["kind"] == "analysis")


def test_manager_receives_deltas_and_can_retrieve_prior_evidence_after_resume(prepared):
    settings, store, run_id = prepared

    class DeltaRuntime(FastRuntime):
        calls = []

        async def coordinate(self, prompt, delegate):
            startup = json.loads(prompt)
            assert startup["context_mode"] == "snapshot" and startup["task_summaries"] == []
            payload = await self.investigate(prompt, delegate)
            first = {t["id"]: t for t in payload["task_updates"]}
            assert len(first) == 9 and delegate.updates()["task_updates"] == []
            result = await delegate([followup()], "Investigate a focused gap revealed by the initial results")
            assert result["context_mode"] == "delta" and len(result["task_updates"]) == 3
            assert set(first).isdisjoint(t["id"] for t in result["task_updates"])
            assert "task_ledger" not in result and "task_summaries" not in result
            assert all("tasks" not in batch for batch in result["delegation_batches"])
            saved_id = next(iter(first))
            assert delegate.get_evidence([saved_id])["tasks"][0] == first[saved_id]
            restored = AnalystDelegation(delegate.investigation, delegate.plan_task()["result"])
            snapshot = restored.state()
            assert snapshot["context_mode"] == "snapshot" and len(snapshot["task_summaries"]) == 12
            assert all("result" not in summary for summary in snapshot["task_summaries"])
            assert restored.get_evidence([saved_id])["tasks"][0] == first[saved_id]
            count = len(self.calls)
            assert (await restored.resume_batch(1))["task_updates"] == []
            assert len(self.calls) == count
            payload.update(result)
            return await super().coordinate(json.dumps(payload), delegate)

    asyncio.run(Investigation(settings, store, run_id, DeltaRuntime).execute())
    assert store.run(run_id)["status"] == "completed"


def test_invalid_plan_is_rejected_before_checkpoint_or_child_work(prepared):
    settings, store, run_id = prepared

    class PlanRuntime(FastRuntime):
        calls = []

        async def coordinate(self, prompt, delegate):
            plan = await self.execute("main", prompts.PLANNER, prompt, Plan)
            wrong_categories = {**plan, "tasks": [{**t, "category": "domain"} for t in plan["tasks"]]}
            duplicates = {**plan, "tasks": [plan["tasks"][0], plan["tasks"][0], plan["tasks"][2]]}
            for proposal in (wrong_categories, duplicates, {**plan, "tasks": plan["tasks"] * 5}):
                rejected = await delegate.submit_plan(proposal)
                assert rejected["status"] == "rejected"
                assert delegate.plan_task()["status"] == "running" and not delegate.batches()
                assert not any(t["kind"] == "analysis" for t in self.store.tasks(self.run_id))
            result = await delegate.submit_plan(plan)
            assert result["status"] == "completed" and delegate.plan_task()["result"] == plan
            count = len(self.calls)
            assert (await delegate.submit_plan({**plan, "rationale": "Silently replaced rationale"}))["status"] == "rejected"
            assert len(self.calls) == count
            payload = {**json.loads(prompt), **result}
            return await super().coordinate(json.dumps(payload), delegate)

    asyncio.run(Investigation(settings, store, run_id, PlanRuntime).execute())
    assert all(t["attempts"] == 1 for t in store.tasks(run_id))


def test_recovery_after_plan_checkpoint_before_initial_batch_journal(prepared, monkeypatch):
    settings, store, run_id = prepared
    original = store.add_delegation_batch
    failures = [True]

    def interrupt(run_id, specs, rationale):
        if failures[0]:
            failures[0] = False
            raise RuntimeError("Simulate interruption after plan checkpoint")
        return original(run_id, specs, rationale)

    monkeypatch.setattr(store, "add_delegation_batch", interrupt)
    with pytest.raises(RuntimeError):
        asyncio.run(Investigation(settings, store, run_id, FastRuntime).execute())
    saved_plan = next(t for t in store.tasks(run_id) if t["kind"] == "plan")
    assert saved_plan["status"] == "completed" and not store.delegation_batches(run_id)
    store.reset_unfinished(run_id)
    asyncio.run(Investigation(settings, store, run_id, FastRuntime).execute())
    assert store.run(run_id)["status"] == "completed" and len(store.delegation_batches(run_id)) == 1
    assert store.task(saved_plan["id"])["attempts"] == 1


def test_review_summary_preserves_assumption_sensitive_conclusions(prepared):
    from backend.tests.test_models import agreement
    from backend.tests.review_fixtures import review_checks

    _, store, run_id = prepared
    result = agreement()
    result.update(review_checks(result["reproduced_checks"][0], changed=True), verdict="challenge")
    row = completed_task(store, run_id, "review:sensitive", result)
    summary = task_summary(row)
    assert summary["calculation_status"] == "reproduced"
    assert summary["conclusion_status"] == "assumption_sensitive"
    check = summary["assumption_checks_preview"][0]
    assert check["conclusion_changed"] is True
    assert check["baseline_conclusion"] != check["alternative_conclusion"]
    assert summary["summary_truncated"]  # Full methods/evidence require retrieval.
    assert read_evidence(store, run_id, [row["id"]])["tasks"][0]["result"] == result
