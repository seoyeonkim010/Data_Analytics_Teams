import asyncio
from decimal import Decimal
from uuid import uuid4
import pytest
from agents import Agent
from agents.exceptions import MaxTurnsExceeded
from agents.items import ModelResponse
from agents.usage import Usage, InputTokensDetails, OutputTokensDetails
from backend.app.models import RunRequest
from backend.app.pricing import estimate, RATES
from backend.app.sdk_runtime import ActivityHooks
from backend.app.store import Store


def response(inp=1000, cached=200, write=300, out=100):
    return ModelResponse(output=[], response_id=uuid4().hex, usage=Usage(
        requests=1, input_tokens=inp, output_tokens=out, total_tokens=inp+out,
        output_tokens_details=OutputTokensDetails(reasoning_tokens=out // 2),
        input_tokens_details=InputTokensDetails(cached_tokens=cached, cache_write_tokens=write)))


def live_run(store):
    return store.create_run(RunRequest(goal="Check yield and explain the change", mode="live").model_dump())


def task(store, run_id, key="analysis", kind="analysis", owner="analyst-1"):
    row = store.ensure_task(run_id, key, kind, "Inspect the yield change", owner, {})
    assert store.claim(row["id"])
    return store.task(row["id"])


def test_per_request_prices_cache_writes_and_long_context():
    cost, rate = estimate("gpt-6-sol", 1_000_000, 200_000, 300_000, 100_000)
    # This is a long prompt: .5M*4 + .2M*.4 + .3M*5 + .1M*15.
    assert Decimal(cost) == Decimal("5.08")
    cost, rate = estimate("gpt-6-sol", 100_000, 20_000, 30_000, 10_000)
    assert Decimal(cost) == Decimal(".279")  # Cache writes are not also ordinary input.
    assert rate["context"] == "short"
    assert Decimal(estimate("gpt-6-sol", 300_000, 100_000, 100_000, 10_000)[0]) == Decimal("1.09")
    assert estimate("gpt-6-sol", 272_000, 0, 0, 0)[1]["context"] == "short"
    assert estimate("gpt-6-sol", 272_001, 0, 0, 0)[1]["context"] == "long"
    assert estimate("unpriced-model", 1000, 0, 0, 100) == (None, None)
    assert estimate("gpt-6-sol", 1000, 700, 400, 100) == (None, None)


def test_usage_retains_failed_attempts_resume_and_saved_prices(prepared, monkeypatch):
    settings, store, _ = prepared
    run_id = live_run(store)
    store.enable_usage_tracking(run_id)
    row = task(store, run_id)
    agent = Agent(name="analyst-1", model="gpt-6-sol")

    async def record(row):
        hooks = ActivityHooks(store, run_id, row)
        await hooks.on_llm_start(None, agent, "", [])
        r = response(inp=100_000, cached=20_000, write=30_000, out=10_000)
        await hooks.on_llm_end(None, agent, r)
        await hooks.on_llm_end(None, agent, r)  # Replayed end hook must not double count.

    asyncio.run(record(row))
    store.fail(row["id"], "Output validation failed after the response")
    store.reset_unfinished(run_id)
    assert store.claim(row["id"])
    asyncio.run(record(store.task(row["id"])))
    store.complete(row["id"], {"assessment": "inconclusive"})
    summary = store.usage_summary(run_id, include_calls=True)
    assert summary["coverage"] == "recorded"
    assert summary["model_calls"] == 2
    assert summary["known_cost_usd"] == pytest.approx(.558)
    assert summary["uncached_input_tokens"] == 100_000
    assert summary["cached_tokens"] == 40_000
    assert summary["cache_write_tokens"] == 60_000
    assert summary["output_tokens"] == 20_000
    assert summary["reasoning_tokens"] == 10_000  # Already part of output cost.
    assert summary["by_agent"][1]["tasks"][0]["attempts"] == [1, 2]
    assert summary["by_phase"][1]["known_cost_usd"] == pytest.approx(.558)
    monkeypatch.setitem(RATES, "gpt-6-sol", ("100", "10", "500"))
    reopened = Store(store.path).usage_summary(run_id, include_calls=True)
    assert reopened["known_cost_usd"] == summary["known_cost_usd"]
    assert reopened["calls"][0]["pricing"]["input_per_million"] == "2"


def test_combined_main_keeps_separate_phase_turn_limits_and_usage(prepared):
    _, store, _ = prepared
    run_id = live_run(store)
    plan = task(store, run_id, key="plan", kind="plan", owner="main")
    report = task(store, run_id, key="report", kind="report", owner="main")
    active = [plan]
    agent = Agent(name="main", model="gpt-6-sol")

    async def record():
        hooks = ActivityHooks(store, run_id, task_provider=lambda: active[0], max_phase_turns=1)
        await hooks.on_llm_start(None, agent, "", [])
        await hooks.on_llm_end(None, agent, response())
        active[0] = report
        await hooks.on_llm_start(None, agent, "", [])
        await hooks.on_llm_end(None, agent, response())
        with pytest.raises(MaxTurnsExceeded):
            await hooks.on_llm_start(None, agent, "", [])

    asyncio.run(record())
    usage = store.usage_summary(run_id, include_calls=True)
    assert usage["model_calls"] == 2
    assert [call["task_id"] for call in usage["calls"]] == [plan["id"], report["id"]]
    assert [call["phase"] for call in usage["calls"]] == ["plan", "report"]


def test_historical_routing_calls_keep_their_original_agent_attribution(prepared):
    _, store, _ = prepared
    run_id = live_run(store)
    store.enable_usage_tracking(run_id)
    row = task(store, run_id, key="review", kind="review", owner="analyst-2")

    async def record():
        hooks = ActivityHooks(store, run_id, row)
        for name, model in [("analyst-1", "gpt-6-luna"), ("analyst-2", "gpt-6-luna")]:
            agent = Agent(name=name, model=model)
            await hooks.on_llm_start(None, agent, "", [])
            await hooks.on_llm_end(None, agent, response())
    asyncio.run(record())
    summary = store.usage_summary(run_id)
    assert summary["by_agent"][1]["model_calls"] == 1
    assert summary["by_agent"][2]["model_calls"] == 1
    assert summary["by_phase"][2]["model_calls"] == 2
    assert summary["by_agent"][1]["tasks"][0]["task_id"] == row["id"]
    assert summary["by_agent"][2]["tasks"][0]["task_id"] == row["id"]


def test_missing_usage_unknown_prices_and_restart_are_not_free(prepared):
    _, store, _ = prepared
    run_id = live_run(store)
    store.enable_usage_tracking(run_id)
    row = task(store, run_id)

    async def record():
        agent = Agent(name="analyst-1", model="unpriced-model")
        hooks = ActivityHooks(store, run_id, row)
        await hooks.on_llm_start(None, agent, "", [])
        await hooks.on_llm_end(None, agent, response())
        await hooks.on_llm_start(None, agent, "", [])
        hooks.finish_pending("interrupted")
        await hooks.on_llm_start(None, agent, "", [])
        await hooks.on_llm_end(None, agent, ModelResponse(output=[], usage=Usage(), response_id=None))
        await hooks.on_llm_start(None, agent, "", [])
        # Simulate process exit before a response or cleanup hook.
    asyncio.run(record())
    store.recover()
    summary = Store(store.path).usage_summary(run_id, include_calls=True)
    assert summary["coverage"] == "partial"
    assert summary["known_cost_usd"] == 0
    assert summary["unpriced_calls"] == 1
    assert summary["unavailable_calls"] == 3
    assert all(c["cost_usd"] is None for c in summary["calls"])
    assert summary["in_progress_calls"] == 0


def test_historical_runs_and_demo_costs_are_distinguished(prepared):
    _, store, demo_id = prepared
    assert store.usage_summary(demo_id)["coverage"] == "demo"
    old_id = live_run(store)
    old = task(store, old_id)
    store.complete(old["id"], {})
    assert store.usage_summary(old_id)["coverage"] == "untracked"
    store.enable_usage_tracking(old_id)  # Resume after instrumentation was introduced.
    assert store.usage_summary(old_id)["historical_usage_missing"] is True


def test_long_context_is_priced_per_call_not_per_run(prepared):
    _, store, _ = prepared
    run_id = live_run(store)
    store.enable_usage_tracking(run_id)
    row = task(store, run_id)

    async def record():
        hooks = ActivityHooks(store, run_id, row)
        agent = Agent(name="main", model="gpt-6-sol")
        for _ in range(2):
            await hooks.on_llm_start(None, agent, "", [])
            await hooks.on_llm_end(None, agent, response(inp=200_000, cached=0, write=0, out=0))
    asyncio.run(record())
    summary = store.usage_summary(run_id)
    assert summary["input_tokens"] == 400_000
    assert summary["known_cost_usd"] == pytest.approx(.8)
