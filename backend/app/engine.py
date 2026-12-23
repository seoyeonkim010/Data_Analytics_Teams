import asyncio
import hashlib
import json
from functools import partial
from . import prompts
from .demo import DemoRuntime
from .delegation import AnalystDelegation
from .evidence import task_summary
from .models import Finding, Report, Review
from .reports import write_report
from .sdk_runtime import SDKRuntime


class Investigation:
    def __init__(self, settings, store, run_id, runtime_factory=None):
        self.settings, self.store, self.run_id = settings, store, run_id
        self.run = store.run(run_id)
        self.request = self.run["request"]
        factory = runtime_factory or (DemoRuntime if self.request["mode"] == "demo" else SDKRuntime)
        self.runtime = factory(settings, store, run_id, self.request)
        self.queues = {}

    def phase(self, name):
        self.store.set_run(self.run_id, "running", name)
        self.store.event(self.run_id, "main", "phase", name)

    async def task(self, key, kind, title, agent, payload, instructions, output_type, reviewer=None, delegation=None):
        task = self.store.ensure_task(self.run_id, key, kind, title, reviewer or agent, payload)
        if task["status"] == "completed":
            return task["result"]
        try:
            if not self.store.claim(task["id"]):
                raise RuntimeError(f"Task {key} is not available. Resume to retry unfinished work.")
            self.store.event(self.run_id, reviewer or agent, "status", title, {"task_id": task["id"]})
            if delegation is not None:
                delegation.start_planning()
                payload = {**payload, **delegation.state()}
            prompt = json.dumps({**payload, "task_id": task["id"], "output_directory": f"output/{task['id']}"})
            if delegation is not None:
                result = await self.runtime.coordinate(prompt, delegation)
                delegation.require_complete()
            else:
                result = await self.runtime.execute(agent, instructions, prompt, output_type, reviewer=reviewer)
            # Validate even adapters/test runtimes, then checkpoint before downstream work.
            result = output_type.model_validate(result).model_dump()
            if kind == "plan":
                self.validate_plan(result)
            self.store.complete(task["id"], result)
            self.store.event(self.run_id, reviewer or agent, "completed", title, {"task_id": task["id"]})
            return result
        except asyncio.CancelledError:
            self.store.fail(task["id"], "Interrupted; resume to retry this unfinished task")
            if delegation is not None:
                delegation.fail_planning("Interrupted; resume to retry this unfinished task")
            raise
        except Exception as exc:
            # Never persist raw provider errors: request bodies can contain sensitive data.
            error = f"{type(exc).__name__}: task could not finish; check configuration, data, and provider availability"
            if isinstance(exc, ValueError):
                error = "Task output failed validation; resume to retry"
            self.store.fail(task["id"], error)
            if delegation is not None:
                delegation.fail_planning(error)
            self.store.event(self.run_id, reviewer or agent, "error", error, {"task_id": task["id"]})
            raise RuntimeError(error) from None

    @staticmethod
    def fingerprint(spec):
        canonical = " ".join(spec["hypothesis"].casefold().split())
        return hashlib.sha256(canonical.encode()).hexdigest()[:20]

    def validate_plan(self, plan):
        categories = {item["category"] for item in plan["tasks"]}
        if len(plan["tasks"]) < self.request["analyst_count"]:
            raise ValueError("Plan must assign at least one task per analyst")
        if not {"data_quality", "alternative", "exploratory"} <= categories:
            raise ValueError("Plan must contain data-quality, alternative, and exploratory tasks")
        fingerprints = [self.fingerprint(item) for item in plan["tasks"]]
        if len(set(fingerprints)) != len(fingerprints):
            raise ValueError("Planner returned duplicate tasks")

    def queued_task(self, key, kind, title, agent, payload, instructions, output_type, reviewer=None):
        owner = reviewer or agent
        # Pending work remains visible in the shared ledger before execution.
        self.store.ensure_task(self.run_id, key, kind, title, owner,
            payload["task"] if kind == "analysis" else payload)
        return owner, partial(self.task, key, kind, title, agent, payload,
            instructions, output_type, reviewer=reviewer)

    async def batch(self, jobs):
        # One worker drains each analyst's FIFO independently. Factories keep
        # queued work unstarted (and unclaimed) until its worker is available.
        self.queues = {}
        results = [None] * len(jobs)
        for index, (agent, job) in enumerate(jobs):
            queue = self.queues.setdefault(agent, asyncio.Queue())
            queue.put_nowait((index, job))

        async def worker(queue):
            while not queue.empty():
                index, job = queue.get_nowait()
                try:
                    results[index] = await job()
                except Exception as exc:
                    # Finish other queued work, preserving successful checkpoints.
                    # Failed tasks require explicit resume rather than auto-retry.
                    results[index] = exc
                finally:
                    queue.task_done()

        workers = await asyncio.gather(
            *(worker(queue) for queue in self.queues.values()),
            return_exceptions=True,
        )
        # Preserve original task ordering for finding/review correspondence.
        # All workers finish before crossing the phase barrier or raising errors.
        errors = [result for result in workers if isinstance(result, BaseException)]
        errors.extend(result for result in results if isinstance(result, BaseException))
        if errors:
            raise errors[0]
        return results

    async def execute(self):
        try:
            self.phase("Planning the investigation")
            plan_task = self.store.ensure_task(self.run_id, "plan", "plan", "Inspect data and build competing hypotheses", "main",
                {"goal": self.request["goal"], "objective": self.request["objective"], "analyst_count": self.request["analyst_count"]})
            delegation = AnalystDelegation(self, plan_task["result"] if plan_task["status"] == "completed" else None)
            report = await self.task("report", "report", "Delegate investigations and write the final report", "main", {
                "goal": self.request["goal"], "objective": self.request["objective"], "analyst_count": self.request["analyst_count"],
                "artifact_context": await self.runtime.synthesis_context(),
                "review_policy": "One independent peer review per task, covering central recomputation and a plausible alternative assumption with baseline versus alternative conclusions. Agreement requires reproduced calculations and robustness within tested alternatives. Changed conclusions or unavailable material tests require one bounded reconciliation. Reconciled findings are not reviewed a second time; disclose this limit and unresolved conflicts.",
            }, prompts.MANAGER + prompts.WRITER, Report, delegation=delegation)
            write_report(self.settings.runtime_dir / "runs" / self.run_id, self.run, report, self.store.tasks(self.run_id))
            self.store.set_run(self.run_id, "completed", "Report ready")
            self.store.event(self.run_id, "main", "completed", "Final report and evidence ledger are ready")
        finally:
            await self.runtime.close()

    def analysis_jobs(self, specs, offset=0):
        return [self.queued_task(
            f"analysis:{self.fingerprint(spec)}", "analysis", spec["title"],
            f"analyst-{(offset + i) % self.request['analyst_count'] + 1}",
            {"goal": self.request["goal"], "objective": self.request["objective"], "task": spec},
            prompts.ANALYST, Finding,
        ) for i, spec in enumerate(specs)]

    async def run_hypotheses(self, specs, offset=0):
        self.phase("Independent hypothesis analysis")
        # Register every task before starting per-analyst FIFO workers.
        findings = await self.batch(self.analysis_jobs(specs, offset))
        # Later batches may test new evidence-informed hypotheses. Review them
        # against earlier findings too; analysis prompts still contain only the
        # assigned task, goal, objective, frozen data and skills.
        prior_keys = {f"analysis:{self.fingerprint(s)}" for b in self.store.delegation_batches(self.run_id)
            for s in b["specs"]}
        all_findings = [t for t in self.store.tasks(self.run_id)
            if t["task_key"] in prior_keys and t["status"] == "completed"]
        self.phase("Independent peer review and cross-validation")
        reviews = await self.batch([self.review_job(offset + i, spec, all_findings, finding=findings[i])
            for i, spec in enumerate(specs)])
        self.phase("Reconciling challenges and contradictions")
        resolution_jobs = []
        for i, (spec, review) in enumerate(zip(specs, reviews)):
            if review["verdict"] != "agree" or review["contradictions"]:
                owner = f"analyst-{(offset + i) % self.request['analyst_count'] + 1}"
                resolution_jobs.append(self.queued_task(
                    f"resolve:{self.fingerprint(spec)}", "reconciliation",
                    "Resolve challenge: " + spec["title"], owner,
                    {"goal": self.request["goal"], "task": spec, "original": findings[i],
                        "review": review, "peer_findings": self.peer_summaries(all_findings, spec)}, prompts.RESOLVER, Finding))
        await self.batch(resolution_jobs)

    def review_job(self, index, spec, findings, finding=None):
        owner = f"analyst-{index % self.request['analyst_count'] + 1}"
        peer = f"analyst-{(index + 1) % self.request['analyst_count'] + 1}"
        return self.queued_task(f"review:{self.fingerprint(spec)}", "review", "Peer review: " + spec["title"], owner,
            {"goal": self.request["goal"], "task": spec, "finding": finding if finding is not None else findings[index]["result"],
                "peer_findings": self.peer_summaries(findings, spec)}, prompts.REVIEWER, Review, reviewer=peer)

    def peer_summaries(self, findings, spec):
        own_key = f"analysis:{self.fingerprint(spec)}"
        return [task_summary(task) for task in findings if task["task_key"] != own_key]
