"""Explicit synthetic review records for scripted workflow tests."""


def review_checks(evidence, changed=False):
    return {
        "calculation_status": "reproduced",
        "conclusion_status": "assumption_sensitive" if changed else "robust",
        "assumption_checks": [{
            "original_assumption": "Count all rows as valid observations",
            "alternative_assumption": "Exclude rows with missing lot identifiers",
            "rationale": "Missing identifiers could inflate the usable sample count",
            "status": "tested",
            "baseline_conclusion": "336 usable observations",
            "alternative_conclusion": "Fewer usable observations" if changed else "336 usable observations",
            "conclusion_changed": changed,
            "evidence": [evidence],
            "limitation": "Synthetic fixture; no scientific inference is established",
        }],
    }
