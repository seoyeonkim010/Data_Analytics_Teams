from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator


class RunRequest(BaseModel):
    goal: str = Field(min_length=5, max_length=2000)
    objective: str = Field(default="", max_length=6000)
    data_folder: str = Field(default="examples/data", max_length=1000)
    analyst_count: int = Field(default=3, ge=2, le=6)
    skills: list[str] = Field(default_factory=lambda: ["scientific-inquiry", "data-quality", "peer-review", "report-writing"])
    mode: Literal["live", "demo"] = "live"

    @field_validator("skills")
    @classmethod
    def bounded_skills(cls, value):
        if len(value) > 20 or len(set(value)) != len(value):
            raise ValueError("Select at most 20 distinct skills")
        return value


class TaskSpec(BaseModel):
    title: str = Field(min_length=5, max_length=200)
    hypothesis: str = Field(min_length=10, max_length=3000)
    approach: str = Field(min_length=10, max_length=3000)
    category: Literal["data_quality", "domain", "alternative", "exploratory"]
    falsification: str = Field(min_length=10, max_length=2000)


class Plan(BaseModel):
    rationale: str
    tasks: list[TaskSpec] = Field(min_length=3, max_length=12)


class Evidence(BaseModel):
    source: str = Field(description="Workspace-relative input file and precise rows/columns or output artifact path")
    observation: str
    method: str = Field(description="Reproducible calculation or saved script and its parameters")
    supports: bool


class Finding(BaseModel):
    hypothesis: str
    conclusion: str
    assessment: Literal["supported", "refuted", "inconclusive"]
    evidence: list[Evidence]
    counter_evidence: list[str]
    limitations: list[str]
    alternatives: list[str]
    artifacts: list[str] = Field(description="Relative output paths containing scripts, tables, or charts")


    @model_validator(mode="after")
    def require_evidence_for_decisive_assessment(self):
        if self.assessment != "inconclusive" and not self.evidence:
            raise ValueError("Supported or refuted findings require recorded evidence")
        return self


class AssumptionCheck(BaseModel):
    original_assumption: str = Field(min_length=1)
    alternative_assumption: str = Field(min_length=1)
    rationale: str = Field(min_length=1, description="Why this alternative is plausible and consequential for the claim")
    status: Literal["tested", "unavailable"]
    baseline_conclusion: str = Field(min_length=1)
    alternative_conclusion: str = Field(min_length=1, description="Conclusion under the alternative, or explicitly unknown when unavailable")
    conclusion_changed: bool | None = Field(description="Change in direction, assessment, scope or recommended action; null only when unavailable")
    evidence: list[Evidence]
    limitation: str = Field(description="Missing evidence when unavailable; remaining limits when tested")

    @model_validator(mode="after")
    def require_test_or_missing_evidence(self):
        if self.status == "tested":
            if not self.evidence or self.conclusion_changed is None:
                raise ValueError("Tested assumptions require evidence and an explicit conclusion comparison")
        elif self.conclusion_changed is not None or self.evidence or not self.limitation.strip():
            raise ValueError("Unavailable assumption tests require a missing-evidence limitation, no test evidence and an unknown conclusion change")
        return self


class Review(BaseModel):
    verdict: Literal["agree", "challenge", "inconclusive"] = Field(
        description="Agree only with reproduced calculations, a conclusion robust to tested assumptions and no unresolved concerns; otherwise challenge or inconclusive"
    )
    summary: str
    calculation_status: Literal["reproduced", "discrepant", "unverified"]
    conclusion_status: Literal["robust", "assumption_sensitive", "unsupported", "inconclusive"] = Field(
        description="Robust only within the tested alternatives; matching calculations alone do not establish robustness"
    )
    reproduced_checks: list[Evidence]
    assumption_checks: list[AssumptionCheck] = Field(min_length=1)
    contradictions: list[str]
    required_followup: list[str] = Field(
        description="Specific checks needed to address review concerns, not optional future research; must be empty for agree"
    )


    @model_validator(mode="after")
    def require_reproduced_check_for_agreement(self):
        if self.calculation_status == "reproduced" and not self.reproduced_checks:
            raise ValueError("Reproduced calculations require recorded checks")
        changed = any(check.conclusion_changed is True for check in self.assumption_checks)
        unavailable = any(check.status == "unavailable" for check in self.assumption_checks)
        if unavailable and self.conclusion_status != "inconclusive":
            raise ValueError("Unavailable material assumption tests require an inconclusive conclusion status")
        if self.conclusion_status == "robust" and (changed or unavailable):
            raise ValueError("Robust conclusions require tested alternatives with no conclusion changes")
        if self.conclusion_status == "assumption_sensitive" and not changed:
            raise ValueError("Assumption-sensitive conclusions require a demonstrated conclusion change")
        if self.verdict == "agree":
            if self.calculation_status != "reproduced" or self.conclusion_status != "robust":
                raise ValueError("Peer agreement requires reproduced calculations and a conclusion robust to tested assumptions")
            if self.contradictions or self.required_followup:
                raise ValueError("Peer agreement requires no unresolved contradictions or required follow-up")
        return self


class Report(BaseModel):
    title: str
    summary: str = Field(description="Concise executive summary with the best supported conclusion, business implication, recommended action and material uncertainty")
    markdown: str = Field(description="Executive report body with a quantitative evidence table, Markdown chart images from verified local artifacts where useful, source/task citations, hypothesis matrix, prioritized actions, disagreements, limitations and supporting methods. The app adds the title, summary and audit appendix.")
