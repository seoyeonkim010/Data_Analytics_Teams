"""Explicit UI fixture mode. No API calls; never presented as computed evidence."""
import asyncio
import json
from .demo_report import build_demo_report
from .models import Plan, Report, TaskSpec
from . import prompts


class DemoRuntime:
    def __init__(self, settings, store, run_id, request):
        self.store, self.run_id = store, run_id
        self.run_dir = settings.runtime_dir / "runs" / run_id
        self.count = request["analyst_count"]

    async def execute(self, name, instructions, prompt, output_type, reviewer=None):
        if reviewer == name:
            raise ValueError("Peer review requires a different analyst from the author")
        await asyncio.sleep(0.7)
        if reviewer:
            self.store.event(self.run_id, reviewer, "review_assignment", f"{name} → {reviewer}: simulated peer review assignment", {"from": name, "to": reviewer})
        if output_type.__name__ == "Plan":
            return {"rationale": "Illustrative plan for demonstrating the interface; no inference has been performed.", "tasks": [TaskSpec(title=title, hypothesis=hypothesis, approach="Inspect and compare the relevant data, preserving uncertainty.", category=category, falsification="Look for counterexamples and adjust for alternative explanations.").model_dump() for title, hypothesis, category in [
                ("Check measurement and data quality", "Measurement or missing data could explain the apparent change.", "data_quality"),
                ("Test the familiar process changes", "A recorded engineering change may explain the observed shift.", "domain"),
                ("Investigate an alternative explanation", "Composition or time effects may explain the observed association.", "alternative"),
                ("Explore beyond the initial assumptions", "Unexamined variables or interactions could contribute to the change.", "exploratory"),
                ("Test interactions between factors", "An interaction between observed factors could explain the change.", "alternative"),
                ("Check timing and cohort effects", "Differences in cohorts over time could explain the apparent change.", "alternative"),
            ][:max(4, self.count)]]}
        if output_type.__name__ == "Review":
            return {"calculation_status": "unverified", "conclusion_status": "inconclusive",
                "assumption_checks": [{"original_assumption": "Illustrative cohort comparison is valid",
                    "alternative_assumption": "Cohort composition explains the apparent difference",
                    "rationale": "Composition can change an aggregate comparison", "status": "unavailable",
                    "baseline_conclusion": "Unknown; demo only", "alternative_conclusion": "Unknown; demo only",
                    "conclusion_changed": None, "evidence": [], "limitation": "No calculations were executed in demo mode"}],
                "verdict": "inconclusive", "summary": "Demo peer review: no calculations were executed.", "reproduced_checks": [], "contradictions": ["Real data analysis is required before an inference can be assessed."], "required_followup": ["Run live mode with an API key to compute and validate evidence."]}
        if output_type.__name__ == "Finding":
            return {"hypothesis": "Illustrative hypothesis", "conclusion": "This is a demonstration of task routing and checkpoints, not a data finding.", "assessment": "inconclusive", "evidence": [], "counter_evidence": [], "limitations": ["No model calls or analysis of selected input files were performed."], "alternatives": ["Test competing explanations in live mode."], "artifacts": []}
        payload = json.loads(prompt)
        return build_demo_report(self.run_dir, self.store.run(self.run_id), payload["task_id"], self.store.tasks(self.run_id))

    async def synthesis_context(self, incremental=False):
        return {"context_mode": "delta" if incremental else "snapshot", "artifacts": [], "omitted_artifacts": []}

    async def investigate(self, prompt, delegate):
        """Scripted tool choices for the explicit demo and test adapters only."""
        payload = json.loads(prompt)
        if payload["plan"]["status"] != "completed":
            plan = await self.execute("main", prompts.PLANNER, prompt, Plan)
            result = await delegate.submit_plan(plan)
            if result["status"] != "completed":
                raise RuntimeError("Demo plan was rejected")
            payload.update(result)
        for batch in delegate.metadata()["delegation_batches"]:
            if not batch["complete"]:
                result = await delegate.resume_batch(batch["sequence"])
                if result["status"] != "completed":
                    raise RuntimeError("Demo delegation was rejected")
                payload.update(result)
        return payload

    async def coordinate(self, prompt, delegate):
        # Scripted manager in explicit demo mode only; no API calls or inference.
        payload = await self.investigate(prompt, delegate)
        payload["artifact_context"] = await self.synthesis_context()
        return await self.execute("main", prompts.WRITER, json.dumps(payload), Report)

    async def close(self):
        pass
