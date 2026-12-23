"""Actual OpenAI Agents SDK integration; no provider emulation in live mode."""
import asyncio
import json
import os
import sys
from pathlib import Path
import shutil
from typing import Annotated
from pydantic import Field
from .workspace import safe_file
from agents import ModelSettings, RunConfig, RunContextWrapper, RunHooks, Runner, function_tool, set_default_openai_key
from agents.exceptions import MaxTurnsExceeded
from agents.sandbox import Manifest, SandboxAgent, SandboxRunConfig
from agents.sandbox.capabilities import Capabilities, Skills
from agents.sandbox.entries import Dir, File
from agents.sandbox.manifest import Environment
from agents.sandbox.sandboxes.unix_local import UnixLocalSandboxClient
from .models import Plan, Report, TaskSpec
from .prompts import COMMON, MANAGER, PLANNER, WRITER
from .evidence import read_evidence
from .pricing import estimate


def directory_entry(path):
    # Inline manifest entries avoid granting SDK host-path access, including when
    # RUNTIME_DIR is outside the application's current working directory.
    children = {}
    for entry in sorted(path.iterdir()):
        if entry.is_symlink():
            continue
        if entry.is_dir():
            children[entry.name] = directory_entry(entry)
        elif entry.is_file():
            children[entry.name] = File(content=entry.read_bytes())
    return Dir(children=children)


def model_name(agent):
    if isinstance(agent.model, str):
        return agent.model
    name = getattr(agent.model, "model", None)
    return name if isinstance(name, str) else type(agent.model).__name__


class ActivityHooks(RunHooks):
    def __init__(self, store, run_id, task=None, task_provider=None, max_phase_turns=None):
        self.store, self.run_id = store, run_id
        self.task = task
        self.task_provider = task_provider
        self.max_phase_turns, self.phase_turns = max_phase_turns, {}
        self.pending_call = None

    async def on_llm_start(self, context, agent, system_prompt, input_items):
        self.finish_pending("unavailable")
        model = model_name(agent)
        task = self.task_provider() if self.task_provider else self.task
        if self.max_phase_turns is not None:
            phase = task["kind"] if task else "unknown"
            self.phase_turns[phase] = self.phase_turns.get(phase, 0) + 1
            if self.phase_turns[phase] > self.max_phase_turns:
                raise MaxTurnsExceeded(f"Main agent exceeded its {phase} turn limit")
        self.pending_call = self.store.start_call(self.run_id,
            task["id"] if task else None, task["attempts"] if task else 0,
            agent.name, model, task["kind"] if task else "unknown")

    async def on_llm_end(self, context, agent, response):
        if self.pending_call is None:
            return
        usage = response.usage
        known = bool(usage.requests or usage.input_tokens or usage.output_tokens or response.raw_usage is not None)
        tokens = [usage.input_tokens, usage.input_tokens_details.cached_tokens,
            usage.input_tokens_details.cache_write_tokens, usage.output_tokens,
            usage.output_tokens_details.reasoning_tokens] if known else None
        model = model_name(agent)
        cost, pricing = estimate(model, *tokens[:4]) if tokens else (None, None)
        self.store.finish_call(self.pending_call, response_id=response.response_id,
            tokens=tokens, cost=cost, pricing=pricing)
        self.pending_call = None

    def finish_pending(self, status):
        if self.pending_call is not None:
            self.store.interrupt_call(self.pending_call, status)
            self.pending_call = None

    async def on_agent_start(self, context, agent):
        self.store.event(self.run_id, agent.name, "status", "Inspecting evidence and working on the assigned task")

    async def on_tool_start(self, context, agent, tool):
        # Deliberately log tool names, not raw inputs/results or private chain of thought.
        self.store.event(self.run_id, agent.name, "tool", f"Using {tool.name}")


class SDKRuntime:
    def __init__(self, settings, store, run_id, request):
        self.settings, self.store, self.run_id = settings, store, run_id
        self.request = request
        self.run_dir = settings.runtime_dir / "runs" / run_id
        # The host API key stays in the harness. Child shells get only an explicit environment.
        # macOS Unix-local derives read grants for runtimes from trusted PATH.
        # Include the running venv and interpreter, not the project root. Keep
        # only PATH inheritable; no API key or other host variable is inherited.
        self.command_path = os.pathsep.join(dict.fromkeys([
            str(Path(sys.prefix) / "bin"), str(Path(sys.executable).resolve().parent),
            *os.defpath.split(os.pathsep),
        ]))
        os.environ["PATH"] = self.command_path
        self.client = UnixLocalSandboxClient(
            inherit_host_environment=False, host_environment_allowlist={"PATH"},
        )
        self.data_entry = directory_entry(self.run_dir / "input")
        self.skills_entry = directory_entry(self.run_dir / "skills")
        self.sessions = {}
        self.artifact_versions = {}
        self.omitted_artifacts = set()
        self.init_lock = asyncio.Lock()
        self.session_locks = {}
        self.store.enable_usage_tracking(run_id)
        set_default_openai_key(settings.openai_api_key)

    async def session(self, name):
        async with self.init_lock:
            if name not in self.sessions:
                workspace = self.run_dir / "workspaces" / name
                manifest = Manifest(
                    root=str(workspace),
                    entries={
                        "data": self.data_entry,
                        "inventory.json": File(content=(self.run_dir / "inventory.json").read_bytes()),
                        "output": Dir(),
                    },
                    environment=Environment(value={
                        "PATH": self.command_path,
                        "MPLBACKEND": "Agg", "PYTHONIOENCODING": "utf-8",
                        "LANG": "en_US.UTF-8",
                    }),
                )
                session = await self.client.create(manifest=manifest)
                await session.__aenter__()
                self.sessions[name] = session
                self.session_locks[name] = asyncio.Lock()
            return self.sessions[name]

    def model_for(self, name):
        return self.settings.openai_main_model if name == "main" else self.settings.openai_analyst_model

    async def agent(self, name, instructions, output_type):
        await self.session(name)
        return SandboxAgent(
            name=name,
            model=self.model_for(name),
            instructions=COMMON + instructions,
            output_type=output_type,
            model_settings=ModelSettings(max_tokens=12000, preserve_raw_usage=True,
                extra_args={"service_tier": "default"}),
            capabilities=Capabilities.default() + [Skills(from_=self.skills_entry)],
        )

    async def execute(self, name, instructions, prompt, output_type, reviewer=None):
        if reviewer == name:
            raise ValueError("Peer review requires a different analyst from the author")
        target = await self.agent(reviewer or name, instructions, output_type)
        try:
            payload = json.loads(prompt)
        except ValueError:
            payload = {}
        if "peer_findings" in payload:
            allowed_ids = {item["id"] for item in payload["peer_findings"]}

            @function_tool(failure_error_function=None)
            async def get_peer_evidence(task_ids: Annotated[list[str], Field(min_length=1, max_length=12)]) -> str:
                """Retrieve full completed findings listed in this task's peer summary index.

                Summaries are lossy. Fetch details before assessing a potential
                cross-hypothesis conflict or treating an omitted detail as absent.
                """
                return json.dumps(read_evidence(self.store, self.run_id, task_ids, allowed_ids))

            target.tools = [*target.tools, get_peer_evidence]
        session = await self.session(reviewer or name)
        if reviewer:
            data = {"from": name, "to": reviewer}
            if isinstance(payload, dict) and payload.get("task_id"):
                data["task_id"] = payload["task_id"]
            self.store.event(self.run_id, reviewer, "review_assignment",
                f"{name} → {reviewer}: assigned independent peer review", data)
        # Python selects the reviewer. Invoke it directly in its own workspace;
        # there is no author-side routing agent or routing model call.
        async with self.session_locks[reviewer or name]:
            return await self._run(target, session, prompt, output_type)

    async def _run(self, agent, session, prompt, output_type):
        hooks = self.activity_hooks(prompt)
        status = "unavailable"
        try:
            return await asyncio.wait_for(self.invoke(agent, session, prompt, output_type, hooks),
                timeout=self.settings.agent_timeout_seconds)
        except (asyncio.CancelledError, TimeoutError):
            status = "interrupted"
            raise
        finally:
            hooks.finish_pending(status)

    def activity_hooks(self, prompt, task_provider=None):
        try:
            task_id = json.loads(prompt).get("task_id")
        except (ValueError, AttributeError):
            task_id = None
        task = self.store.task(task_id) if task_id else None
        return ActivityHooks(self.store, self.run_id, task if task and task["run_id"] == self.run_id else None,
            task_provider=task_provider)

    def run_config(self, session):
        return RunConfig(sandbox=SandboxRunConfig(session=session),
            workflow_name="Hypothesis Office", group_id=self.run_id,
            tracing_disabled=not self.settings.enable_tracing)

    async def invoke(self, agent, session, prompt, output_type, hooks, max_turns=None):
        config = self.run_config(session)
        if agent.name == "main":
            result = await Runner.run(agent, prompt, max_turns=max_turns or self.settings.max_agent_turns,
                hooks=hooks, run_config=config)
            return output_type.model_validate(result.final_output).model_dump()

        async def extract(result):
            return json.dumps(output_type.model_validate(result.final_output).model_dump())

        # This is the SDK agents-as-tools primitive. A checkpointed batch wrapper
        # calls it for each child. Explicit child configuration prevents sandbox
        # and usage-hook inheritance from the main agent's run.
        tool = agent.as_tool(tool_name=f"ask_{agent.name.replace('-', '_')}",
            tool_description="Execute a bounded analyst task in its own workspace",
            custom_output_extractor=extract, run_config=config,
            max_turns=self.settings.max_agent_turns, hooks=hooks,
            failure_error_function=None)
        output = await tool.on_invoke_tool(RunContextWrapper(context=None), json.dumps({"input": prompt}))
        return output_type.model_validate_json(output).model_dump()

    async def coordinate(self, prompt, delegate):
        """Keep the main agent in control across nested analyst tool calls."""
        main = await self.agent("main", PLANNER + MANAGER + WRITER, Report)
        session = await self.session("main")
        hooks = self.activity_hooks(prompt, task_provider=delegate.active_task)
        hooks.max_phase_turns = self.settings.max_agent_turns
        planning = json.loads(prompt)["plan"]["status"] != "completed"
        loop = asyncio.get_running_loop()
        deadline = asyncio.timeout(self.settings.agent_timeout_seconds)
        tool_lock = asyncio.Lock()

        async def delegate_and_return(operation, *args):
            async with tool_lock:
                # Analysts retain their own turn and wall-clock limits. Waiting
                # for them must not consume the main agent's active time budget.
                remaining = max(0, deadline.when() - loop.time())
                phase_before = delegate.active_task()
                deadline.reschedule(None)
                try:
                    result = await operation(*args)
                    result["artifact_context"] = await self.synthesis_context(incremental=True)
                    return json.dumps(result)
                finally:
                    phase_after = delegate.active_task()
                    if phase_before and phase_after and phase_before["kind"] != phase_after["kind"]:
                        # Keep the previous separate planning/report time budgets
                        # while using one conversation and avoiding a dispatch turn.
                        remaining = self.settings.agent_timeout_seconds
                    deadline.reschedule(loop.time() + remaining)

        @function_tool(failure_error_function=None)
        async def submit_plan(plan: Plan) -> str:
            """Checkpoint the initial investigation plan and immediately call its analysts.

            Inspect data first. Include data-quality, alternative and exploratory
            tasks, with at least one per analyst and 3–12 hypotheses total.
            Returns reviewed evidence; no second call is needed to launch the plan.
            """
            return await delegate_and_return(delegate.submit_plan, plan.model_dump())

        @function_tool(failure_error_function=None)
        async def run_analysts(
            tasks: Annotated[list[TaskSpec], Field(min_length=1, max_length=12)],
            rationale: Annotated[str, Field(min_length=10, max_length=3000)],
        ) -> str:
            """Delegate distinct follow-up hypotheses and return only changed results.

            Complete existing batches first. All work shares the 12-hypothesis
            limit and mandatory independent review/checkpoint policies.
            """
            return await delegate_and_return(delegate, [task.model_dump() for task in tasks], rationale)

        @function_tool(failure_error_function=None)
        async def resume_batch(sequence: int) -> str:
            """Resume the first unfinished accepted batch by sequence without resending tasks."""
            return await delegate_and_return(delegate.resume_batch, sequence)

        @function_tool(failure_error_function=None)
        async def get_evidence(task_ids: Annotated[list[str], Field(min_length=1, max_length=12)]) -> str:
            """Retrieve full completed task results from this investigation by their IDs.

            Use for details omitted from startup summaries, exact evidence and
            citations. This does not rerun agents or expose raw model history.
            """
            return json.dumps(delegate.get_evidence(task_ids))

        @function_tool(failure_error_function=None)
        async def get_investigation_state() -> str:
            """Get current batch status, remaining capacity and any changed results."""
            return json.dumps(delegate.updates())

        # Keep definitions and order stable across new and resumed main runs.
        main.tools = [*main.tools, submit_plan, run_analysts, resume_batch, get_evidence, get_investigation_state]
        main.model_settings.parallel_tool_calls = False
        if any(not b["complete"] for b in json.loads(prompt)["delegation_batches"]):
            main.model_settings.tool_choice = "resume_batch"
        status = "unavailable"
        try:
            async with self.session_locks["main"], deadline:
                return await self.invoke(main, session, prompt, Report, hooks,
                    max_turns=self.settings.max_agent_turns * (2 if planning else 1))
        except (asyncio.CancelledError, TimeoutError):
            status = "interrupted"
            raise
        finally:
            hooks.finish_pending(status)

    async def synthesis_context(self, incremental=False):
        """Give the main agent inspectable, bounded copies of analyst artifacts."""
        await self.session("main")
        root = self.run_dir / "workspaces"
        destination = root / "main" / "peer_artifacts"
        catalog, omitted, total, included = [], [], 0, 0
        versions = {}
        for path in sorted(root.glob("analyst-*/output/**/*")):
            if path.is_dir():
                continue
            relative = str(path.relative_to(root))
            try:
                safe_file(root, relative)
                stat = path.stat()
                size = stat.st_size
                if included >= 1000 or total + size > self.settings.max_input_mb * 1024 * 1024:
                    omitted.append(relative)
                    continue
                total += size
                included += 1
                target = destination / relative
                version = (stat.st_mtime_ns, size)
                changed = self.artifact_versions.get(relative) != version or not target.exists()
                if changed:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
                versions[relative] = version
                if changed or not incremental:
                    catalog.append({"path": f"peer_artifacts/{relative}", "agent_path": relative,
                        "download_url": f"/api/runs/{self.run_id}/artifacts/{relative}", "bytes": size})
            except (ValueError, OSError):
                omitted.append(relative)
        unavailable = sorted(set(self.artifact_versions) - set(versions)) if incremental else []
        omitted_updates = sorted(set(omitted) - self.omitted_artifacts) if incremental else omitted
        self.artifact_versions, self.omitted_artifacts = versions, set(omitted)
        return {"context_mode": "delta" if incremental else "snapshot", "artifacts": catalog,
            "omitted_artifacts": omitted_updates, "unavailable_artifacts": unavailable}

    async def close(self):
        for session in self.sessions.values():
            await session.__aexit__(None, None, None)
        self.sessions.clear()
