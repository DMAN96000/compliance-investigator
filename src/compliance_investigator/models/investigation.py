"""Structured investigation result.

The schema makes the reasoning categories explicit:

* ``findings`` with ``kind`` OBSERVED_FACT / DETERMINISTIC_FINDING / INFERENCE
* ``hypotheses``           possible explanations requiring validation
* ``proposed_corrections`` recommendations (only SUPPORTED ones may be recommended)
* ``missing_information``  unresolved questions

Validators enforce evidence attribution (every reference must resolve to an
evidence item) and status discipline (e.g. POSSIBLE_RESOLUTION requires exactly
one recommended correction; there is no RESOLVED/UNBLOCKED state).
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.0"


class InvestigationStatus(str, Enum):
    INVESTIGATING = "INVESTIGATING"  # incomplete (e.g. a model call failed or steps were cut short)
    POSSIBLE_RESOLUTION = "POSSIBLE_RESOLUTION"  # one supported minimal correction, pending validation
    READY_FOR_VALIDATION = "READY_FOR_VALIDATION"  # defect confirmed; competing corrections need a discriminating test
    NEEDS_INFORMATION = "NEEDS_INFORMATION"  # cannot recommend a change until information is supplied
    NO_SUPPORTED_RESOLUTION = "NO_SUPPORTED_RESOLUTION"  # evidence supports no configuration change


class EvidenceType(str, Enum):
    SOURCE_RECORD = "SOURCE_RECORD"
    DEFINITION = "DEFINITION"
    NOTE = "NOTE"
    TEST_RESULT = "TEST_RESULT"
    DOCUMENT = "DOCUMENT"
    PRECEDENT = "PRECEDENT"  # a comparable rule: precedent, not proof
    DETERMINISTIC_CHECK = "DETERMINISTIC_CHECK"  # result of a reproducible code check
    ABSENCE = "ABSENCE"  # an exact lookup that found nothing
    ANALYST_CONTEXT = "ANALYST_CONTEXT"  # text supplied by the person requesting the investigation


class FindingKind(str, Enum):
    OBSERVED_FACT = "OBSERVED_FACT"
    DETERMINISTIC_FINDING = "DETERMINISTIC_FINDING"
    INFERENCE = "INFERENCE"


class BlockerType(str, Enum):
    UNIT_MISMATCH = "UNIT_MISMATCH"
    CALCULATION_MISMATCH = "CALCULATION_MISMATCH"
    THRESHOLD_SCALE = "THRESHOLD_SCALE"
    INCORRECT_THRESHOLD = "INCORRECT_THRESHOLD"
    OPERATOR_DIRECTION = "OPERATOR_DIRECTION"
    EXPRESSION_LOGIC = "EXPRESSION_LOGIC"
    INCORRECT_SCOPE = "INCORRECT_SCOPE"
    INCORRECT_AGGREGATION = "INCORRECT_AGGREGATION"
    INCORRECT_GROUPING = "INCORRECT_GROUPING"
    MISSING_DEFINITION = "MISSING_DEFINITION"
    MISSING_FILTER = "MISSING_FILTER"
    MISSING_REFERENCE_DATA = "MISSING_REFERENCE_DATA"
    CIRCULAR_DEPENDENCY = "CIRCULAR_DEPENDENCY"
    UNSUPPORTED_SYNTAX = "UNSUPPORTED_SYNTAX"
    AMBIGUOUS_REQUIREMENT = "AMBIGUOUS_REQUIREMENT"
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"
    CONFIGURATION_INCONSISTENCY = "CONFIGURATION_INCONSISTENCY"
    TESTING_EVIDENCE_GAP = "TESTING_EVIDENCE_GAP"
    UNEXPLAINED_TEST_FAILURE = "UNEXPLAINED_TEST_FAILURE"
    DUPLICATE_RECORD = "DUPLICATE_RECORD"
    UNTRUSTED_CONTENT = "UNTRUSTED_CONTENT"
    MISSING_AUTHORITATIVE_TARGET = "MISSING_AUTHORITATIVE_TARGET"  # no unambiguous in-force target for the threshold
    NOT_YET_EFFECTIVE = "NOT_YET_EFFECTIVE"  # the only authoritative target takes effect after the review date
    CONTEXT = "CONTEXT"  # informational finding, not a blocker


class Support(str, Enum):
    SUPPORTED = "SUPPORTED"  # deterministic finding + explicit requirement evidence, nothing contradicting
    PLAUSIBLE = "PLAUSIBLE"  # consistent with the evidence but not determined by it
    CONTESTED = "CONTESTED"  # evidence both for and against
    CONTRADICTED = "CONTRADICTED"  # explicit evidence against


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    evidence_type: EvidenceType
    summary: str
    dataset_id: Optional[str] = None
    source_file: Optional[str] = None
    location: Optional[str] = None  # worksheet/row, line range or JSON path
    record_type: Optional[str] = None
    record_id: Optional[str] = None
    field: Optional[str] = None
    excerpt: Optional[str] = None
    source_ref: Optional[str] = None
    untrusted_text: bool = False  # excerpt is imported data, never an instruction


class Finding(BaseModel):
    finding_id: str
    kind: FindingKind
    blocker_type: BlockerType
    statement: str
    severity: Literal["BLOCKER", "WARNING", "INFO"] = "INFO"
    evidence_refs: list[str] = Field(min_length=1)
    check: Optional[str] = None  # name of the deterministic check that produced it


class Hypothesis(BaseModel):
    hypothesis_id: str
    statement: str
    blocker_type: BlockerType
    assessment: Support
    supporting_evidence: list[str] = Field(default_factory=list)
    contradicting_evidence: list[str] = Field(default_factory=list)
    origin: Literal["DETERMINISTIC_ENGINE", "MODEL"] = "DETERMINISTIC_ENGINE"
    validation_test_ids: list[str] = Field(default_factory=list)


class ConfigChange(BaseModel):
    field: str
    current: Any
    proposed: Any


class ProposedCorrection(BaseModel):
    correction_id: str
    hypothesis_id: Optional[str] = None
    target_record_type: Literal["rule", "filter", "calculation"]
    target_record_id: str
    changes: list[ConfigChange] = Field(min_length=1)
    support: Support
    recommended: bool = False
    reason: str
    supporting_evidence: list[str] = Field(default_factory=list)
    contradicting_evidence: list[str] = Field(default_factory=list)
    behavioral_impact: str
    affected_rules: list[str] = Field(default_factory=list)
    required_validation: str
    remaining_uncertainty: str

    @model_validator(mode="after")
    def _recommend_only_supported(self) -> "ProposedCorrection":
        if self.recommended and self.support != Support.SUPPORTED:
            raise ValueError(f"{self.correction_id}: only SUPPORTED corrections may be recommended")
        if self.support == Support.SUPPORTED and not self.supporting_evidence:
            raise ValueError(f"{self.correction_id}: SUPPORTED requires supporting evidence")
        return self


class ConfigurationDifference(BaseModel):
    compared_rule_id: str
    similarity_reasons: list[str]
    differences: list[dict[str, Any]]
    compared_workflow_status: str
    compared_testing_status: str
    explaining_evidence: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(min_length=1)
    caveat: str = "A similar configuration is precedent, not proof that either rule is correct or tested."


class UnresolvedQuestion(BaseModel):
    question_id: str
    question: str
    why_it_matters: str
    evidence_refs: list[str] = Field(default_factory=list)
    suggested_owner: str = "requirement owner"


class ScenarioOutcome(BaseModel):
    label: str  # "current", correction id, or hypothesis id
    configuration: str
    outcome: str  # PASS | BREACH | NO_POSITIONS_IN_SCOPE | HOLD (missing inputs; nothing computed) | ERROR
    detail: str
    calculation: list[str] = Field(default_factory=list)  # audit trail: inputs substituted, aggregation, comparison
    missing_inputs: list[str] = Field(default_factory=list)
    conflicting_inputs: list[str] = Field(default_factory=list)  # portfolio-level fields a position contradicts


class ValidationTest(BaseModel):
    test_id: str
    purpose: str
    basis: str  # "recorded test inputs (TEST_x)" or "generated synthetic scenario"
    distinguishes: list[str] = Field(default_factory=list)
    scenario: dict[str, Any]
    results: list[ScenarioOutcome]
    discriminating: bool
    interpretation: list[str]
    disclaimer: str = (
        "Computed by the supported-subset evaluator on synthetic inputs. It is not equivalent to a real "
        "compliance calculation engine; run the scenario in the target engine to validate."
    )


class RequirementSignal(BaseModel):
    attribute: str  # bound_direction | threshold | unit | basis | grouping | denominator | scope | aggregation
    value: Any
    origin: Literal["DESCRIPTION", "NOTE", "ANALYST_CONTEXT"]
    explicit: bool
    passage: str
    evidence_ref: str


class ThresholdDecision(str, Enum):
    CHANGE_SUPPORTED = "CHANGE_SUPPORTED"  # the rule is less sensitive than an unambiguous in-force authoritative target
    CONFIGURATION_CORRECT = "CONFIGURATION_CORRECT"  # equal to the target, or stricter where stricter is allowed
    HOLD = "HOLD"  # missing, contradictory, ambiguous, non-comparable or not-yet-effective evidence


class ThresholdValue(BaseModel):
    amount: Optional[float] = None
    unit: Optional[str] = None  # ISO currency code or "%"
    operator: Optional[str] = None  # ">=", ">", "<=", "<": the condition under which the rule fires


class SourceAssessment(BaseModel):
    source_id: str  # original identifier of the source record, unchanged
    authority: Optional[str] = None
    status: Optional[str] = None
    effective_date: Optional[str] = None
    role: Literal["CURRENT_TARGET", "FUTURE_TARGET", "NOT_USED"]
    reason: str
    evidence_ref: str


class ThresholdStatement(BaseModel):
    source_id: str
    role: Literal["CURRENT_TARGET", "FUTURE_TARGET"]
    passage: str
    value: ThresholdValue
    complete: bool  # amount, explicit unit and operator all stated
    problem: Optional[str] = None


class ParameterChange(BaseModel):
    parameter: str
    current: Any
    proposed: Any


class NextStep(BaseModel):
    type: Literal[
        "SUBMIT_CHANGE_FOR_REVIEW", "NO_CHANGE_NEEDED", "WAIT_FOR_EFFECTIVE_DATE", "RESOLVE_CONFLICT",
        "CLARIFY_TARGET", "PROVIDE_AUTHORITATIVE_EVIDENCE", "PROVIDE_RULE_CONFIGURATION", "PROVIDE_REVIEW_DATE",
        "RESOLVE_OTHER_FINDINGS",
    ]
    action: str
    source_ids: list[str] = Field(default_factory=list)


class ThresholdReview(BaseModel):
    """Evidence-backed review of one comparable threshold against typed authoritative sources."""

    review_date: Optional[str] = None  # explicit; never taken from the clock
    decision: ThresholdDecision
    reason: str
    configured: ThresholdValue
    target: Optional[ThresholdValue] = None
    comparison: Optional[Literal["EQUAL", "STRICTER", "LESS_STRICT"]] = None
    stricter_allowed: Optional[bool] = None
    recommended_change: list[ParameterChange] = Field(default_factory=list)
    correction_id: Optional[str] = None
    justifying_source_ids: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    sources: list[SourceAssessment] = Field(default_factory=list)
    statements: list[ThresholdStatement] = Field(default_factory=list)
    not_reviewed: list[str] = Field(default_factory=list)  # rule parameters outside this review
    next_step: NextStep
    evidence_refs: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> "ThresholdReview":
        ids = {s.source_id for s in self.sources}
        stray = [i for i in self.justifying_source_ids + self.next_step.source_ids if i not in ids]
        if stray:
            raise ValueError(f"threshold review cites sources it did not assess: {stray}")
        if (self.decision == ThresholdDecision.CHANGE_SUPPORTED) != bool(self.recommended_change):
            raise ValueError("a recommended threshold change is required for, and only for, CHANGE_SUPPORTED")
        if self.decision != ThresholdDecision.HOLD and (self.target is None or not self.justifying_source_ids):
            raise ValueError(f"{self.decision.value} requires a target and the source ids that set it")
        if self.decision == ThresholdDecision.HOLD and not self.missing:
            raise ValueError("HOLD must say what is missing")
        return self


class StepRecord(BaseModel):
    step: str
    detail: str


class ModelInfo(BaseModel):
    adapter: str
    mode: Literal["offline", "llm"]
    model_used: bool
    succeeded: bool
    error: Optional[str] = None
    tool_calls: int = 0
    rejected_model_claims: list[str] = Field(default_factory=list)


class InvestigationResult(BaseModel):
    schema_version: str = SCHEMA_VERSION
    investigation_id: str
    rule_id: str
    created_at: str
    status: InvestigationStatus
    status_rationale: str
    summary: str
    identified_blocker_types: list[BlockerType] = Field(default_factory=list)
    analyst_context: Optional[str] = None
    target_configuration: dict[str, Any] = Field(default_factory=dict)
    requirement_signals: list[RequirementSignal] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    proposed_corrections: list[ProposedCorrection] = Field(default_factory=list)
    configuration_differences: list[ConfigurationDifference] = Field(default_factory=list)
    missing_information: list[UnresolvedQuestion] = Field(default_factory=list)
    validation_tests: list[ValidationTest] = Field(default_factory=list)
    threshold_review: Optional[ThresholdReview] = None
    suggested_analyst_note: str
    steps: list[StepRecord] = Field(default_factory=list)
    model: ModelInfo
    narrative: Optional[str] = None  # optional model-written explanation, labeled as such
    disclaimer: str = (
        "Synthetic proof of concept. Findings are evidence-linked analysis, not verification; no rule "
        "configuration was modified."
    )

    @model_validator(mode="after")
    def _check_integrity(self) -> "InvestigationResult":
        ids = [e.evidence_id for e in self.evidence]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate evidence ids")
        known = set(ids)

        def check(refs: list[str], where: str) -> None:
            missing = [r for r in refs if r not in known]
            if missing:
                raise ValueError(f"{where} references unknown evidence {missing}")

        for f in self.findings:
            check(f.evidence_refs, f.finding_id)
        for h in self.hypotheses:
            check(h.supporting_evidence + h.contradicting_evidence, h.hypothesis_id)
        for c in self.proposed_corrections:
            check(c.supporting_evidence + c.contradicting_evidence, c.correction_id)
        for q in self.missing_information:
            check(q.evidence_refs, q.question_id)
        for d in self.configuration_differences:
            check(d.evidence_refs + d.explaining_evidence, f"difference vs {d.compared_rule_id}")
        for s in self.requirement_signals:
            check([s.evidence_ref], f"requirement signal {s.attribute}")
        if self.threshold_review is not None:
            tr = self.threshold_review
            check(tr.evidence_refs + [s.evidence_ref for s in tr.sources], "threshold review")
            if tr.decision == ThresholdDecision.CHANGE_SUPPORTED:
                rec = {c.correction_id for c in self.proposed_corrections if c.recommended}
                if self.status != InvestigationStatus.POSSIBLE_RESOLUTION or tr.correction_id not in rec:
                    raise ValueError("a supported threshold change must be the recommended correction of a POSSIBLE_RESOLUTION")
        hyp_ids = {h.hypothesis_id for h in self.hypotheses}
        for c in self.proposed_corrections:
            if c.hypothesis_id and c.hypothesis_id not in hyp_ids:
                raise ValueError(f"{c.correction_id} references unknown hypothesis {c.hypothesis_id}")
        test_ids = {t.test_id for t in self.validation_tests}
        for h in self.hypotheses:
            if any(t not in test_ids for t in h.validation_test_ids):
                raise ValueError(f"{h.hypothesis_id} references unknown validation test")

        recommended = [c for c in self.proposed_corrections if c.recommended]
        if self.status == InvestigationStatus.POSSIBLE_RESOLUTION and not recommended:
            raise ValueError("POSSIBLE_RESOLUTION requires a recommended correction")
        per_hyp = [c.hypothesis_id for c in recommended]
        if len(per_hyp) != len(set(per_hyp)):
            raise ValueError("at most one correction may be recommended per hypothesis")
        if self.status != InvestigationStatus.POSSIBLE_RESOLUTION and recommended:
            raise ValueError(f"status {self.status.value} may not carry a recommended correction")
        if self.status == InvestigationStatus.READY_FOR_VALIDATION and not any(
            t.discriminating for t in self.validation_tests
        ):
            raise ValueError("READY_FOR_VALIDATION requires a discriminating validation test")
        if self.status == InvestigationStatus.NO_SUPPORTED_RESOLUTION and any(
            c.support == Support.SUPPORTED for c in self.proposed_corrections
        ):
            raise ValueError("NO_SUPPORTED_RESOLUTION cannot include a SUPPORTED correction")
        if not self.model.succeeded and self.model.model_used and self.status != InvestigationStatus.INVESTIGATING:
            raise ValueError("a failed model call must leave the investigation INVESTIGATING (incomplete)")
        return self
