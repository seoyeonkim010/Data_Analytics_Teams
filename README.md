# Hypothesis Office

A local investigation workspace built with **FastAPI**, **React + TypeScript**,
and the **OpenAI Agents SDK**. A main `SandboxAgent` inspects your data, plans
competing hypotheses, and calls analyst agents as tools. Analyst `SandboxAgent`s
execute independent analyses, hand off findings for peer review, investigate
challenges, and return reviewed evidence to the main agent. The main agent can
delegate focused follow-ups before writing the final report.

## Run it

Requires macOS or Linux, Python 3.11+, and Node 20+ (or Node 22). Python 3.11
and Node 20 were used for validation. No Docker service is required.

```bash
./scripts/setup.sh
```

Put your key in the generated `.env`:

```dotenv
OPENAI_API_KEY=your-key-here
OPENAI_MAIN_MODEL=gpt-6-sol
OPENAI_ANALYST_MODEL=gpt-6-luna
```

The main agent uses `OPENAI_MAIN_MODEL` for planning and final synthesis. Analysts,
peer reviewers and reconciliation use `OPENAI_ANALYST_MODEL`.

Then:

```bash
./scripts/start.sh
```

Open **http://localhost:8000**. The startup script builds the frontend and serves
both UI and API from FastAPI. An empty `.env` key is fine for **Take a look
around**, the explicit demo mode. Demo mode simulates orchestration and never
claims to have analyzed data. Restart the backend after changing `.env`.

Demo reports showcase the executive layout with a clearly labeled fictional
comparison chart, quantitative evidence table, hypothesis matrix and prioritized
next actions. The fixture CSV, calculated fixture metrics and reproduction script
are downloadable from the report and Evidence tab. No selected input files are
analyzed and no model calls are made.

For hot reload, run these in two terminals instead:

```bash
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

```bash
npm --prefix frontend run dev
```

Use http://localhost:5173 for the development UI. API docs are available at
http://localhost:8000/docs.

## Start an investigation

1. Enter your goal and optional objective/success criteria.
2. Click **Browse** to choose a data folder, or enter its path. The default `examples/data` contains reproducible
   synthetic yield data in four weekly CSV tables (September 1–7, 8–14, 15–21,
   and 22–28). All four files are included in each new investigation; its
   generator is `examples/generate_data.py`.
3. Choose **2–6 analysts**. There is always one additional main agent.
4. Under **Skills & run settings**, select the relevant guidance. The optional
   `yield-investigation` skill adds test-program and BKM context without
   restricting exploration to those factors.
5. Start the live investigation. Watch task status, office activity, review assignments,
   and expandable structured results.
   The Task board tab shows a Kanban board with Queued, In progress, Completed
   and Needs attention columns. Filter by phase and select cards to inspect
   findings, errors and attempts in a popup (close with Escape, the close button
   or the backdrop). Office updates appear below the tabbed panel. Cards follow
   the scheduler automatically; task execution remains controlled by the
   investigation workflow and Stop/Resume actions.
6. Use **New investigation** to submit another question while earlier investigations
   keep running. Switch between them using the running investigations bar or sidebar.
   Stop and resume apply only to the selected investigation.
7. Open the final report or download HTML, Markdown, and the full evidence JSON.
   Scripts, charts, and tables are downloadable from the Evidence tab. HTML can
   also be printed to PDF using your browser.

Final synthesis targets an executive audience: a concise decision and implication,
a quantitative evidence table, charts beside key findings when the data supports
them, a hypothesis matrix, and prioritized actions with decision criteria. Values
and figures must cite measured evidence, task IDs and source files; unsupported
comparisons or uncertainty are disclosed. Detailed methods follow the narrative,
and the full task/review audit is collapsible in HTML and included in Markdown.

The main agent can reuse inspected analyst charts or create synthesis charts with
Python. Markdown image references to PNG/JPEG output artifacts are embedded in
the HTML export, so charts remain visible offline and in browser print-to-PDF.
Each image is limited to 5 MB, with 20 MB of images per report; missing, blocked or
oversized charts show an explicit notice. External images and SVG are blocked.
Markdown preserves the original image references; source artifacts are available
from the Evidence tab. These instructions apply to new synthesis calls; completed
reports and previously snapshotted skills are preserved.

The folder must be inside `DATA_ROOT` in `.env`. Relative folder paths resolve
against that root. The folder browser supports navigation, parent folders, and
selection within this root; hidden folders, symlinks and runtime folders are omitted.
For example, set `DATA_ROOT=/path/to/my/data` and enter
`yield-study` to analyze `/path/to/my/data/yield-study`. Inputs stay on the
backend machine; the browser supplies a folder path rather than uploading files.
Supported inputs include CSV/TSV, JSON/JSONL, Parquet, Excel, text/Markdown,
PDF, images, YAML and SQL. Default limits are 100 MB and 1,000 input files.
Reading some formats may require additional Python packages, such as `openpyxl`,
`pyarrow`, or `pypdf`, installed in `.venv`; core CSV analysis works out of the box.

## How collaboration works

```mermaid
flowchart TD
    Goal[Goal, objective, input snapshot and skills] --> Main[Main sandbox agent: inspect and plan]
    Main --> Submit[submit_plan checkpoints and launches the initial batch]
    Submit --> Ledger[(SQLite task and delegation ledger)]
    Tool[run_analysts launches focused follow-ups] --> Ledger
    Ledger --> Analysts[SDK agent.as_tool: independent analyst sandboxes]
    Analysts --> Barrier[Checkpoint all independent findings]
    Barrier --> Assignment[Python assigns a different analyst as reviewer]
    Assignment --> Review[Reviewer invoked directly in its own workspace]
    Review --> Resolve[One reconciliation task for each challenge or contradiction]
    Resolve --> Assess[Tool returns reviewed evidence to main agent]
    Assess -->|Focused follow-up within remaining capacity| Tool
    Assess -->|Investigation complete| Report[Main writes HTML, Markdown and evidence JSON]
```

- **The main agent owns planning, delegation and synthesis.** It creates an
  initial plan of 3–12 tasks with at least one per analyst, including data quality,
  alternative explanations and exploration beyond supplied priors. Within one
  main-agent conversation, `submit_plan` validates and checkpoints the initial
  plan and immediately calls its analysts. There is no separate model turn that
  merely resubmits an accepted plan. The main agent inspects reviewed evidence
  returned by the tool and can call `run_analysts` for distinct follow-ups.
  The initial plan and all follow-ups
  share a limit of 12 hypotheses; a 12-task initial plan leaves no extra capacity.
  Application code enforces assignment, concurrency, phase barriers, completion,
  mandatory review and retry behavior behind the tool boundary.
- **Analysts are SDK agents as tools.** The delegation tool wraps real
  `agent.as_tool()` invocations with task claims and checkpoints. Each nested
  agent has its own explicit sandbox session, usage hooks and execution limits;
  it receives the assigned task rather than the main agent's conversation.
  The main agent retains control after the batch finishes. Python invokes the
  designated independent reviewer directly inside that bounded tool execution.
- **Independent work precedes exposure to peers.** Analysis prompts receive only
  the assigned hypothesis, user objective, source data and skills. Peer findings
  are disclosed after every independent analysis in the batch completes. Analysts
  may handle multiple tasks in their own workspace; they are not different trained
  models. Later batches are evidence-informed follow-ups and can reuse workspaces
  that contain earlier reviews; they are not fresh blind replications. Follow-up
  reviews also receive summaries of earlier independent findings to check
  cross-batch conflicts, with full findings available on demand.
- **Reviews are assigned directly to a different analyst.** Python selects the
  reviewer and invokes its SDK agent tool in the reviewer's workspace. There is
  no author-side routing agent, SDK handoff or model call solely for routing.
  A `review_assignment` event records the author and reviewer for the activity
  feed and room animation. Earlier runs' historical events and usage remain readable.
  The reviewer receives its assigned finding in full and a bounded, deterministic
  `peer_findings` index for the other hypotheses. It recomputes from its own data
  copy and uses `get_peer_evidence(task_ids)` for full peer findings relevant to
  possible conflicts or omitted details. Retrieval is limited to completed
  findings listed for that task in the same investigation. Summaries are lossy;
  their omissions do not establish that a check or counterexample is absent.
  No private reasoning trace is shared. Reconciliation uses the same peer index
  and retrieval boundary, keeping the original finding and review in full.
- **Main-agent updates are incremental.** Startup and resume provide compact
  evidence summaries and accepted batch metadata. After a batch, `task_updates`
  contains only newly completed or changed results, and the artifact catalog
  contains only new or changed entries. Prior evidence remains in the ongoing
  conversation and SQLite. `get_evidence(task_ids)` retrieves full completed
  task results; `get_investigation_state` returns current status and unsent
  changes. Evidence exports retain full structured findings and reviews.
- **Disagreements are bounded, not voted away.** Each non-agreement or reported
  contradiction creates one explicit reconciliation task. The report includes
  original findings, reviews, revisions, limitations and unresolved disputes.
  Reconciled results are not given an automatic second peer review; the final
  synthesis is instructed to disclose this limitation. There are no recursive
  delegation loops and no forced consensus.
- **Agreement means no required resolution remains.** An `agree` review must
  include a reproduced central comparison and at least one evidenced test of a
  plausible alternative assumption. Reviews report `calculation_status` separately
  from `conclusion_status`, and `assumption_checks` compare baseline and alternative
  conclusions, quantitative evidence, and changes in direction, assessment, scope
  or action. Agreement requires reproduced calculations and a conclusion robust
  within tested alternatives. A changed conclusion triggers a challenge even if
  recomputation matches; an unavailable material test records missing evidence
  and prevents agreement. Agreement also requires empty `contradictions` and
  `required_followup` lists; validation rejects inconsistent agreements. Clean
  agreements skip reconciliation. Use `challenge` or `inconclusive` for remaining
  concerns, explain them in the review summary, and list specific required checks
  (or identify missing evidence when no available check can settle the concern).
  Optional future experiments belong in the final report and do not trigger
  reconciliation.
- **Task completion differs from hypothesis assessment.** A fully investigated
  hypothesis can be `supported`, `refuted`, or `inconclusive`. All three can
  complete a task. Agent agreement is not evidence of causality or freedom from bias.
- **Status messages are operational events.** The UI shows task phases, agent
  starts, tool names and review assignments, not hidden chain of thought or raw tool output.

## Skills as context, without anchoring

Agent instructions describe generic roles. Reusable investigative knowledge lives
in `skills/<name>/SKILL.md` and is exposed through the SDK's **Skills capability**,
with a discoverable index and contextual loading. Bundled skills cover scientific
inquiry, data quality, peer review, reporting, and optional yield domain guidance.

Add a new folder containing a frontmatter-based `SKILL.md`:

```markdown
---
name: equipment-domain
description: Practical equipment investigation context and known measurement pitfalls.
---

Use when equipment history is relevant. Treat these checks as fallible priors.
State which observations would support or disconfirm each explanation.
Consider causes and interactions outside this list. Record counter-evidence,
uncertainty, missing data, and discriminating followup experiments.
```

Refresh the UI to see new skills. Selected skills and inputs are snapshotted at
run creation; editing a skill does not change an investigation already underway.
Common prompts require original calculations, falsification, counter-evidence,
confounding checks and unfamiliar alternatives. Plan validation also requires
explicit alternative and exploratory tasks. These mechanisms encourage breadth;
they do not guarantee that every possible cause is found.

## Persistence and limits

All local state lives under `runtime/` (git-ignored):

```text
runtime/
  office.sqlite3                 # Runs, task claims/results, accepted batches, events
  runs/<run-id>/
    inventory.json               # Relative paths, sizes and SHA-256 hashes
    input/                       # Frozen original inputs
    skills/                      # Frozen selected skill packages
    workspaces/main/             # Main work + bounded peer_artifacts copies
    workspaces/analyst-N/output/  # Scripts, tables and figures
    reports/                     # report.html, report.md, evidence.json
```

A unique `(run_id, task_key)` and atomic SQL claim prevent duplicate execution
of the same planned logical task. Hypotheses are normalized and hashed to reject
identical planner duplicates; differently worded semantic duplicates can still
occur and are addressed by planning/review guidance. Completed checkpoints are
never re-executed on resume. On server restart, active runs become interrupted;
use **Resume** to retry only unfinished work. Stop also preserves completed work.
A process crash between an external model/tool action and its SQLite commit can
cause that unfinished action to run again; this is checkpoint recovery, not an
exactly-once guarantee for external side effects. Resume uses persisted files and
structured task results and accepted delegation batches, not an SDK conversation
transcript or mid-turn RunState. The unfinished main agent run restarts with a
compact snapshot and can retrieve full completed results by task ID. It uses
`resume_batch(sequence)` to continue accepted work without resending hypothesis
definitions, and may incur new model calls; completed analyst work is reused. Accepted
batches are journaled before child work begins, so even a batch interrupted before
its task rows were created can be recovered. Existing runs with a saved initial
plan can resume through this same boundary.

One investigation runs at a time per server process. Start the backend with one
worker; multi-worker/distributed scheduling is not implemented. Each analyst has
its own FIFO queue and one worker for each phase. When an analyst finishes a
task, it starts its next assigned task without waiting for the other analysts.
All queued tasks are recorded as pending in the shared SQLite ledger before
workers start, keeping the main agent and UI informed of every queue. Review
work is queued by the reviewing analyst, and reconciliation work by its owner.
The next phase starts only after all queues in the current batch's phase finish.
After required review and reconciliation, the tool returns evidence to the main
agent, which can request another batch or finalize the report. Accepted tasks
cannot be silently replaced, and reporting is rejected if required work remains.
Completed tasks are skipped on resume, while unstarted tasks remain pending on
stop. A failed task does not prevent its worker from finishing other assigned
tasks; the phase then reports the failure and waits for explicit resume.
Assignments stay fixed; idle analysts do not take tasks from other queues.
Analyst count limits concurrent calls, and per-analyst locks protect workspaces. A live run is
bounded by 12 hypotheses, one review per hypothesis, at most one reconciliation
per hypothesis, plus planning and the main agent's delegation/synthesis run.
Each analyst SDK run has configurable turn and wall-clock limits, plus a
per-response output-token cap. The main agent retains separate planning and
delegation/report turn and active-time budgets inside its combined conversation;
waiting for analyst tools does not consume those active-time budgets. Planning
and reporting also retain separate checkpoints and per-response usage attribution.
Each child retains its own full execution limit. Increasing analysts changes
concurrency, not a fixed dollar budget.

## Run cost and token usage

The run view shows an **Estimated API cost** strip above the task board and a
**Cost & usage** tab next to Final report. It includes a run total, mutually
exclusive uncached input/cached input/cache-write counts, output tokens, model
calls, expandable agent-to-task breakdowns, phase totals, and a usage JSON export.
It updates when each API response returns usage; this is measured token usage
converted to an estimated charge, not a prediction based on tasks or prompt size.

A SQLite `model_calls` ledger records starts and returned usage for each observed
SDK model step. Agent identity is captured at the time of the invocation, so
review calls belong to the designated reviewer. Historical author-side routing
calls retain their original attribution and pricing; new runs do not make them.
Call records include task ID, task attempt, phase, model, response ID, token
counts, and the applicable pricing snapshot. Returned usage remains recorded
when a later tool, output validation, or task fails. Explicit retries append
calls, and resume continues the same run total without recounting saved results.
No prompts, reasoning text, credentials, or raw model outputs enter this ledger.

The versioned standard USD rate card in `backend/app/pricing.py` was checked on
November 2, 2026 against [official API pricing](https://developers.openai.com/api/docs/pricing).
The runtime requests standard processing (`service_tier=default`). Each response
is priced independently, including the >272,000-input-token context threshold.
Cache writes replace ordinary input-token billing and currently use the default
30-minute rate; see [prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching).
Reasoning tokens are already included in output and are not billed a second time.
Rates are stored per call, so updating the rate card does not reprice history.
Unconfigured model names retain usage but show unknown cost; add a verified rate
to the rate card rather than silently applying another model's price.

This is an estimate from returned API usage, not an OpenAI invoice reconciliation.
Account discounts, taxes, regional uplifts, and local sandbox compute are excluded.
Calls interrupted before usage returns are marked unknown, not free; network/client
retries hidden below SDK callbacks may also have unobservable charges. The UI
marks incomplete accounting as a partial estimate and shows the known subtotal.
Calls still in progress are listed separately until their usage arrives.

Earlier live runs without recorded usage show **Unavailable**. If such a run is
resumed, new measured usage is shown as a partial subtotal; historical usage is
not guessed. Demo runs make no API calls and show zero API cost. Cost tracking
tests use scripted models and synthetic usage, without incurring API charges.

## Execution boundary and privacy

The implementation uses `UnixLocalSandboxClient` as requested. Each agent has a
separate workspace and copied inputs. Only `PATH` is inherited by shell processes;
the harness's OpenAI key is not injected into manifests, prompts, shell environment,
or application event logs. The backend explicitly allows the current Python
virtual environment and interpreter through trusted runtime PATH configuration.
macOS Unix-local applies filesystem restrictions with `sandbox-exec`; Unix-local
is not a container boundary and does not provide network isolation. Protection
varies by operating system; use trusted local data and skills. For stronger
isolation, adapt the SDK runtime to a container or hosted provider.

Live mode sends agent prompts, relevant data read through tools, and findings to
OpenAI for inference. Raw tool inputs/results are not logged into UI events.
SDK tracing is off by default; enabling it can capture sensitive analytical
context. Input snapshots exclude hidden files, symlinks, and unsupported file
types; select a dedicated data folder rather than a whole home directory.
The local API validates folder/artifact paths, rejects unexpected browser origins
and hostnames, and sanitizes report HTML. It has no user accounts or authentication;
keep it bound to loopback as supplied. Do not deploy it unchanged as a public service.

## Validation

```bash
.venv/bin/python -m pytest -q
npm --prefix frontend run build
```

Tests cover atomic claims, frozen inputs and path boundaries, phase ordering,
mandatory different-agent review, bounded reconciliation, recovery without
repeating completed work, independent queue progress with nine tasks across
three analysts, FIFO order, pending-task visibility, cancellation recovery,
manager-directed follow-ups, immutable accepted batches, the overall hypothesis
limit, journal recovery before task registration, rejection of premature reports,
HTML sanitization, API stop/resume/report downloads,
and **real SDK agent tools + real Unix-local Python/pandas/scipy/matplotlib execution**
using a scripted model. The SDK integration test confirms the peer workspace and
absence of a sentinel host API key. All calls in a direct review belong to the
reviewer, with no author-side routing call; self-review is rejected. No test
requires a live OpenAI key.
Another real SDK test drives the main agent through plan submission, an
evidence-driven follow-up and synthesis in three model steps rather than the
previous four. It verifies child workspace isolation, peer evidence retrieval,
incremental result/artifact delivery and model-call accounting without counting
nested usage twice. Tests cover recovery after synthesis failure using full
evidence retrieval, plan validation before any children start, interruption
between the initial plan checkpoint and batch journal, and separate main-phase
time and turn limits. Context-size tests compare representative long findings;
live token and dollar savings still require measurement on real investigations.

The demo is a simulated UX fixture. Live model quality, account/model access and
provider behavior require a real API key and a live trial. The cost interface was also checked in Chrome, including historical missing-usage
states and populated synthetic agent/task breakdowns. The TypeScript production build and HTTP behavior are validated.

## Implementation map

- `backend/app/sdk_runtime.py` — SDK agent tools, direct review assignment, manifests, skills and hooks.
- `backend/app/engine.py` — checkpointed analyst batches, queues and assignment.
- `backend/app/delegation.py` — accepted batches, follow-up limits and completion policy.
- `backend/app/evidence.py` — compact evidence indexes and scoped full-result retrieval.
- `backend/app/store.py` — durable SQLite ledger and events.
- `backend/app/prompts.py` — generic role instructions and anti-anchoring contract.
- `backend/app/main.py` — FastAPI routes, lifecycle, SSE, report/artifact delivery.
- `frontend/src/Office.tsx` — animated team room driven by operational events.
- `frontend/src/App.tsx` — investigation composer, task/evidence views, report reader.

The integration follows the official [agents-as-tools orchestration guide](https://developers.openai.com/api/docs/guides/agents/orchestration),
[agent definitions](https://developers.openai.com/api/docs/guides/agents/define-agents)
and [sandbox agents documentation](https://developers.openai.com/api/docs/guides/agents/sandboxes).
Python dependencies are pinned in `requirements.lock` and frontend dependencies
in `frontend/package-lock.json`. The SDK is pinned to `openai-agents==0.24.0`; update and re-run the integration
tests together when adopting newer SDK versions.

## License

The repository code and the synthetic dataset in `examples/data/` are available
under the [MIT License](LICENSE).
