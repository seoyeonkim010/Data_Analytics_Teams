"""Durable policy boundary around the main agent's analyst tool calls."""
import asyncio
from .evidence import read_evidence, task_record, task_summary
from .models import Plan, TaskSpec


class AnalystDelegation:
    max_hypotheses = 12

    def __init__(self, investigation, plan=None):
        self.investigation = investigation
        self.store, self.run_id = investigation.store, investigation.run_id
        self.lock = asyncio.Lock()
        self.sent_versions = {}
        if plan is not None and not self.batches():
            self.store.add_delegation_batch(self.run_id, plan["tasks"], plan["rationale"])
        # Restore accepted queues even after interruption between a journal
        # commit and task registration. Completed children remain untouched.
        for batch in self.batches():
            investigation.analysis_jobs(batch["specs"], self.offset(batch))

    def batches(self):
        return self.store.delegation_batches(self.run_id)

    def plan_task(self):
        return next(t for t in self.store.tasks(self.run_id) if t["task_key"] == "plan")

    def active_task(self):
        """Attribute each main-agent model step to its current persisted phase."""
        plan = self.plan_task()
        return plan if plan["status"] != "completed" else next(
            t for t in self.store.tasks(self.run_id) if t["task_key"] == "report")

    def start_planning(self):
        plan = self.plan_task()
        if plan["status"] != "completed":
            if not self.store.claim(plan["id"]):
                raise RuntimeError("Initial plan is not available; resume unfinished work first")
            self.store.event(self.run_id, "main", "status", plan["title"], {"task_id": plan["id"]})

    def fail_planning(self, error):
        self.store.fail(self.plan_task()["id"], error)

    def offset(self, batch):
        return sum(len(b["specs"]) for b in self.batches() if b["sequence"] < batch["sequence"])

    def complete(self, batch, tasks=None):
        tasks = tasks if tasks is not None else {t["task_key"]: t for t in self.store.tasks(self.run_id)}
        for spec in batch["specs"]:
            key = self.investigation.fingerprint(spec)
            analysis, review = tasks.get(f"analysis:{key}"), tasks.get(f"review:{key}")
            if not analysis or analysis["status"] != "completed" or not review or review["status"] != "completed":
                return False
            if review["result"]["verdict"] != "agree" or review["result"]["contradictions"]:
                resolution = tasks.get(f"resolve:{key}")
                if not resolution or resolution["status"] != "completed":
                    return False
        return True

    def metadata(self):
        tasks = {t["task_key"]: t for t in self.store.tasks(self.run_id)}
        plan, batches = tasks["plan"], self.batches()
        return {
            "plan": {"id": plan["id"], "status": plan["status"]},
            "delegation_batches": [{"sequence": b["sequence"], "hypothesis_count": len(b["specs"]),
                "complete": self.complete(b, tasks),
                "task_ids": [tasks[f"analysis:{self.investigation.fingerprint(s)}"]["id"] for s in b["specs"]
                    if f"analysis:{self.investigation.fingerprint(s)}" in tasks]} for b in batches],
            "remaining_hypotheses": self.max_hypotheses - sum(len(b["specs"]) for b in batches),
        }

    @staticmethod
    def version(task):
        return task["status"], task["attempts"], task["updated_at"]

    def state(self):
        """One compact startup/resume snapshot; tools subsequently return deltas."""
        tasks = self.store.tasks(self.run_id)
        self.sent_versions = {t["id"]: self.version(t) for t in tasks}
        return {"context_mode": "snapshot", **self.metadata(),
            "task_summaries": [task_summary(t) for t in tasks if t["kind"] not in {"plan", "report"}]}

    def updates(self):
        tasks = self.store.tasks(self.run_id)
        changed = [task_record(t) for t in tasks if t["kind"] not in {"plan", "report"}
            and t["status"] == "completed" and self.sent_versions.get(t["id"]) != self.version(t)]
        self.sent_versions.update({t["id"]: self.version(t) for t in tasks})
        return {"context_mode": "delta", **self.metadata(), "task_updates": changed}

    def get_evidence(self, task_ids):
        return read_evidence(self.store, self.run_id, task_ids)

    def require_complete(self):
        batches = self.batches()
        if self.plan_task()["status"] != "completed" or not batches or not all(self.complete(b) for b in batches):
            raise ValueError("All accepted hypotheses must finish analysis, review and required reconciliation before reporting")

    def rejected(self, reason):
        return {"status": "rejected", "reason": reason, **self.metadata()}

    async def run(self, accepted):
        # Errors propagate: successful child checkpoints survive, and unfinished
        # work is retried only after explicit user resume.
        await self.investigation.run_hypotheses(accepted["specs"], self.offset(accepted))
        self.investigation.phase("Main agent assessing findings and deciding next steps")
        return {"status": "completed", "batch_sequence": accepted["sequence"], **self.updates()}

    async def submit_plan(self, proposal):
        """Validate/checkpoint the initial plan and launch it in the same tool call."""
        async with self.lock:
            try:
                proposal = Plan.model_validate(proposal).model_dump()
                self.investigation.validate_plan(proposal)
                plan = self.plan_task()
                if plan["status"] == "completed":
                    if plan["result"] != proposal:
                        raise ValueError("The accepted initial plan is immutable; use focused follow-ups")
                elif plan["status"] != "running":
                    raise ValueError("Initial planning must be active before submitting a plan")
                else:
                    self.store.complete(plan["id"], proposal)
                    self.store.event(self.run_id, "main", "completed", plan["title"], {"task_id": plan["id"]})
                if not self.batches():
                    self.store.add_delegation_batch(self.run_id, proposal["tasks"], proposal["rationale"])
            except ValueError as exc:
                return self.rejected(str(exc))
            return await self.run(self.batches()[0])

    async def resume_batch(self, sequence):
        """Continue a journaled batch by ID without resending its hypothesis text."""
        async with self.lock:
            batches = self.batches()
            accepted = next((b for b in batches if b["sequence"] == sequence), None)
            unfinished = next((b for b in batches if not self.complete(b)), None)
            if not accepted or (unfinished and sequence > unfinished["sequence"]):
                return self.rejected("Resume the first unfinished accepted batch by its sequence")
            return await self.run(accepted)

    async def __call__(self, specs, rationale):
        async with self.lock:
            batches = self.batches()
            try:
                if self.plan_task()["status"] != "completed":
                    raise ValueError("Submit the initial plan before proposing follow-ups")
                specs = [TaskSpec.model_validate(s).model_dump() for s in specs]
                if not 1 <= len(specs) <= self.max_hypotheses or not isinstance(rationale, str) or not 10 <= len(rationale) <= 3000:
                    raise ValueError("Provide 1–12 tasks and a rationale of 10–3000 characters")
                keys = [self.investigation.fingerprint(s) for s in specs]
                if len(set(keys)) != len(keys):
                    raise ValueError("A batch cannot contain duplicate hypotheses")
                accepted = next((b for b in batches if b["specs"] == specs), None)
                unfinished = next((b for b in batches if not self.complete(b)), None)
                if unfinished and (not accepted or accepted["sequence"] > unfinished["sequence"]):
                    raise ValueError("Resume the first unfinished delegation batch before adding work")
                if not accepted:
                    existing = {self.investigation.fingerprint(s) for b in batches for s in b["specs"]}
                    if existing.intersection(keys):
                        raise ValueError("Accepted hypotheses are immutable; replay the exact batch or propose distinct follow-ups")
                    if sum(len(b["specs"]) for b in batches) + len(specs) > self.max_hypotheses:
                        raise ValueError("At most 12 hypotheses are allowed, including all follow-ups")
                    accepted = self.store.add_delegation_batch(self.run_id, specs, rationale)
            except ValueError as exc:
                return self.rejected(str(exc))
            return await self.run(accepted)
