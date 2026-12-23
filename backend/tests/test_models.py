from backend.tests.review_fixtures import review_checks
import pytest
from pydantic import ValidationError

from backend.app.models import Review


def agreement():
    return {
        **review_checks({"source": "output/sensitivity.json", "observation": "No missing identifiers; count unchanged", "method": "Compare all rows with rows having lot identifiers", "supports": True}),
        "verdict": "agree",
        "summary": "The central comparison was reproduced with no unresolved concerns.",
        "reproduced_checks": [{
            "source": "data/example.csv",
            "observation": "The cohort totals match the reported comparison.",
            "method": "Recomputed totals by cohort from the original input.",
            "supports": True,
        }],
        "contradictions": [],
        "required_followup": [],
    }


def test_clean_agreement_is_valid():
    assert Review.model_validate(agreement()).verdict == "agree"


@pytest.mark.parametrize("changes", [
    {"reproduced_checks": []},
    {"contradictions": ["The cohort totals disagree."]},
    {"required_followup": ["Recompute after excluding missing values."]},
])
def test_agreement_rejects_unverified_or_unresolved_review(changes):
    with pytest.raises(ValidationError):
        Review.model_validate({**agreement(), **changes})


@pytest.mark.parametrize("verdict", ["challenge", "inconclusive"])
def test_nonagreement_can_record_required_followup(verdict):
    review = Review.model_validate({
        **agreement(),
        "verdict": verdict,
        "summary": "Missing values may affect the comparison.",
        "required_followup": ["Recompute after excluding missing values."],
    })
    assert review.required_followup


@pytest.mark.parametrize("changes", [
    {"calculation_status": "discrepant"},
    {"calculation_status": "unverified"},
    {"conclusion_status": "unsupported"},
    {"conclusion_status": "inconclusive"},
    {"assumption_checks": []},
])
def test_recomputation_alone_cannot_establish_agreement(changes):
    with pytest.raises(ValidationError):
        Review.model_validate({**agreement(), **changes})


def test_matching_calculations_can_have_assumption_sensitive_conclusion():
    data = agreement()
    data.update(review_checks(data["reproduced_checks"][0], changed=True))
    with pytest.raises(ValidationError):
        Review.model_validate(data)  # Cannot agree when the conclusion changes.
    data["verdict"] = "challenge"
    data["required_followup"] = ["Determine which sample definition is defensible"]
    review = Review.model_validate(data)
    assert review.calculation_status == "reproduced"
    assert review.conclusion_status == "assumption_sensitive"
    data["conclusion_status"] = "robust"
    with pytest.raises(ValidationError):
        Review.model_validate(data)


@pytest.mark.parametrize("changes", [
    {"evidence": []}, {"conclusion_changed": None},
    {"alternative_assumption": ""}, {"rationale": ""},
])
def test_tested_assumptions_require_evidence_and_conclusion_comparison(changes):
    data = agreement()
    data["assumption_checks"][0].update(changes)
    with pytest.raises(ValidationError):
        Review.model_validate(data)


def test_assumption_sensitive_status_requires_demonstrated_change():
    with pytest.raises(ValidationError):
        Review.model_validate({**agreement(), "verdict": "challenge", "conclusion_status": "assumption_sensitive"})


def unavailable_review():
    data = agreement()
    data.update(verdict="inconclusive", conclusion_status="inconclusive")
    data["assumption_checks"][0].update(
        status="unavailable", conclusion_changed=None, evidence=[],
        alternative_conclusion="Unknown without identifiers",
        limitation="Lot identifiers were not provided",
    )
    return data


def test_unavailable_assumption_preserves_matching_calculation_without_agreement():
    data = unavailable_review()
    assert Review.model_validate(data).calculation_status == "reproduced"
    for changes in [{"verdict": "agree"}, {"conclusion_status": "robust"}, {"conclusion_status": "unsupported"}]:
        with pytest.raises(ValidationError):
            Review.model_validate({**data, **changes})


@pytest.mark.parametrize("changes", [
    {"limitation": " "}, {"conclusion_changed": False},
    {"evidence": agreement()["reproduced_checks"]},
])
def test_unavailable_test_cannot_claim_results_or_hide_missing_evidence(changes):
    data = unavailable_review()
    data["assumption_checks"][0].update(changes)
    with pytest.raises(ValidationError):
        Review.model_validate(data)
