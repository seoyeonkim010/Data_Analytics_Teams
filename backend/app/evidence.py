"""Small deterministic evidence indexes; full checkpointed results stay retrievable."""


def task_record(task):
    return {key: task[key] for key in ("id", "task_key", "kind", "title", "agent", "status", "result")}


def task_summary(task):
    summary = {key: task[key] for key in ("id", "task_key", "kind", "title", "agent", "status")}
    result = task["result"]
    if result is None:
        return summary
    truncated = False

    def text(value, limit):
        nonlocal truncated
        value = str(value)
        if len(value) > limit:
            truncated = True
            return value[:limit] + "…"
        return value

    def items(values, count=2):
        nonlocal truncated
        truncated |= len(values) > count
        return [text(v, 240) for v in values[:count]]

    for key in ("assessment", "verdict", "calculation_status", "conclusion_status"):
        if key in result:
            summary[key] = result[key]
    for key, limit in (("hypothesis", 500), ("conclusion", 700), ("summary", 700), ("rationale", 300)):
        if key in result:
            summary[key] = text(result[key], limit)
    for key in ("counter_evidence", "limitations", "contradictions", "required_followup"):
        if key in result:
            summary[key] = items(result[key])
            summary[f"{key}_count"] = len(result[key])
    if "assumption_checks" in result:
        checks = result["assumption_checks"]
        summary["assumption_check_count"] = len(checks)
        summary["assumption_checks_preview"] = [{
            "original_assumption": text(check["original_assumption"], 200),
            "alternative_assumption": text(check["alternative_assumption"], 200),
            "status": check["status"], "conclusion_changed": check["conclusion_changed"],
            "baseline_conclusion": text(check["baseline_conclusion"], 240),
            "alternative_conclusion": text(check["alternative_conclusion"], 240),
            "limitation": text(check["limitation"], 240),
        } for check in checks[:2]]
        # The preview omits methods and quantitative evidence; retrieve full checks.
        truncated |= bool(checks)
    evidence = result.get("evidence", result.get("reproduced_checks", []))
    if evidence:
        summary["evidence_preview"] = [{"source": text(e["source"], 200),
            "observation": text(e["observation"], 360), "supports": e["supports"]} for e in evidence[:2]]
        truncated |= len(evidence) > 2
    summary["evidence_count"] = len(evidence)
    summary["summary_truncated"] = truncated
    summary["details_available"] = True
    return summary


def read_evidence(store, run_id, task_ids, allowed_ids=None):
    """Return only permitted completed results, never another run or raw SDK history."""
    if not 1 <= len(task_ids) <= 12 or len(set(task_ids)) != len(task_ids):
        return {"status": "rejected", "reason": "Request 1–12 distinct evidence task IDs"}
    tasks = {t["id"]: t for t in store.tasks(run_id) if t["status"] == "completed" and t["kind"] != "report"}
    if any(task_id not in tasks or (allowed_ids is not None and task_id not in allowed_ids) for task_id in task_ids):
        return {"status": "rejected", "reason": "Only permitted completed evidence from this investigation is available"}
    return {"status": "completed", "tasks": [task_record(tasks[task_id]) for task_id in task_ids]}
