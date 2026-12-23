"""Aggregate persisted per-response usage without repricing historical calls."""
import json
from decimal import Decimal
from .pricing import PRICING

TOKEN_KEYS = ("input_tokens", "cached_tokens", "cache_write_tokens", "output_tokens", "reasoning_tokens")


def totals(calls):
    cost = sum((Decimal(c["cost_usd"]) for c in calls if c["cost_usd"] is not None), Decimal(0))
    return {
        "known_cost_usd": float(cost),
        "model_calls": len(calls),
        "reported_calls": sum(c["status"] == "reported" for c in calls),
        "in_progress_calls": sum(c["status"] == "in_progress" for c in calls),
        "unavailable_calls": sum(c["status"] not in {"reported", "in_progress"} for c in calls),
        "unpriced_calls": sum(c["status"] == "reported" and c["cost_usd"] is None for c in calls),
        **{key: sum(c[key] or 0 for c in calls) for key in TOKEN_KEYS},
        "uncached_input_tokens": sum(max(0, (c["input_tokens"] or 0) - (c["cached_tokens"] or 0) - (c["cache_write_tokens"] or 0)) for c in calls),
    }


def groups(calls, key):
    buckets = {}
    for call in calls:
        buckets.setdefault(call[key], []).append(call)
    return buckets


def summarize(run, tasks, calls, tracking, include_calls=False):
    attempted = any(t["attempts"] for t in tasks)
    historical = run["request"]["mode"] == "live" and (
        (tracking is None and attempted) or (tracking is not None and tracking["prior_attempts"] > 0))
    aggregate = totals(calls)
    partial = historical or aggregate["unavailable_calls"] > 0 or aggregate["unpriced_calls"] > 0
    if not calls and run["request"]["mode"] == "demo":
        coverage = "demo"
    elif historical and not calls:
        coverage = "untracked"
    elif partial:
        coverage = "partial"
    else:
        coverage = "recorded"
    by_agent = []
    names = ["main", *[f"analyst-{i + 1}" for i in range(run["request"]["analyst_count"])]]
    for name in names:
        agent_calls = [c for c in calls if c["agent"] == name]
        task_rows = []
        for task_id, entries in groups(agent_calls, "task_id").items():
            task_rows.append({"task_id": task_id, "title": entries[0]["task_title"] or "Unassigned model call",
                "phase": entries[0]["phase"], "status": entries[0]["task_status"],
                "attempts": sorted({c["attempt"] for c in entries}),
                "models": sorted({c["model"] for c in entries}), **totals(entries)})
        by_agent.append({"agent": name, "models": sorted({c["model"] for c in agent_calls}),
            "tasks": task_rows, **totals(agent_calls)})
    by_phase = [{"phase": phase, **totals([c for c in calls if c["phase"] == phase])}
        for phase in ("plan", "analysis", "review", "reconciliation", "report", "unknown")
        if phase != "unknown" or any(c["phase"] == "unknown" for c in calls)]
    snapshots = {c["pricing"] for c in calls if c["pricing"] is not None}
    result = {
        **aggregate, "coverage": coverage, "historical_usage_missing": historical,
        "currency": "USD", "pricing": PRICING,
        "rate_snapshots": [json.loads(value) for value in sorted(snapshots)],
        "by_agent": by_agent, "by_phase": by_phase,
        "updated_at": max((c["updated_at"] for c in calls), default=None),
        "notes": [
            "Estimated API token cost, not an invoice. Rates are saved per call; account discounts, taxes and regional uplifts are excluded.",
            "Input categories are mutually exclusive. Output includes reasoning tokens; reasoning is not charged twice.",
            "Returned usage is retained even when a task fails or is retried. Requests interrupted before usage returns, and provider-side transport retries, may have unobservable charges.",
            "Local Unix sandbox compute is not priced or included in the API token estimate.",
        ],
    }
    if include_calls:
        result["calls"] = [{**c, "pricing": json.loads(c["pricing"]) if c["pricing"] else None,
            "cost_usd": float(Decimal(c["cost_usd"])) if c["cost_usd"] is not None else None} for c in calls]
    return result
