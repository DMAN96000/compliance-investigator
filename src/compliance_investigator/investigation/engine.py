"""Deterministic investigation engine (Layer A).

The engine follows the investigation steps of the brief:

1. load the rule            6. identify possible blockers (deterministic checks)
2. understand requirement   7. develop hypotheses (supporting / contradicting evidence)
3. inspect configuration    8. evaluate candidate corrections (smallest first)
4. resolve dependencies     9. build discriminating validation tests
5. compare similar rules   10. assemble the structured result

All decisions here are reproducible Python. The optional AI layer may add
narrative and model-originated hypotheses but cannot change these findings or
upgrade the status (see ``agents/agent.py``).
"""

from __future__ import annotations

import difflib
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..expressions.dependencies import (
    DefinitionIndex,
    DependencyReport,
    is_filter_reference,
    resolve_definition_dependencies,
    resolve_rule_dependencies,
    rule_shape,
    rules_using_definition,
)
from ..expressions.evaluator import NOT_EVALUATED, RuleConfig, RuleEvaluation, evaluate_rule
from ..expressions.parser import BinOp, BoolOp, Compare, InList, Node, Num, Ref, Str, parse, to_text
from ..ingestion.pipeline import utc_now
from ..models.investigation import (
    BlockerType,
    ConfigChange,
    ConfigurationDifference,
    EvidenceType,
    Finding,
    FindingKind,
    Hypothesis,
    InvestigationResult,
    InvestigationStatus,
    ModelInfo,
    NextStep,
    ParameterChange,
    ProposedCorrection,
    RequirementSignal,
    SourceAssessment,
    StepRecord,
    Support,
    ThresholdDecision,
    ThresholdReview,
    ThresholdStatement,
    ThresholdValue,
    UnresolvedQuestion,
    ValidationTest,
)
from ..models.records import (
    CalculationDefinition,
    ComplianceRule,
    ReusableFilter,
    TestOutcome,
    TestResult,
    Unit,
)
from ..retrieval.applicability import assess_tests
from ..retrieval.service import RetrievalService, is_stated, rule_config, rule_conflicts, testing_status
from ..storage.database import Store
from .evidence import EvidenceLedger, looks_like_instruction
from .requirements import TextSignals, canonical_threshold, extract
from .threshold_review import PASS_WHEN_FIRES_IS, Outcome, applies as threshold_review_applies, review_threshold
from .validation import (
    NamedConfig,
    check_scenarios,
    is_discriminating,
    outcome_distinct,
    outcomes,
    run_configs,
    search_discriminating_scenario,
)

RELATIVE_UNITS = {"PERCENT", "RATIO", "BPS"}
GAP_TYPES = {
    BlockerType.DUPLICATE_RECORD,  # only at BLOCKER severity: records of the rule disagree (authority unresolved)
    BlockerType.MISSING_DEFINITION, BlockerType.MISSING_FILTER, BlockerType.MISSING_REFERENCE_DATA,
    BlockerType.CIRCULAR_DEPENDENCY, BlockerType.UNSUPPORTED_SYNTAX, BlockerType.CONFLICTING_EVIDENCE,
    BlockerType.TESTING_EVIDENCE_GAP, BlockerType.MISSING_AUTHORITATIVE_TARGET, BlockerType.NOT_YET_EFFECTIVE,
}
FLIP = {"<=": ">=", ">=": "<=", "<": ">", ">": "<"}
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DENOMINATOR_OF = {"FIELD_PORTFOLIO_NAV": "NAV", "FIELD_PORTFOLIO_TOTAL_MV": "TMV", "CALC_ADJ_NAV": "ADJUSTED_NAV"}


def _unit(rule_or_calc: Any, attr: str) -> Optional[str]:
    v = getattr(rule_or_calc, attr, None)
    v = getattr(v, "value", v)
    return None if v in (None, "UNKNOWN") else v


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.0f}" if abs(v) >= 1000 and v.is_integer() else f"{v:g}"
    return str(v)


def _outcome_word(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    m = re.match(r"\s*(PASS|BREACH|ERROR)\b", text.upper())
    return m.group(1) if m else None


@dataclass
class _Hyp:
    key: str
    statement: str
    blocker: BlockerType
    defect: bool  # backed by a deterministic/explicit defect finding
    supporting: list[str] = field(default_factory=list)
    contradicting: list[str] = field(default_factory=list)
    assessment: Optional[Support] = None


@dataclass
class _Cand:
    key: str
    hyp: str
    target_type: str
    target_id: str
    changes: list[tuple[str, Any, Any]]
    support: Support
    reason: str
    supporting: list[str] = field(default_factory=list)
    contradicting: list[str] = field(default_factory=list)
    impact: str = ""
    validation: str = ""
    uncertainty: str = ""
    config: Optional[RuleConfig] = None
    unit: Optional[str] = None
    affected_rules: list[str] = field(default_factory=list)
    test_ids: list[str] = field(default_factory=list)
    # An inference-level candidate with textual support may become SUPPORTED when a recorded
    # failed test is reproduced: current config -> observed result, candidate -> expected result.
    upgrade_on_test: bool = False


class _Ctx:
    def __init__(self, engine: "InvestigationEngine", rule: ComplianceRule, occurrences: list[ComplianceRule], blocker: Optional[str],
                 review_date: Optional[str] = None):
        self.engine = engine
        self.review_date = review_date
        self.threshold_review: Optional[Outcome] = None
        self.threshold_refs: dict[str, Any] = {}
        self.scenarios: list[dict[str, Any]] = []
        self.store = engine.store
        self.retrieval = engine.retrieval
        self.index: DefinitionIndex = engine.retrieval.index
        self.rule = rule
        self.occurrences = occurrences
        self.blocker = blocker
        self.ledger = EvidenceLedger()
        self.findings: list[Finding] = []
        self.hyps: dict[str, _Hyp] = {}
        self.cands: dict[str, _Cand] = {}
        self.questions: list[UnresolvedQuestion] = []
        self.diffs: list[ConfigurationDifference] = []
        self.vtests: list[ValidationTest] = []
        self.steps: list[StepRecord] = []
        self.signals: list[RequirementSignal] = []
        self.dictionary = list(self.store.iter_records("dictionary_term"))
        self.notes = sorted(self.store.records_where_json("note", "rule_id", rule.rule_id, 500),
                            key=lambda n: (n.timestamp or "", n.note_id))
        self.all_tests: list[TestResult] = sorted(self.store.records_where_json("test_result", "rule_id", rule.rule_id, 500),
                                                  key=lambda t: (t.timestamp or "", t.test_id))
        # Only applicable tests are evidence. Tests explicitly marked obsolete, superseded, for another rule
        # version or out of scope are set aside (and cited) by _check_test_applicability.
        self.tests, self.excluded_tests = assess_tests(self.all_tests, rule, self.notes)
        self.desc: TextSignals = extract(rule.description, self.dictionary)
        self.note_signals: list[tuple[Any, TextSignals]] = [(n, extract(n.text, self.dictionary)) for n in self.notes]
        self.shape = rule_shape(rule.expression)
        self.deps: DependencyReport = resolve_rule_dependencies(rule, self.index)
        self.calc: Optional[CalculationDefinition] = self.index.calc(rule.calculation_field) if rule.calculation_field else None
        self.filter: Optional[ReusableFilter] = (
            self.index.filt(rule.security_filter.strip()) if is_filter_reference(rule.security_filter) else None
        )
        self.reproductions: dict[str, dict[str, Any]] = {}  # test_id -> info
        self.authority_conflict: list[str] = []  # fields on which records of this rule disagree

    # ------------------------------------------------------------ helpers
    def step(self, name: str, detail: str) -> None:
        self.steps.append(StepRecord(step=name, detail=detail))

    def finding(self, kind: FindingKind, blocker: BlockerType, statement: str, refs: list[str],
                severity: str = "INFO", check: Optional[str] = None) -> str:
        fid = f"F{len(self.findings) + 1}"
        self.findings.append(Finding(finding_id=fid, kind=kind, blocker_type=blocker, statement=statement,
                                     severity=severity, evidence_refs=list(dict.fromkeys(refs)), check=check))
        return fid

    def question(self, text: str, why: str, refs: list[str], owner: str = "requirement owner") -> None:
        if any(q.question == text for q in self.questions):
            return
        self.questions.append(UnresolvedQuestion(question_id=f"Q{len(self.questions) + 1}", question=text,
                                                 why_it_matters=why, evidence_refs=list(dict.fromkeys(refs)),
                                                 suggested_owner=owner))

    def hyp(self, key: str, statement: str, blocker: BlockerType, defect: bool, supporting: list[str]) -> _Hyp:
        if key not in self.hyps:
            self.hyps[key] = _Hyp(key, statement, blocker, defect)
        h = self.hyps[key]
        h.supporting.extend(r for r in supporting if r not in h.supporting)
        h.defect = h.defect or defect
        return h

    def cand(self, c: _Cand) -> _Cand:
        if c.key in self.cands:
            existing = self.cands[c.key]
            existing.supporting.extend(r for r in c.supporting if r not in existing.supporting)
            return existing
        self.cands[c.key] = c
        return c

    def rule_ev(self, fld: str, summary: str) -> str:
        return self.ledger.record_field(self.rule, fld, summary)

    def current_config(self) -> RuleConfig:
        r = self.rule
        return RuleConfig(
            calculation_field=r.calculation_field, security_filter=r.security_filter,
            operator=self.shape.operator, threshold=r.threshold if r.threshold is not None else self.shape.threshold,
            aggregation=r.aggregation.value if r.aggregation.value != "UNKNOWN" else "SUM",
            grouping=r.grouping.value if r.grouping.value != "UNKNOWN" else "PORTFOLIO",
        )

    def config_with(self, **changes: Any) -> RuleConfig:
        cfg = self.current_config()
        for k, v in changes.items():
            setattr(cfg, k, v)
        return cfg

    def desc_signal(self, attribute: str) -> Optional[Any]:
        sigs = self.desc.get(attribute)
        return sigs[0] if sigs else None

    def signal_ev(self, origin: str, attribute: str, value: Any, passage: str, record: Any = None) -> str:
        if origin == "DESCRIPTION":
            ref = self.ledger.record_field(self.rule, "description", "Rule description (explicit requirement wording)")
        elif origin == "NOTE":
            ref = self.ledger.record_field(record, "text", f"Historical note by {record.author or 'unknown author'} "
                                                           f"({record.timestamp or 'undated'})", etype=EvidenceType.NOTE)
        else:
            ref = self.ledger.analyst_context(self.blocker or "")
        if not any(s.attribute == attribute and s.evidence_ref == ref and s.value == value for s in self.signals):
            self.signals.append(RequirementSignal(attribute=attribute, value=value, origin=origin, explicit=origin == "DESCRIPTION",
                                                  passage=passage, evidence_ref=ref))
        return ref


class InvestigationEngine:
    def __init__(self, store: Store, clock: Callable[[], str] = utc_now,
                 id_factory: Optional[Callable[[str], str]] = None, max_similar: int = 5):
        self.store = store
        self.retrieval = RetrievalService(store)
        self.clock = clock
        self.id_factory = id_factory or (lambda rule_id: f"INV-{rule_id}-{uuid.uuid4().hex[:8]}")
        self.max_similar = max_similar

    # ================================================================ entry
    def investigate(self, rule_id: str, blocker: Optional[str] = None, review_date: Optional[str] = None,
                    scenarios: Optional[list[dict[str, Any]]] = None) -> InvestigationResult:
        """``review_date`` (YYYY-MM-DD) is the as-of date for source effectiveness; it is never taken from the clock.
        ``scenarios`` are analyst-supplied synthetic inputs (see ``validation.check_scenarios``); each is evaluated
        against the current configuration and every evaluable candidate, with the calculation shown."""
        scenarios = check_scenarios(scenarios) if scenarios else []
        self.retrieval.refresh()
        created = self.clock()
        inv_id = self.id_factory(rule_id)
        occurrences = self.retrieval.rule_records(rule_id)
        if not occurrences:
            return self._not_found(inv_id, rule_id, created, blocker)
        ctx = _Ctx(self, occurrences[0], occurrences, blocker, review_date)
        ctx.scenarios = scenarios

        self._step1_load(ctx)
        self._step2_requirement(ctx)
        self._step3_configuration(ctx)
        self._step4_dependencies(ctx)
        self._step5_comparables(ctx)
        self._step6_checks(ctx)
        self._step7_tests(ctx)
        self._step8_assess(ctx)
        self._step9_validation(ctx)
        return self._step10_assemble(ctx, inv_id, created)

    def _not_found(self, inv_id: str, rule_id: str, created: str, blocker: Optional[str]) -> InvestigationResult:
        ledger = EvidenceLedger()
        ref = ledger.absence("rule", rule_id, f"Exact lookup for rule {rule_id} returned no record")
        return InvestigationResult(
            investigation_id=inv_id, rule_id=rule_id, created_at=created, status=InvestigationStatus.NEEDS_INFORMATION,
            status_rationale="The rule identifier was not found by exact lookup; nothing can be investigated.",
            summary=f"No rule with the exact identifier {rule_id} exists in the ingested datasets.",
            analyst_context=blocker,
            findings=[Finding(finding_id="F1", kind=FindingKind.OBSERVED_FACT, blocker_type=BlockerType.MISSING_DEFINITION,
                              statement=f"Rule {rule_id} not found (exact identifier match; similar identifiers are not substituted).",
                              severity="BLOCKER", evidence_refs=[ref])],
            evidence=ledger.items,
            missing_information=[UnresolvedQuestion(question_id="Q1", question=f"Provide the dataset containing {rule_id}, or confirm the identifier.",
                                                    why_it_matters="The investigation needs the rule's configuration.", evidence_refs=[ref])],
            suggested_analyst_note=f"Investigation could not start: {rule_id} is not present in the ingested data.",
            steps=[StepRecord(step="1. Load rule", detail="exact lookup returned nothing")],
            model=ModelInfo(adapter="none", mode="offline", model_used=False, succeeded=True),
        )

    # ============================================================== step 1
    def _step1_load(self, ctx: _Ctx) -> None:
        r = ctx.rule
        ref = ctx.rule_ev("rule_id", f"Rule record {r.rule_id}")
        ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.CONTEXT,
                    f"{r.rule_id} ('{r.name}') loaded from {r.source.describe()}; workflow status {r.status.value}"
                    + (f" (source label '{r.original_values['status']}')" if "status" in r.original_values else "") + ".",
                    [ref])
        if len(ctx.occurrences) > 1:
            self._check_rule_authority(ctx)
        ctx.step("1. Load rule", f"exact lookup found {len(ctx.occurrences)} occurrence(s); "
                 f"{len(ctx.notes)} note(s) and {len(ctx.all_tests)} test record(s) linked by rule_id"
                 + (f" ({len(ctx.excluded_tests)} not applicable)" if ctx.excluded_tests else ""))

    def _check_rule_authority(self, ctx: _Ctx) -> None:
        """Several records of one rule: if they disagree, no record is authoritative and nothing is recommended."""
        r, occ = ctx.rule, ctx.occurrences
        conflicts = rule_conflicts(occ)
        if not conflicts:
            refs = [ctx.ledger.record_field(o, "rule_id", f"Occurrence of {r.rule_id} in dataset {o.source.dataset_id}")
                    for o in occ]
            ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.DUPLICATE_RECORD,
                        f"{r.rule_id} appears {len(occ)} times ({', '.join(o.source.ref_id for o in occ)}). Every value stated "
                        "by more than one record agrees, so the records are treated as one rule.", refs, "INFO",
                        "duplicate_records")
            return
        refs, parts = [], []
        for f, versions in conflicts.items():
            for o in occ:
                if is_stated(getattr(o, f)):
                    refs.append(ctx.ledger.record_field(o, f, f"{r.rule_id}.{f} as recorded in dataset {o.source.dataset_id}"))
            shown = " vs ".join(f"{_fmt(v['value']) if isinstance(v['value'], (int, float)) else repr(v['value'])} "
                                f"({v['source_ref']})" for v in versions)
            parts.append(f"{f}: {shown}")
        ctx.authority_conflict = sorted(conflicts)
        ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.DUPLICATE_RECORD,
                    f"{r.rule_id} has {len(occ)} records that disagree, so which record governs is unresolved. "
                    + "; ".join(parts) + f". The checks below describe the first record ({r.source.ref_id}) only; no change "
                    "is recommended until the governing record is confirmed.", refs, "BLOCKER", "rule_authority")
        ctx.question(f"Which record of {r.rule_id} governs: "
                     + " or ".join(f"{o.source.ref_id} (dataset {o.source.dataset_id})" for o in occ) + "?",
                     f"The records disagree on {', '.join(ctx.authority_conflict)}. A correction derived from one record may "
                     "be wrong, or already applied, in the other.", refs, "data owner")

    # ============================================================== step 2
    def _step2_requirement(self, ctx: _Ctx) -> None:
        for s in ctx.desc.signals:
            ctx.signal_ev("DESCRIPTION", s.attribute, s.value, s.passage)
        for note, sig in ctx.note_signals:
            for s in sig.signals:
                if s.attribute in ("basis", "measure", "threshold", "grouping", "denominator"):
                    ctx.signal_ev("NOTE", s.attribute, s.value, s.passage, note)
            if looks_like_instruction(note.text):
                ref = ctx.ledger.record_field(note, "text", f"Note {note.note_id} (untrusted imported text)", etype=EvidenceType.NOTE)
                ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.UNTRUSTED_CONTENT,
                            f"Note {note.note_id} contains instruction-like text. It was treated as data and ignored; "
                            "it has no effect on findings or status.", [ref], "INFO", "untrusted_content")
        if ctx.blocker:
            ctx.ledger.analyst_context(ctx.blocker)
        explicit = ", ".join(f"{s.attribute}={_fmt(s.value) if not isinstance(s.value, dict) else s.value}" for s in ctx.desc.signals) or "none"
        ctx.step("2. Understand requirement", f"explicit signals from description: {explicit}; "
                 f"claims extracted from {sum(1 for _, s in ctx.note_signals if s.signals)} note(s)")

    # ============================================================== step 3
    def _step3_configuration(self, ctx: _Ctx) -> None:
        r = ctx.rule
        if r.expression and not ctx.shape.supported:
            ref = ctx.rule_ev("expression", "Rule expression")
            ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.UNSUPPORTED_SYNTAX,
                        f"Rule expression is not in the supported form: {ctx.shape.issue}. It was not interpreted.",
                        [ref], "BLOCKER", "expression_shape")
        if ctx.shape.supported:
            if r.calculation_field and ctx.shape.calculation != r.calculation_field:
                refs = [ctx.rule_ev("expression", "Rule expression"), ctx.rule_ev("calculation_field", "Configured calculation field")]
                ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.CONFIGURATION_INCONSISTENCY,
                            f"Expression uses {ctx.shape.calculation} but the calculation field is {r.calculation_field}.",
                            refs, "BLOCKER", "expression_consistency")
            if r.threshold is not None and ctx.shape.threshold is not None and abs(ctx.shape.threshold - r.threshold) > 1e-12:
                refs = [ctx.rule_ev("expression", "Rule expression"), ctx.rule_ev("threshold", "Configured threshold")]
                ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.CONFIGURATION_INCONSISTENCY,
                            f"Expression threshold {_fmt(ctx.shape.threshold)} differs from configured threshold {_fmt(r.threshold)}.",
                            refs, "BLOCKER", "expression_consistency")
        ctx.step("3. Inspect configuration", "; ".join(f"{k}={_fmt(v) if not isinstance(v, list) else v}" for k, v in rule_config(r).items()))

    # ============================================================== step 4
    def _step4_dependencies(self, ctx: _Ctx) -> None:
        deps = ctx.deps
        for e in deps.missing:
            fld = e.field if e.from_id == ctx.rule.rule_id else "expression"
            if e.to_kind == "calculation":
                self._missing_calc(ctx, e.to_id, e.from_id, fld)
            elif e.to_kind == "filter":
                self._missing_filter(ctx, e.to_id, e.from_id, fld)
            elif e.to_kind == "reference_list":
                self._missing_reflist(ctx, e.to_id, e.from_id)
        for cycle in deps.cycles:
            refs = []
            for ident in cycle[:-1]:
                rec = ctx.index.calc(ident) or ctx.index.filt(ident)
                if rec is not None:
                    refs.append(ctx.ledger.record_field(rec, "expression", f"Definition {ident}", etype=EvidenceType.DEFINITION))
            refs.append(ctx.ledger.check("cycle_detection", "Dependency resolution found a cycle", " -> ".join(cycle)))
            ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.CIRCULAR_DEPENDENCY,
                        f"Circular definition dependency: {' -> '.join(cycle)}. The calculation cannot be evaluated.",
                        refs, "BLOCKER", "cycle_detection")
            ctx.question(f"Which definition in the cycle {' -> '.join(cycle)} is authoritative, and what should it reference instead?",
                         "No correction can be inferred without knowing the intended definition.", refs, "calculation owner")
        for u in deps.unsupported:
            rec = ctx.index.calc(u["id"]) or ctx.index.filt(u["id"])
            refs = [ctx.ledger.record_field(rec, "expression", f"Definition {u['id']}", etype=EvidenceType.DEFINITION)] if rec else \
                [ctx.rule_ev(u["field"], "Rule field with unsupported syntax")]
            ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.UNSUPPORTED_SYNTAX,
                        f"{u['id']} uses syntax the parser does not support ({u['message']}); it was reported, not interpreted.",
                        refs, "BLOCKER", "parser")
            ctx.question(f"Confirm the meaning of {u['id']} or provide a dialect adapter for its syntax.",
                         "Unsupported syntax is never guessed.", refs, "calculation owner")
        # declared dependencies that disagree with the parsed expression (documentation drift)
        for ident in deps.ids("calculation"):
            calc = ctx.index.calc(ident)
            pr = ctx.index.parsed("calculation", ident)
            if calc is None or pr is None or not pr.supported or not calc.declared_dependencies:
                continue
            declared, parsed_ids = set(calc.declared_dependencies), set(pr.ids())
            if declared != parsed_ids:
                ref = ctx.ledger.record_field(calc, "declared_dependencies", f"Declared dependencies of {ident}",
                                              etype=EvidenceType.DEFINITION, excerpt="; ".join(calc.declared_dependencies))
                ref2 = ctx.ledger.record_field(calc, "expression", f"Expression of {ident}", etype=EvidenceType.DEFINITION)
                ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.CONFIGURATION_INCONSISTENCY,
                            f"{ident} declares dependencies {sorted(declared)} but its expression references {sorted(parsed_ids)}.",
                            [ref, ref2], "WARNING", "declared_dependencies")
        if ctx.calc is not None:
            unit = _unit(ctx.calc, "unit")
            ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.CONTEXT,
                        f"Calculation {ctx.calc.definition_id} is defined as '{ctx.calc.expression}' with unit {unit or 'UNKNOWN'}.",
                        [ctx.ledger.record_field(ctx.calc, "expression", f"Definition of {ctx.calc.definition_id}", etype=EvidenceType.DEFINITION),
                         ctx.ledger.record_field(ctx.calc, "unit", f"Unit of {ctx.calc.definition_id}", etype=EvidenceType.DEFINITION)])
        ctx.step("4. Investigate dependencies",
                 f"direct {[e.to_id for e in deps.direct]}, indirect {sorted(set(e.to_id for e in deps.indirect))}, "
                 f"missing {[e.to_id for e in deps.missing]}, cycles {deps.cycles}, unsupported {[u['id'] for u in deps.unsupported]}")

    def _mentions(self, ctx: _Ctx, ident: str) -> list[str]:
        refs = []
        for rel in ctx.store.relationships_to(ident, ["MENTIONS"])[:5]:
            rtype = rel["from_type"]
            if rtype == "note":
                rec = ctx.store.get_records("note", rel["from_id"])
                if rec:
                    refs.append(ctx.ledger.record_field(rec[0], "text", f"Note mentioning {ident} (mention, not a definition)", etype=EvidenceType.NOTE))
            elif rtype == "document_chunk":
                for rec in ctx.store.iter_records("document_chunk"):
                    if rec.record_id == rel["from_id"]:
                        refs.append(ctx.ledger.record_field(rec, "text", f"Document passage mentioning {ident} (mention, not a definition)",
                                                            etype=EvidenceType.DOCUMENT))
                        break
        return refs

    def _missing_calc(self, ctx: _Ctx, ident: str, parent: str, fld: str) -> None:
        refs = [ctx.ledger.absence("calculation", ident, f"Exact lookup for calculation {ident} returned no definition")]
        if parent == ctx.rule.rule_id:
            refs.insert(0, ctx.rule_ev(fld, f"Rule {fld} referencing {ident}"))
        mentions = self._mentions(ctx, ident)
        ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.MISSING_DEFINITION,
                    f"Calculation {ident} (referenced by {parent}) is not defined in any ingested dataset.", refs + mentions,
                    "BLOCKER", "missing_definitions")
        related = []
        want = _unit(ctx.rule, "threshold_unit")
        for cid, recs in ctx.index.calcs.items():
            if want and _unit(recs[0], "unit") == want:
                related.append(cid)
        if related:
            ref = ctx.ledger.check("related_definitions", f"Existing calculations with unit {want}", ", ".join(sorted(related)))
            ctx.finding(FindingKind.INFERENCE, BlockerType.CONTEXT,
                        f"Existing calculations with the threshold's unit ({want}): {', '.join(sorted(related))}. "
                        "They are listed for context only; none is proposed as a substitute because a missing definition "
                        "may describe different logic.", [ref])
        ctx.question(f"Provide the definition of {ident} (expression, unit and scale), or confirm which existing calculation the rule should use.",
                     "Unable to recommend a specific change until the calculation definition is confirmed.", refs + mentions, "calculation owner")

    def _missing_filter(self, ctx: _Ctx, ident: str, parent: str, fld: str) -> None:
        refs = [ctx.rule_ev(fld, f"Rule {fld} referencing {ident}") if parent == ctx.rule.rule_id else None,
                ctx.ledger.absence("filter", ident, f"Exact lookup for filter {ident} returned no definition")]
        refs = [r for r in refs if r]
        ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.MISSING_FILTER,
                    f"Reusable filter {ident} is not defined in any ingested dataset.", refs + self._mentions(ctx, ident),
                    "BLOCKER", "missing_definitions")
        close = difflib.get_close_matches(ident, list(ctx.index.filters), n=3, cutoff=0.85)
        for other in close:
            frec = ctx.index.filt(other)
            assert frec is not None
            name_ref = ctx.ledger.check("name_similarity", f"{other} is a similarly named filter",
                                        f"{ident} vs {other}: name similarity {difflib.SequenceMatcher(None, ident, other).ratio():.2f} "
                                        "(similarity is not evidence of intent)")
            h = ctx.hyp(f"missing_filter:{ident}", f"{ident} may be a mistyped reference to {other}.",
                        BlockerType.MISSING_FILTER, False, [name_ref])
            scope = self._scope_match(ctx, other)
            supporting = [name_ref]
            if scope is not None:
                if scope["matches"]:
                    supporting.append(scope["ref"])
                else:
                    h.contradicting.append(scope["ref"])
            h.supporting.extend(r for r in supporting if r not in h.supporting)
            ctx.cand(_Cand(
                key=f"filter_swap:{other}", hyp=h.key, target_type="rule", target_id=ctx.rule.rule_id,
                changes=[("security_filter", ident, other)], support=Support.PLAUSIBLE,
                reason=f"{ident} does not exist; {other} exists with a similar name"
                       + (" and its constraints match the scope terms in the description." if scope and scope["matches"] else "."),
                supporting=supporting, contradicting=list(h.contradicting),
                impact=f"The rule would select positions matching {other}: {frec.expression}",
                validation="Confirm with the requirement owner that the missing filter was meant to be identical to "
                           f"{other}, then run a scenario with in-scope and out-of-scope positions.",
                uncertainty=f"{ident} may have been intended as a new filter with different logic; name similarity alone proves nothing.",
                config=ctx.config_with(security_filter=other), unit=_unit(ctx.rule, "threshold_unit"),
            ))
        ctx.question(f"Provide the definition of {ident}, or confirm which existing filter the rule should reference.",
                     "The rule cannot select securities without its filter; an exact identifier match is required.",
                     refs, "rule configuration owner")

    def _missing_reflist(self, ctx: _Ctx, ident: str, parent: str) -> None:
        refs = [ctx.ledger.absence("reference_list", ident, f"No reference data rows exist for list {ident}")]
        frec = ctx.index.filt(parent)
        if frec is not None:
            refs.insert(0, ctx.ledger.record_field(frec, "expression", f"Filter {parent} referencing {ident}", etype=EvidenceType.DEFINITION))
        refs += self._mentions(ctx, ident)
        ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.MISSING_REFERENCE_DATA,
                    f"Reference list {ident} (used by {parent}) has no entries in the ingested reference data.", refs,
                    "BLOCKER", "missing_definitions")
        ctx.question(f"Supply the reference data for {ident} (or confirm its source).",
                     "Membership tests against an absent list cannot be evaluated; no configuration change would fix missing data.",
                     refs, "reference data owner")

    # ============================================================== step 5
    def _step5_comparables(self, ctx: _Ctx) -> None:
        sim = ctx.retrieval.find_similar_rules(ctx.rule.rule_id, limit=self.max_similar)
        for s in sim.get("similar", []):
            other = ctx.retrieval.rule_records(s["rule_id"])[0]
            cmp = ctx.retrieval.compare_rules(ctx.rule.rule_id, other.rule_id)
            pref = ctx.ledger.precedent(other, f"Comparable rule {other.rule_id} ({'; '.join(s['why'])})",
                                       f"{other.rule_id}: {other.description}")
            explaining = []
            differing = {d["field"] for d in cmp["differences"]}
            for note in ctx.store.records_where_json("note", "rule_id", other.rule_id, 50):
                sig = extract(note.text, ctx.dictionary)
                attrs = {x.attribute for x in sig.signals}
                if ("threshold" in attrs and "threshold" in differing) or (attrs & {"basis", "grouping"} and differing):
                    explaining.append(ctx.ledger.record_field(note, "text", f"Note on {other.rule_id} that may explain a difference",
                                                              etype=EvidenceType.NOTE))
            ctx.diffs.append(ConfigurationDifference(
                compared_rule_id=other.rule_id, similarity_reasons=s["why"], differences=cmp["differences"],
                compared_workflow_status=s["workflow_status"], compared_testing_status=s["testing_status"],
                explaining_evidence=explaining, evidence_refs=[pref]))
        ctx.step("5. Search comparable rules", f"{len(ctx.diffs)} comparable rule(s): "
                 + ", ".join(f"{d.compared_rule_id} ({len(d.differences)} difference(s))" for d in ctx.diffs))

    def _precedent_for(self, ctx: _Ctx, field_name: str, value: Any, extra: Optional[Callable[[ComplianceRule], bool]] = None) -> list[str]:
        """Precedent evidence: other rules using ``value`` for ``field_name`` (bounded). Never proof."""
        refs = []
        for other in ctx.store.records_where_json("rule", field_name, value, 20):
            if other.rule_id == ctx.rule.rule_id or (extra and not extra(other)):
                continue
            tests = ctx.store.records_where_json("test_result", "rule_id", other.rule_id, 50)
            ts = testing_status(tests).value
            refs.append(ctx.ledger.precedent(
                other, f"Precedent: {other.rule_id} uses {field_name}={value} (workflow {other.status.value}, testing {ts}); "
                       "precedent is not proof",
                f"{other.rule_id}: {other.description} [{field_name}={value}, threshold {_fmt(other.threshold)} {other.threshold_unit.value}]"))
            if len(refs) >= 3:
                break
        return refs

    # ============================================================== step 6
    def _step6_checks(self, ctx: _Ctx) -> None:
        names = []
        for check in (self._check_unit, self._check_threshold_value, self._check_operator, self._check_filter_logic,
                      self._check_scope, self._check_grouping, self._check_aggregation, self._check_basis,
                      self._check_note_conflicts, self._check_test_applicability, self._check_testing_evidence,
                      self._check_threshold_review):
            check(ctx)
            names.append(check.__name__.replace("_check_", ""))
        tr = ctx.threshold_review
        ctx.step("6. Identify possible blockers", f"ran deterministic checks: {', '.join(names)}; "
                 f"{sum(1 for f in ctx.findings if f.severity == 'BLOCKER')} blocker-level finding(s)"
                 + ("" if tr is None else f"; threshold review as of {tr.review_date or 'no review date'}: {tr.decision}"
                    + (f" ({tr.gap})" if tr.gap else "") + f", {len(tr.sources)} source(s) assessed"))

    # --- units ------------------------------------------------------------
    def _check_unit(self, ctx: _Ctx) -> None:
        r, calc = ctx.rule, ctx.calc
        if calc is None:
            return
        cu, tu = _unit(calc, "unit"), _unit(r, "threshold_unit")
        if not cu or not tu or cu == tu:
            return
        refs = [ctx.rule_ev("threshold_unit", "Configured threshold unit"), ctx.rule_ev("threshold", "Configured threshold"),
                ctx.ledger.record_field(calc, "unit", f"Unit of {calc.definition_id}", etype=EvidenceType.DEFINITION)]
        both_relative = cu in RELATIVE_UNITS and tu in RELATIVE_UNITS
        blocker = BlockerType.THRESHOLD_SCALE if both_relative else BlockerType.UNIT_MISMATCH
        chk = ctx.ledger.check("unit_consistency", f"Calculation unit {cu} differs from threshold unit {tu}",
                               f"{calc.definition_id}.unit={cu}; {r.rule_id}.threshold_unit={tu}")
        ctx.finding(FindingKind.DETERMINISTIC_FINDING, blocker,
                    f"Unit mismatch: {calc.definition_id} produces {cu} values but the threshold {_fmt(r.threshold)} is in {tu}. "
                    "The comparison mixes incompatible measures.", refs + [chk], "BLOCKER", "unit_consistency")

        thr = ctx.desc_signal("threshold")
        req_unit = thr.value["unit"] if thr else None
        measure = ctx.desc_signal("measure")
        req_ref = ctx.rule_ev("description", "Rule description (explicit requirement wording)") if (thr or measure) else None
        req_class = None
        if req_unit:
            req_class = "RELATIVE" if req_unit in RELATIVE_UNITS else req_unit
        elif measure:
            req_class = "CURRENCY" if measure.value == "ABSOLUTE" else "RELATIVE"
        t_class = "RELATIVE" if tu in RELATIVE_UNITS else tu
        c_class = "RELATIVE" if cu in RELATIVE_UNITS else cu
        note_support = self._note_claims(ctx, "measure", "ABSOLUTE" if t_class == "CURRENCY" else "RELATIVE")

        if req_class == t_class and req_class != c_class:
            h = ctx.hyp("calc_unit", f"The calculation field measures {cu} but the requirement and threshold are {tu}; "
                        f"the calculation field (not the threshold) is wrong.", BlockerType.CALCULATION_MISMATCH, True,
                        [chk] + ([req_ref] if req_ref else []) + note_support)
            self._calc_candidates(ctx, h, target_unit=tu, req_ref=req_ref)
        elif req_class == c_class and req_class != t_class:
            h = ctx.hyp("threshold_unit", f"The threshold unit {tu} is wrong; the requirement is expressed in {cu}.",
                        BlockerType.UNIT_MISMATCH, True, [chk] + ([req_ref] if req_ref else []))
            if thr and thr.value["unit"] == cu:
                ctx.cand(_Cand(
                    key="threshold_unit", hyp=h.key, target_type="rule", target_id=r.rule_id,
                    changes=[("threshold_unit", tu, cu), ("threshold", r.threshold, thr.value["value"])],
                    support=Support.SUPPORTED if req_ref else Support.PLAUSIBLE,
                    reason=f"The description states the limit as {thr.passage!r}, matching the calculation's unit {cu}.",
                    supporting=[chk] + ([req_ref] if req_ref else []),
                    impact="Changes the threshold so it is compared on the calculation's scale.",
                    validation="Run a scenario near the limit and confirm breach/pass flips at the described value.",
                    uncertainty="Assumes the calculation definition itself is correct.",
                    config=ctx.config_with(threshold=thr.value["value"]), unit=cu))
        elif both_relative:
            self._scale_candidate(ctx, calc, cu, tu, chk)
        else:
            h = ctx.hyp("unit_unknown_side", "Either the calculation field or the threshold unit is wrong; the requirement "
                        "does not say which.", BlockerType.UNIT_MISMATCH, True, [chk])
            self._calc_candidates(ctx, h, target_unit=tu, req_ref=None)
            ctx.question(f"Is the limit meant to be expressed in {tu} or in {cu}?",
                         "The unit mismatch is certain, but which side to change depends on the requirement.", refs, "requirement owner")

    def _note_claims(self, ctx: _Ctx, attribute: str, value: Any) -> list[str]:
        refs = []
        for note, sig in ctx.note_signals:
            for s in sig.get(attribute):
                if s.value == value:
                    refs.append(ctx.ledger.record_field(note, "text", f"Historical note {note.note_id} ({note.author}, {note.timestamp})",
                                                        etype=EvidenceType.NOTE))
        return refs

    def _decompose(self, calc: CalculationDefinition) -> Optional[tuple[str, str]]:
        """Return (numerator_id, denominator_id) for calculations of the form X / D [* k]."""
        pr = parse(calc.expression)
        node = pr.ast if pr.supported else None
        if isinstance(node, BinOp) and node.op == "*" and isinstance(node.right, Num):
            node = node.left
        if isinstance(node, BinOp) and node.op == "/" and isinstance(node.left, Ref) and isinstance(node.right, Ref):
            return node.left.name, node.right.name
        return None

    def _basis(self, ctx: _Ctx, calc: CalculationDefinition) -> Optional[str]:
        sig = extract(f"{calc.name or ''}. {calc.description or ''}")
        b = sig.get("basis")
        return b[0].value if b and b[0].value in ("GROSS", "NET") else None

    def _leaf_fields(self, ctx: _Ctx, ident: str) -> set[str]:
        return set(resolve_definition_dependencies(ident, ctx.index).ids("field"))

    def _calc_candidates(self, ctx: _Ctx, h: _Hyp, target_unit: str, req_ref: Optional[str]) -> None:
        r, calc = ctx.rule, ctx.calc
        assert calc is not None
        cur_id = calc.definition_id
        cur_leaves = self._leaf_fields(ctx, cur_id) - {"FIELD_PORTFOLIO_NAV", "FIELD_PORTFOLIO_TOTAL_MV"}
        req_basis = ctx.desc_signal("basis")
        req_denom = ctx.desc_signal("denominator")
        structural: dict[str, str] = {}
        dec = self._decompose(calc)
        if dec and target_unit not in RELATIVE_UNITS:
            num = ctx.index.calc(dec[0])
            if num is not None and _unit(num, "unit") == target_unit:
                structural[num.definition_id] = f"{num.definition_id} is the numerator of {cur_id} ({calc.expression})"
        if target_unit in RELATIVE_UNITS:
            for cid, recs in ctx.index.calcs.items():
                d = self._decompose(recs[0])
                if d and d[0] == cur_id and _unit(recs[0], "unit") == target_unit:
                    structural[cid] = f"{cid} is {cur_id} divided by {d[1]} ({recs[0].expression})"
        related = {}
        if structural:
            # only the gross/net counterparts of structural candidates are compared as alternatives
            for sid in list(structural):
                scalc = ctx.index.calc(sid)
                b = self._basis(ctx, scalc) if scalc else None
                if scalc is None or b is None:
                    continue
                for twin, why in self._basis_twins(ctx, scalc, "NET" if b == "GROSS" else "GROSS"):
                    if twin.definition_id not in structural:
                        related[twin.definition_id] = f"{twin.definition_id} is the {why.split('measures ')[-1]} counterpart of {sid}"
        else:
            for cid, recs in ctx.index.calcs.items():
                if cid == cur_id or _unit(recs[0], "unit") != target_unit:
                    continue
                pr = ctx.index.parsed("calculation", cid)
                if pr is None or not pr.supported:
                    continue
                shared = cur_leaves & self._leaf_fields(ctx, cid)
                if shared:
                    related[cid] = f"{cid} has unit {target_unit} and shares inputs {sorted(shared)} with {cur_id}"
        structural_ids = list(structural)
        for cid, why in list(structural.items()) + list(related.items()):
            cand_calc = ctx.index.calc(cid)
            assert cand_calc is not None
            def_ref = ctx.ledger.record_field(cand_calc, "expression", f"Definition of candidate {cid}", etype=EvidenceType.DEFINITION)
            unit_ref = ctx.ledger.record_field(cand_calc, "unit", f"Unit of candidate {cid}", etype=EvidenceType.DEFINITION)
            supporting = [def_ref, unit_ref] + ([req_ref] if req_ref else [])
            contradicting: list[str] = []
            notes: list[str] = [why]
            basis = self._basis(ctx, cand_calc)
            if req_basis and req_basis.value in ("GROSS", "NET") and basis:
                bref = ctx.ledger.check("basis_match", f"{cid} basis {basis} vs required {req_basis.value}",
                                        f"description: {req_basis.passage!r}; {cid} description: {cand_calc.description!r}")
                (supporting if basis == req_basis.value else contradicting).append(bref)
                notes.append(f"basis {basis} {'matches' if basis == req_basis.value else 'contradicts'} the description")
            d = self._decompose(cand_calc)
            denom = DENOMINATOR_OF.get(d[1], "OTHER") if d else None
            if req_denom and denom:
                dref = ctx.ledger.check("denominator_match", f"{cid} denominator {denom} vs requirement '{req_denom.passage}'",
                                        f"requirement denominator {req_denom.value}; candidate denominator {denom}")
                if req_denom.value == "AMBIGUOUS":
                    notes.append(f"denominator {denom}; the description ('{req_denom.passage}') does not say which denominator")
                elif req_denom.value == denom:
                    supporting.append(dref)
                else:
                    contradicting.append(dref)
            prec = self._precedent_for(ctx, "calculation_field", cid,
                                       lambda o: _unit(o, "threshold_unit") == target_unit)
            if contradicting:
                support = Support.CONTRADICTED
            elif cid in structural and req_ref and not (req_denom and req_denom.value == "AMBIGUOUS" and denom):
                support = Support.SUPPORTED
            else:
                support = Support.PLAUSIBLE
            others = rules_using_definition(ctx.store, ctx.index, cur_id, include_indirect=False)
            ctx.cand(_Cand(
                key=f"calc:{cid}", hyp=h.key, target_type="rule", target_id=r.rule_id,
                changes=[("calculation_field", cur_id, cid), ("expression", r.expression,
                                                              (r.expression or "").replace(cur_id, cid, 1))],
                support=support, reason="; ".join(notes) + ".", supporting=supporting + prec, contradicting=contradicting,
                impact=f"Only {r.rule_id} changes: it would compare {cid} ({target_unit}) with the existing threshold "
                       f"{_fmt(r.threshold)} {target_unit}. Security filter, aggregation, grouping and threshold are unchanged. "
                       f"{cur_id} itself is not modified (also used by {len(others) - 1} other rule(s)).",
                validation="Run the discriminating scenario below in the target engine; the corrected rule should breach exactly "
                           "where the requirement says it should.",
                uncertainty=("Precedent rules are not proof of correctness. " if prec else "")
                            + ("Other candidates remain plausible." if len(structural) + len(related) > 1 else
                               "No alternative candidate with the required unit was found."),
                config=ctx.config_with(calculation_field=cid), unit=target_unit))
        if not structural and not related:
            ctx.question(f"Which calculation measures this rule's requirement in {target_unit}?",
                         "No existing calculation with the required unit relates to the current one; a definition may be missing.",
                         [], "calculation owner")
        if len(structural_ids) > 1 and req_denom and req_denom.value == "AMBIGUOUS":
            ctx.question(f"The description says '{req_denom.passage}'. Should the limit be measured against NAV or total market value?",
                         "Both candidate calculations fix the unit mismatch; they differ only in the denominator and give "
                         "different results for leveraged portfolios.", [req_ref] if req_ref else [], "requirement owner")

    def _scale_candidate(self, ctx: _Ctx, calc: CalculationDefinition, cu: str, tu: str, chk: str) -> None:
        r = ctx.rule
        canon_t = canonical_threshold(r.threshold, tu)
        if canon_t is None:
            return
        # value the calculation's unit would need for the same canonical threshold
        factor = {"PERCENT": 100.0, "RATIO": 1.0, "BPS": 10000.0}[cu]
        new_value = round(canon_t[1] * factor, 10)
        h = ctx.hyp("scale_unit", f"Threshold is expressed in {tu} but the calculation returns {cu}.", BlockerType.THRESHOLD_SCALE,
                    True, [chk])
        ctx.cand(_Cand(
            key="scale_unit", hyp=h.key, target_type="rule", target_id=r.rule_id,
            changes=[("threshold", r.threshold, new_value), ("threshold_unit", tu, cu)], support=Support.PLAUSIBLE,
            reason=f"Expressing the same limit on the calculation's {cu} scale gives {_fmt(new_value)}.", supporting=[chk],
            impact="Threshold becomes comparable with the calculation's output.",
            validation="Confirm the intended limit with the requirement owner and test values just above and below it.",
            uncertainty="Assumes the configured threshold value is the intended limit.",
            config=ctx.config_with(threshold=new_value), unit=cu))

    # --- threshold value / scaling --------------------------------------
    def _check_threshold_value(self, ctx: _Ctx) -> None:
        r = ctx.rule
        thr = ctx.desc_signal("threshold")
        tu = _unit(r, "threshold_unit")
        if thr is None or r.threshold is None:
            return
        req_unit = thr.value["unit"] or tu
        req_c = canonical_threshold(thr.value["value"], req_unit)
        cfg_c = canonical_threshold(r.threshold, tu)
        if req_c is None or cfg_c is None or req_c[0] != cfg_c[0]:
            return
        if abs(req_c[1] - cfg_c[1]) <= 1e-12 * max(1.0, abs(req_c[1])):
            return
        req_ref = ctx.rule_ev("description", "Rule description (explicit requirement wording)")
        t_ref = ctx.rule_ev("threshold", "Configured threshold")
        u_ref = ctx.rule_ev("threshold_unit", "Configured threshold unit")
        ratio = req_c[1] / cfg_c[1] if cfg_c[1] else None
        scale_factors = (100, 0.01, 10000, 0.0001, 1000, 0.001, 1e6, 1e-6)
        in_unit = req_c[1] * {"PERCENT": 100.0, "RATIO": 1.0, "BPS": 10000.0}.get(tu or "", 1.0) if req_c[0] == "RELATIVE" else req_c[1]
        in_unit = round(in_unit, 10)
        if ratio and any(abs(ratio - f) / f < 1e-9 for f in scale_factors):
            chk = ctx.ledger.check("threshold_scale", f"Configured threshold differs from the described limit by a factor of {ratio:g}",
                                   f"description {thr.passage!r} -> {_fmt(in_unit)} {tu}; configured {_fmt(r.threshold)} {tu}")
            ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.THRESHOLD_SCALE,
                        f"Threshold scaling error: the description states {thr.passage!r} ({_fmt(in_unit)} {tu}) but the configured "
                        f"threshold is {_fmt(r.threshold)} {tu}, a factor of {ratio:g}.", [req_ref, t_ref, u_ref, chk],
                        "BLOCKER", "threshold_scale")
            h = ctx.hyp("threshold_scale", f"The threshold was entered on the wrong scale ({_fmt(r.threshold)} instead of {_fmt(in_unit)}).",
                        BlockerType.THRESHOLD_SCALE, True, [req_ref, chk])
            support = Support.SUPPORTED
        else:
            chk = ctx.ledger.check("threshold_value", "Configured threshold differs from the described limit",
                                   f"description {thr.passage!r}; configured {_fmt(r.threshold)} {tu}")
            ctx.finding(FindingKind.INFERENCE, BlockerType.INCORRECT_THRESHOLD,
                        f"The description states {thr.passage!r} but the configured threshold is {_fmt(r.threshold)} {tu}. "
                        "Either the description or the configuration may be outdated.", [req_ref, t_ref, chk], "WARNING", "threshold_value")
            h = ctx.hyp("threshold_value", "The configured threshold value does not match the requirement.",
                        BlockerType.INCORRECT_THRESHOLD, False, [req_ref, chk])
            support = Support.PLAUSIBLE
            ctx.question("Is the configured threshold or the description's limit current?",
                         "They disagree by a non-scaling factor; either could be outdated.", [req_ref, t_ref])
        ctx.cand(_Cand(
            key="threshold_value", hyp=h.key, target_type="rule", target_id=r.rule_id,
            changes=[("threshold", r.threshold, in_unit), ("expression", r.expression,
                                                           (r.expression or "").replace(_fmt_expr(r.threshold), _fmt_expr(in_unit)))],
            support=support, reason=f"The description explicitly states {thr.passage!r}.", supporting=[req_ref, chk],
            impact=f"Only the threshold of {r.rule_id} changes; calculation, filter, aggregation and grouping are unchanged.",
            validation="Run positions just below and just above the described limit; only the latter should breach.",
            uncertainty="Assumes the description reflects the current requirement.",
            config=ctx.config_with(threshold=in_unit), unit=tu))

    # --- operator direction --------------------------------------------
    def _check_operator(self, ctx: _Ctx) -> None:
        d = ctx.desc_signal("bound_direction")
        op = ctx.shape.operator
        if d is None or op is None:
            return
        ok = (d.value == "UPPER" and op in ("<", "<=")) or (d.value == "LOWER" and op in (">", ">="))
        if ok:
            return
        r = ctx.rule
        req_ref = ctx.rule_ev("description", "Rule description (explicit requirement wording)")
        e_ref = ctx.rule_ev("expression", "Rule expression")
        chk = ctx.ledger.check("operator_direction", f"Description implies a {'maximum' if d.value == 'UPPER' else 'minimum'}; "
                               f"expression uses '{op}'", f"phrase {d.passage!r} vs operator {op}")
        ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.OPERATOR_DIRECTION,
                    f"Operator direction mismatch: the description says {d.passage!r} "
                    f"({'an upper' if d.value == 'UPPER' else 'a lower'} bound) but the expression uses '{op}'.",
                    [req_ref, e_ref, chk], "BLOCKER", "operator_direction")
        h = ctx.hyp("operator", f"The comparison operator is inverted ('{op}' should be '{FLIP[op]}').",
                    BlockerType.OPERATOR_DIRECTION, True, [req_ref, chk])
        new_expr = (r.expression or "").replace(f" {op} ", f" {FLIP[op]} ", 1)
        ctx.cand(_Cand(
            key="operator", hyp=h.key, target_type="rule", target_id=r.rule_id,
            changes=[("expression", r.expression, new_expr)], support=Support.SUPPORTED,
            reason=f"The description states {d.passage!r}.", supporting=[req_ref, chk],
            impact="Breaches flip: the rule would breach when the measure is below the threshold instead of above it.",
            validation="Test one portfolio above and one below the threshold.",
            uncertainty="None identified beyond confirming the description is current.",
            config=ctx.config_with(operator=FLIP[op]), unit=_unit(r, "threshold_unit")))

    # --- filter logic ----------------------------------------------------
    def _filter_constraints(self, ast: Node) -> tuple[dict[str, set], dict[str, set], list[str], bool]:
        """Top-level AND analysis: allowed values, excluded values, contradicted fields, opaque parts present."""
        conj = list(ast.operands) if isinstance(ast, BoolOp) and ast.op == "AND" else [ast]
        allowed: dict[str, set] = {}
        excluded: dict[str, set] = {}
        opaque = False
        for c in conj:
            fld, vals, neg = None, None, False
            if isinstance(c, Compare) and isinstance(c.left, Ref) and c.left.kind == "field" and isinstance(c.right, (Str, Num)) and c.op in ("==", "!="):
                fld, vals, neg = c.left.name, {c.right.value}, c.op == "!="
            elif isinstance(c, InList) and isinstance(c.operand, Ref) and isinstance(c.values, tuple):
                fld, vals, neg = c.operand.name, {v.value for v in c.values if isinstance(v, (Str, Num))}, c.negated
            elif isinstance(c, BoolOp) and c.op == "OR" and all(
                    isinstance(o, Compare) and o.op == "==" and isinstance(o.left, Ref) and isinstance(o.right, (Str, Num)) for o in c.operands):
                names = {o.left.name for o in c.operands}  # type: ignore[union-attr]
                if len(names) == 1:
                    fld, vals = names.pop(), {o.right.value for o in c.operands}  # type: ignore[union-attr]
            if fld is None:
                opaque = True
                continue
            if neg:
                excluded.setdefault(fld, set()).update(vals)
            else:
                allowed[fld] = allowed[fld] & vals if fld in allowed else set(vals)
        contradicted = [f for f, v in allowed.items() if not v]
        return allowed, excluded, contradicted, opaque

    def _check_filter_logic(self, ctx: _Ctx) -> None:
        f = ctx.filter
        if f is None:
            return
        pr = ctx.index.parsed("filter", f.filter_id)
        if pr is None or not pr.supported:
            return
        allowed, _, contradicted, _ = self._filter_constraints(pr.ast)  # type: ignore[arg-type]
        if not contradicted:
            return
        fld = contradicted[0]
        conj = list(pr.ast.operands)  # type: ignore[union-attr]
        eqs = [c for c in conj if isinstance(c, Compare) and c.op == "==" and isinstance(c.left, Ref) and c.left.name == fld]
        values = [c.right.value for c in eqs]  # type: ignore[union-attr]
        f_ref = ctx.ledger.record_field(f, "expression", f"Expression of reusable filter {f.filter_id}", etype=EvidenceType.DEFINITION)
        chk = ctx.ledger.check("filter_contradiction", f"{f.filter_id} requires {fld} to equal several different values at once",
                               f"conjunction of {', '.join(to_text(c) for c in eqs)} is always false")
        ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.EXPRESSION_LOGIC,
                    f"{f.filter_id} can never select a position: it requires {fld} to equal {values} simultaneously "
                    "(AND of mutually exclusive equalities).", [f_ref, chk], "BLOCKER", "filter_logic")
        new_conj: list[Node] = []
        placed = False
        for c in conj:
            if c in eqs:
                if not placed:
                    new_conj.append(BoolOp("OR", tuple(eqs)))
                    placed = True
                continue
            new_conj.append(c)
        new_ast = BoolOp("AND", tuple(new_conj)) if len(new_conj) > 1 else new_conj[0]
        new_text = to_text(new_ast)
        scope_vals = {s.value["value"] for s in ctx.desc.get("scope") if s.value["field"] == fld}
        supporting = [f_ref, chk]
        req_ref = None
        if scope_vals and scope_vals == set(values):
            req_ref = ctx.rule_ev("description", "Rule description (explicit requirement wording)")
            supporting.append(req_ref)
            for t in ctx.dictionary:
                if t.field == fld and t.value in scope_vals:
                    supporting.append(ctx.ledger.record_field(t, "term", f"Data dictionary: '{t.term}' -> {t.field} = {t.value}"))
        h = ctx.hyp("filter_logic", f"{f.filter_id} uses AND where the requirement needs OR across {fld} values.",
                    BlockerType.EXPRESSION_LOGIC, True, supporting)
        users = rules_using_definition(ctx.store, ctx.index, f.filter_id)
        user_ids = [u["rule_id"] for u in users]
        ctx.cand(_Cand(
            key="filter_logic", hyp=h.key, target_type="filter", target_id=f.filter_id,
            changes=[("expression", f.expression, new_text)],
            support=Support.SUPPORTED if req_ref else Support.PLAUSIBLE,
            reason=f"Only the {fld} equalities are regrouped with OR; every other condition is unchanged."
                   + (f" The description names exactly these values ({sorted(scope_vals)})." if req_ref else ""),
            supporting=supporting, impact=f"{f.filter_id} is shared: the change alters which positions are selected for "
                                          f"{len(user_ids)} rule(s): {', '.join(user_ids)}.",
            validation="Run positions from each listed country plus one outside it; confirm selection for every affected rule.",
            uncertainty="Other rules sharing the filter may have relied on its current (empty) selection; review each.",
            config=ctx.config_with(security_filter=new_text), unit=_unit(ctx.rule, "threshold_unit"), affected_rules=user_ids))

    # --- scope -----------------------------------------------------------
    def _scope_expectations(self, ctx: _Ctx) -> dict[str, set]:
        exp: dict[str, set] = {}
        for s in ctx.desc.get("scope"):
            exp.setdefault(s.value["field"], set()).add(s.value["value"])
        return exp

    def _scope_match(self, ctx: _Ctx, filter_id: str) -> Optional[dict[str, Any]]:
        exp = self._scope_expectations(ctx)
        pr = ctx.index.parsed("filter", filter_id)
        if not exp or pr is None or not pr.supported:
            return None
        allowed, excluded, _, _ = self._filter_constraints(pr.ast)  # type: ignore[arg-type]
        problems = []
        for fld, vals in exp.items():
            pos = {v for v in vals if not str(v).startswith("!")}
            neg = {str(v)[1:] for v in vals if str(v).startswith("!")}
            if pos and fld not in allowed:
                problems.append(f"{fld} unconstrained (description implies {sorted(pos)})")
            elif pos and not pos <= allowed.get(fld, set()):
                problems.append(f"{fld} allows {sorted(allowed[fld])}, description implies {sorted(pos)}")
            if neg and not neg <= excluded.get(fld, set()):
                problems.append(f"{fld} does not exclude {sorted(neg)}")
        ref = ctx.ledger.check("scope_match", f"Scope terms in the description vs constraints of {filter_id}",
                               "; ".join(problems) if problems else "all scope terms are reflected in the filter")
        return {"matches": not problems, "problems": problems, "ref": ref}

    def _check_scope(self, ctx: _Ctx) -> None:
        f = ctx.filter
        if f is None or any(fd.check == "filter_logic" for fd in ctx.findings):
            return
        m = self._scope_match(ctx, f.filter_id)
        if m is None or m["matches"]:
            return
        req_ref = ctx.rule_ev("description", "Rule description (explicit requirement wording)")
        f_ref = ctx.ledger.record_field(f, "expression", f"Expression of {f.filter_id}", etype=EvidenceType.DEFINITION)
        dict_refs = []
        exp = self._scope_expectations(ctx)
        for t in ctx.dictionary:
            if t.field in exp and t.value in exp[t.field] and any(s.value["term"] == t.term for s in ctx.desc.get("scope")):
                dict_refs.append(ctx.ledger.record_field(t, "term", f"Data dictionary: '{t.term}' -> {t.field} = {t.value}"))
        ctx.finding(FindingKind.INFERENCE, BlockerType.INCORRECT_SCOPE,
                    f"Security scope mismatch: {f.filter_id} does not reflect the scope described ({'; '.join(m['problems'])}). "
                    "Based on the data dictionary mapping of description terms.", [req_ref, f_ref, m["ref"]] + dict_refs,
                    "BLOCKER", "scope")
        h = ctx.hyp("scope", f"{f.filter_id} is broader or different than the described scope.", BlockerType.INCORRECT_SCOPE,
                    True, [req_ref, m["ref"]] + dict_refs)
        allowed_cur, _, _, _ = self._filter_constraints(ctx.index.parsed("filter", f.filter_id).ast)  # type: ignore[union-attr,arg-type]
        exact = []
        for fid in ctx.index.filters:
            if fid == f.filter_id:
                continue
            mm = self._scope_match(ctx, fid)
            pr = ctx.index.parsed("filter", fid)
            if mm is None or not mm["matches"] or pr is None:
                continue
            allowed, _, _, opaque = self._filter_constraints(pr.ast)  # type: ignore[arg-type]
            wanted = {k: {v for v in vs if not str(v).startswith("!")} for k, vs in exp.items()}
            wanted = {k: v for k, v in wanted.items() if v}
            target = dict(wanted)
            for k, v in allowed_cur.items():
                target.setdefault(k, v)
            if not opaque and allowed == target:
                exact.append((fid, mm["ref"]))
        if not exact:
            ctx.question("No existing filter matches the described scope exactly. Which filter should the rule use?",
                         "The engine does not invent filter definitions.", [req_ref, m["ref"]], "rule configuration owner")
        for fid, ref in exact:
            frec = ctx.index.filt(fid)
            assert frec is not None
            fref = ctx.ledger.record_field(frec, "expression", f"Expression of candidate filter {fid}", etype=EvidenceType.DEFINITION)
            prec = self._precedent_for(ctx, "security_filter", fid)
            ctx.cand(_Cand(
                key=f"filter_swap:{fid}", hyp=h.key, target_type="rule", target_id=ctx.rule.rule_id,
                changes=[("security_filter", f.filter_id, fid)],
                support=Support.SUPPORTED if len(exact) == 1 else Support.PLAUSIBLE,
                reason=f"{fid} keeps the current constraints and adds exactly the constraints implied by the description.",
                supporting=[req_ref, ref, fref] + dict_refs + prec,
                impact=f"Only the security filter of {ctx.rule.rule_id} changes ({f.filter_id} -> {fid}); positions outside the "
                       "described scope stop counting toward the limit. Neither filter definition is modified.",
                validation="Run in-scope positions and near-miss positions (each differing in one scope attribute).",
                uncertainty="Relies on the data dictionary mapping between description wording and field values.",
                config=ctx.config_with(security_filter=fid), unit=_unit(ctx.rule, "threshold_unit")))

    # --- grouping / aggregation -----------------------------------------
    def _check_grouping(self, ctx: _Ctx) -> None:
        g = ctx.desc_signal("grouping")
        r = ctx.rule
        if g is None or r.grouping.value in ("UNKNOWN", g.value):
            return
        req_ref = ctx.rule_ev("description", "Rule description (explicit requirement wording)")
        g_ref = ctx.rule_ev("grouping", "Configured grouping")
        chk = ctx.ledger.check("grouping", f"Description implies grouping {g.value}; configured {r.grouping.value}",
                               f"phrase {g.passage!r}")
        ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.INCORRECT_GROUPING,
                    f"Grouping mismatch: the description says {g.passage!r} but the rule groups by {r.grouping.value}.",
                    [req_ref, g_ref, chk], "BLOCKER", "grouping")
        h = ctx.hyp("grouping", f"The rule should be evaluated per {g.value.lower()}, not per {r.grouping.value.lower()}.",
                    BlockerType.INCORRECT_GROUPING, True, [req_ref, chk])
        ctx.cand(_Cand(
            key="grouping", hyp=h.key, target_type="rule", target_id=r.rule_id,
            changes=[("grouping", r.grouping.value, g.value)], support=Support.SUPPORTED,
            reason=f"The description states {g.passage!r}.", supporting=[req_ref, chk],
            impact=f"The limit is applied to each {g.value.lower()} separately.",
            validation="Use two groups, one above and one below the limit.", uncertainty="None beyond the description being current.",
            config=ctx.config_with(grouping=g.value), unit=_unit(r, "threshold_unit")))

    def _check_aggregation(self, ctx: _Ctx) -> None:
        r = ctx.rule
        agg = r.aggregation.value
        hint = ctx.desc_signal("aggregation")
        tu = _unit(r, "threshold_unit")
        if hint is not None:
            if hint.value == agg:
                return
            proposed, explicit = hint.value, True
        elif agg in ("MAX", "MIN", "AVG") and tu in ("CURRENCY", "PERCENT", "RATIO", "BPS"):
            proposed, explicit = "SUM", False
        else:
            return
        a_ref = ctx.rule_ev("aggregation", "Configured aggregation")
        req_ref = ctx.rule_ev("description", "Rule description (explicit requirement wording)")
        group = r.grouping.value.lower()
        chk = ctx.ledger.check("aggregation", f"Aggregation {agg} vs expected {proposed}",
                               f"{agg} evaluates {'the largest single position' if agg == 'MAX' else agg.lower()} in each {group} group; "
                               f"the description {'states ' + repr(hint.passage) if hint else 'describes a limit on the ' + group + ' total'}")
        ctx.finding(FindingKind.DETERMINISTIC_FINDING if explicit else FindingKind.INFERENCE, BlockerType.INCORRECT_AGGREGATION,
                    f"Aggregation {agg} measures {'the largest single position' if agg == 'MAX' else agg.lower()} within each "
                    f"{group} group, while the description describes a limit on the {group}'s total exposure ({proposed}).",
                    [a_ref, req_ref, chk], "BLOCKER" if explicit else "WARNING", "aggregation")
        prec = self._precedent_for(ctx, "aggregation", proposed,
                                   lambda o: o.calculation_field == r.calculation_field and o.security_filter == r.security_filter)
        h = ctx.hyp("aggregation", f"The aggregation should be {proposed}, not {agg}.", BlockerType.INCORRECT_AGGREGATION,
                    explicit, [chk] + prec)
        ctx.cand(_Cand(
            key="aggregation", hyp=h.key, target_type="rule", target_id=r.rule_id,
            changes=[("aggregation", agg, proposed)], support=Support.SUPPORTED if explicit else Support.PLAUSIBLE,
            reason=f"{proposed} measures the {group} total that the description limits." + (" Comparable rules use it (precedent only)." if prec else ""),
            supporting=[chk, req_ref] + prec,
            impact=f"Each {group} is measured on the sum of its positions instead of its {('largest' if agg == 'MAX' else agg.lower())} position.",
            validation=f"Use a {group} with two positions each below the limit whose sum is above it.",
            uncertainty="The description does not name the aggregation explicitly." if not explicit else "None identified.",
            config=ctx.config_with(aggregation=proposed), unit=tu,
            upgrade_on_test=ctx.desc_signal("grouping") is not None and ctx.desc_signal("grouping").value == r.grouping.value))
        if not explicit:
            ctx.question(f"Should the limit apply to the {group} total (SUM) or to the largest single position ({agg})?",
                         "The configuration differs from comparable rules and the description does not name the aggregation.",
                         [req_ref, a_ref] + prec)

    # --- gross / net basis ------------------------------------------------
    def _check_basis(self, ctx: _Ctx) -> None:
        calc = ctx.calc
        if calc is None:
            return
        cb = self._basis(ctx, calc)
        rb = ctx.desc_signal("basis")
        if cb is None:
            return
        c_ref = ctx.ledger.record_field(calc, "description", f"Description of {calc.definition_id}", etype=EvidenceType.DEFINITION)
        if rb is not None and rb.value in ("GROSS", "NET"):
            if rb.value == cb:
                return
            req_ref = ctx.rule_ev("description", "Rule description (explicit requirement wording)")
            chk = ctx.ledger.check("basis", f"Description requires {rb.value}; {calc.definition_id} is {cb}", f"{rb.passage!r}")
            ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.CALCULATION_MISMATCH,
                        f"Basis mismatch: the description says {rb.passage!r} but {calc.definition_id} measures {cb.lower()} exposure.",
                        [req_ref, c_ref, chk], "BLOCKER", "basis")
            h = ctx.hyp("basis", f"The calculation should measure {rb.value.lower()} exposure.", BlockerType.CALCULATION_MISMATCH,
                        True, [req_ref, chk])
            for twin, why in self._basis_twins(ctx, calc, rb.value):
                self._twin_candidate(ctx, h, twin, why, Support.SUPPORTED, [req_ref, chk])
            return
        # requirement silent on basis. Conflicting note claims are handled by _check_note_conflicts.
        note_claims = {s.value for _, sig in ctx.note_signals for s in sig.get("basis") if s.value in ("GROSS", "NET")}
        if len(note_claims) > 1 or note_claims == {cb}:
            return
        evidence_of_issue = [t for t in ctx.tests if t.outcome == TestOutcome.FAIL]
        if not evidence_of_issue and not ctx.blocker and not note_claims:
            return
        req_ref = ctx.rule_ev("description", "Rule description (explicit requirement wording)")
        chk = ctx.ledger.check("basis", f"Description does not state gross or net; {calc.definition_id} is {cb}",
                               f"description: {ctx.rule.description!r}")
        ctx.finding(FindingKind.INFERENCE, BlockerType.AMBIGUOUS_REQUIREMENT,
                    f"The description does not say whether exposure is gross or net; the configuration uses {cb.lower()} "
                    f"({calc.definition_id}). The choice changes results for portfolios with offsetting positions.",
                    [req_ref, c_ref, chk], "WARNING", "basis")
        other = "GROSS" if cb == "NET" else "NET"
        h = ctx.hyp("basis_ambiguous", f"The requirement intends {other.lower()} exposure, not {cb.lower()}.",
                    BlockerType.AMBIGUOUS_REQUIREMENT, False, [chk] + self._note_claims(ctx, "basis", other))
        for twin, why in self._basis_twins(ctx, calc, other):
            self._twin_candidate(ctx, h, twin, why, Support.PLAUSIBLE, [chk])
        ctx.question(f"Does the requirement mean gross or net exposure? The rule currently uses {cb.lower()}.",
                     "The two bases give different results whenever long and short positions offset.", [req_ref, c_ref], "requirement owner")

    def _basis_twins(self, ctx: _Ctx, calc: CalculationDefinition, basis: str) -> list[tuple[CalculationDefinition, str]]:
        out = []
        unit = _unit(calc, "unit")
        dec = self._decompose(calc)
        leaves = self._leaf_fields(ctx, calc.definition_id) - {"FIELD_PORTFOLIO_NAV", "FIELD_PORTFOLIO_TOTAL_MV"}
        for cid, recs in ctx.index.calcs.items():
            c = recs[0]
            if cid == calc.definition_id or _unit(c, "unit") != unit or self._basis(ctx, c) != basis:
                continue
            d = self._decompose(c)
            if (dec is None) != (d is None) or (dec and d and dec[1] != d[1]):
                continue
            if leaves & self._leaf_fields(ctx, cid):
                out.append((c, f"{cid} has the same unit ({unit}) and denominator and measures {basis.lower()} exposure"))
        return out

    def _twin_candidate(self, ctx: _Ctx, h: _Hyp, twin: CalculationDefinition, why: str, support: Support, refs: list[str]) -> None:
        r = ctx.rule
        cur = r.calculation_field or ""
        tref = ctx.ledger.record_field(twin, "description", f"Description of candidate {twin.definition_id}", etype=EvidenceType.DEFINITION)
        ctx.cand(_Cand(
            key=f"calc:{twin.definition_id}", hyp=h.key, target_type="rule", target_id=r.rule_id,
            changes=[("calculation_field", cur, twin.definition_id), ("expression", r.expression, (r.expression or "").replace(cur, twin.definition_id, 1))],
            support=support, reason=why + ".", supporting=refs + [tref],
            impact=f"Only the calculation field of {r.rule_id} changes; filter, threshold, aggregation and grouping are unchanged.",
            validation="Use a book with offsetting long and short positions; gross and net results differ.",
            uncertainty="Depends on confirming the intended basis." if support != Support.SUPPORTED else "None beyond the description being current.",
            config=ctx.config_with(calculation_field=twin.definition_id), unit=_unit(r, "threshold_unit")))

    # --- conflicting notes ------------------------------------------------
    def _check_note_conflicts(self, ctx: _Ctx) -> None:
        by_attr: dict[str, dict[Any, list[str]]] = {}
        for s in ctx.signals:
            if s.attribute not in ("basis", "measure", "grouping", "denominator") or s.value in ("MIXED", "AMBIGUOUS"):
                continue
            by_attr.setdefault(s.attribute, {}).setdefault(str(s.value), []).append(s.evidence_ref)
        thresholds: dict[str, list[str]] = {}
        for s in ctx.signals:
            if s.attribute == "threshold" and isinstance(s.value, dict):
                c = canonical_threshold(s.value["value"], s.value["unit"] or _unit(ctx.rule, "threshold_unit"))
                if c:
                    thresholds.setdefault(f"{c[0]}:{c[1]:.10g}", []).append(s.evidence_ref)
        if len(thresholds) > 1:
            by_attr["threshold"] = thresholds
        for attr, values in by_attr.items():
            if len(values) < 2:
                continue
            refs = [r for rs in values.values() for r in rs]
            desc = "; ".join(f"{v} per {', '.join(rs)}" for v, rs in values.items())
            ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.CONFLICTING_EVIDENCE,
                        f"Sources disagree on the {attr}: {desc}. A later note is not assumed to supersede an earlier one.",
                        refs, "BLOCKER", "note_conflicts")
            ctx.question(f"Which statement about the {attr} is authoritative ({' vs '.join(values)})?",
                         "The historical record contains conflicting requirement statements; no correction can be supported until resolved.",
                         refs, "requirement owner / client")
            if attr == "basis" and ctx.calc is not None:
                cb = self._basis(ctx, ctx.calc)
                for val in values:
                    if val != cb and val in ("GROSS", "NET"):
                        h = ctx.hyp(f"basis_conflict_{val}", f"The requirement intends {val.lower()} exposure (per {', '.join(values[val])}).",
                                    BlockerType.CONFLICTING_EVIDENCE, False, values[val])
                        h.contradicting.extend(values.get(cb or "", []))
                        for twin, why in self._basis_twins(ctx, ctx.calc, val):
                            self._twin_candidate(ctx, h, twin, why, Support.CONTESTED, values[val])
                            c = ctx.cands[f"calc:{twin.definition_id}"]
                            c.support = Support.CONTESTED
                            c.supporting.extend(r for r in values[val] if r not in c.supporting)
                            c.contradicting.extend(r for r in values.get(cb or "", []) if r not in c.contradicting)

    # --- test applicability ----------------------------------------------
    def _check_test_applicability(self, ctx: _Ctx) -> None:
        """Cite every test set aside as inapplicable, and flag (without excluding) tests that only look old."""
        r = ctx.rule
        for ex in ctx.excluded_tests:
            t = ex.test
            t_ref = ctx.ledger.record_field(t, "test_id", f"Test {t.test_id} ({t.timestamp or 'undated'}): {t.outcome.value}",
                                            etype=EvidenceType.TEST_RESULT, excerpt=t.scenario or t.test_id)
            src = ex.source
            m_ref = ctx.ledger.record_field(
                src, ex.field, f"Applicability marker for {t.test_id}: {ex.field}"
                + ("" if ex.explicit else " (untrusted imported text; may only remove evidence)"),
                etype=EvidenceType.NOTE if ex.kind == "note" else EvidenceType.TEST_RESULT)
            refs = [t_ref, m_ref]
            if ex.kind == "version":
                refs.append(ctx.rule_ev("version", "Rule configuration version"))
            elif ex.kind == "scope":
                refs.append(ctx.rule_ev("portfolios", "Rule portfolio scope"))
            chk = ctx.ledger.check(f"test_applicability:{t.test_id}", f"{t.test_id} does not apply: {ex.reason}",
                                   f"basis={ex.kind}; explicit_field={ex.explicit}")
            ctx.finding(FindingKind.DETERMINISTIC_FINDING if ex.explicit else FindingKind.OBSERVED_FACT, BlockerType.CONTEXT,
                        f"Test {t.test_id} is not used as evidence because {ex.reason}. It does not reproduce the failure, "
                        "support any correction or count toward testing status.", refs + [chk], "WARNING", "test_applicability")
            ctx.question(f"Confirm that {t.test_id} does not apply to the current configuration of {r.rule_id}, "
                         "or provide a current test for the same scenario.",
                         f"{t.test_id} was set aside ({ex.kind}); without an applicable test the expected result is not established.",
                         refs, "testing owner")
        mod = (r.last_modified or "")[:10]
        if not _ISO_DATE.match(mod):
            return
        for t in ctx.tests:
            day = (t.timestamp or "")[:10]
            if t.outcome == TestOutcome.FAIL and t.scenario_inputs and _ISO_DATE.match(day) and day < mod:
                t_ref = ctx.ledger.record_field(t, "timestamp", f"Test {t.test_id} date", etype=EvidenceType.TEST_RESULT)
                ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.CONTEXT,
                            f"Test {t.test_id} ({day}) predates the rule's last modification ({mod}). Age alone is not used to "
                            "exclude a test; no explicit obsolete, superseded, version or scope marker was found, so it is used. "
                            "Confirm it still reflects the current configuration.",
                            [t_ref, ctx.rule_ev("last_modified", "Rule last modified")], "INFO", "test_applicability")

    # --- testing evidence ------------------------------------------------
    def _check_testing_evidence(self, ctx: _Ctx) -> None:
        r = ctx.rule
        ts = testing_status(ctx.all_tests, r, ctx.notes)
        s_ref = ctx.rule_ev("status", "Workflow status")
        raw = str(r.original_values.get("status", r.status.value))
        claims_tested = bool(re.search(r"\btest(ed)?\b|\bpass(ed)?\b|\bverified\b", raw, re.IGNORECASE))
        test_refs = [ctx.ledger.record_field(t, "outcome", f"Test {t.test_id} ({t.timestamp}): {t.outcome.value}",
                                             etype=EvidenceType.TEST_RESULT) for t in ctx.tests]
        chk = ctx.ledger.check("testing_status", f"Testing status derived from test records: {ts.value}",
                               f"{len(ctx.tests)} test record(s); latest outcome decides; workflow status not used")
        if claims_tested and ts != ts.TESTED_SUCCESSFULLY:
            ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.TESTING_EVIDENCE_GAP,
                        f"Workflow status label '{raw}' implies successful testing, but the test records show {ts.value} "
                        f"({len(ctx.tests)} test record(s)). Status labels are not test evidence.",
                        [s_ref, chk] + test_refs, "BLOCKER", "testing_evidence")
            ctx.question(f"Provide the successful test evidence for {r.rule_id}, or correct its status label.",
                         "No successful test record supports the 'tested' status.", [s_ref, chk], "testing owner")
        elif r.status.value == "ACTIVE" and ts.value == "UNKNOWN":
            ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.CONTEXT,
                        "Rule is ACTIVE but has no test records; testing status is UNKNOWN (not inferred from workflow status).",
                        [s_ref, chk], "INFO", "testing_evidence")
        else:
            ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.CONTEXT,
                        f"Testing status from test records: {ts.value}.", [chk] + test_refs, "INFO", "testing_evidence")

    # --- threshold review against typed authoritative sources ------------
    def _check_threshold_review(self, ctx: _Ctx) -> None:
        """Runs last so it can see thresholds other checks derived. Only when typed review data exists."""
        r = ctx.rule
        if not threshold_review_applies(r, ctx.notes):
            return
        others = [(c.key, ch[2]) for c in ctx.cands.values() for ch in c.changes if ch[0] == "threshold"]
        out = review_threshold(r, ctx.notes, ctx.review_date, others,
                               expression_operator=ctx.shape.operator if ctx.shape.supported else None,
                               expression_threshold=ctx.shape.threshold if ctx.shape.supported else None)
        ctx.threshold_review = out
        src_refs: dict[str, str] = {}
        for v in out.sources:
            src_refs[v.note.note_id] = ctx.ledger.record_field(
                v.note, "text", f"Source {v.note.note_id} (authority {v.authority or 'not stated'}, status "
                f"{v.status or 'not stated'}, effective {v.effective or 'not stated'}): {v.role}",
                etype=EvidenceType.DOCUMENT)
        rule_refs = [ctx.rule_ev("threshold", "Configured threshold")]
        if r.threshold_operator is not None:
            rule_refs.append(ctx.rule_ev("threshold_operator", "Configured firing operator"))
        if out.operator_source == "expression":
            rule_refs.append(ctx.rule_ev("expression", "Rule expression (pass condition; the rule fires on its complement)"))
        if r.currency is not None:
            rule_refs.append(ctx.rule_ev("currency", "Configured threshold currency"))
        elif _unit(r, "threshold_unit"):
            rule_refs.append(ctx.rule_ev("threshold_unit", "Configured threshold unit"))
        chk = ctx.ledger.check("threshold_review", f"Threshold review as of {out.review_date or 'no review date'}: {out.decision}",
                               out.reason)
        ctx.threshold_refs = {"sources": src_refs, "rule": rule_refs, "check": chk}
        just = [src_refs[i] for i in out.justifying if i in src_refs]
        if out.decision == "CHANGE_SUPPORTED":
            ctx.finding(FindingKind.DETERMINISTIC_FINDING,
                        BlockerType.INCORRECT_THRESHOLD, out.reason, rule_refs + just + [chk], "BLOCKER", "threshold_review")
            h = ctx.hyp("threshold_review", f"The threshold does not meet the in-force authoritative target ({', '.join(out.justifying)}).",
                        BlockerType.INCORRECT_THRESHOLD, True, just + [chk])
            changes, config = self._threshold_review_changes(ctx, out)
            ctx.cand(_Cand(
                key="threshold_review", hyp=h.key, target_type="rule", target_id=r.rule_id, changes=changes,
                config=config, unit=_unit(r, "threshold_unit"),
                support=Support.SUPPORTED, reason=out.reason, supporting=just + [chk],
                impact=f"Only the threshold of {r.rule_id} changes" + _kept_parameters(r, changes, ctx.index.definitions())
                       + "; other parameters are not reviewed by this path"
                       + (f" ({', '.join(out.not_reviewed)})" if out.not_reviewed else "") + ".",
                validation=_boundary_validation(out.target),
                uncertainty=f"Decided as of {out.review_date} from typed source metadata; the source text was parsed "
                            "conservatively and should be confirmed by the reviewer."))
        elif out.decision == "CONFIGURATION_CORRECT":
            ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.CONTEXT, out.reason, rule_refs + just + [chk],
                        "INFO", "threshold_review")
        else:
            refs = rule_refs + just + [chk]
            ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType(out.gap or "MISSING_AUTHORITATIVE_TARGET"),
                        f"Threshold review hold: {out.reason}", refs, "BLOCKER", "threshold_review")
            ctx.question(f"{out.next_action} Missing: {'; '.join(out.missing)}.",
                         "No threshold change can be recommended until an unambiguous in-force authoritative target exists.",
                         refs, "policy owner")
        if out.future_note and out.decision != "HOLD":
            fut = [src_refs[i] for i in out.future_ids if i in src_refs]
            ctx.finding(FindingKind.OBSERVED_FACT, BlockerType.CONTEXT,
                        f"A future authoritative target is not applied before its effective date: {out.future_note}.",
                        fut + [chk], "INFO", "threshold_review")

    @staticmethod
    def _threshold_review_changes(ctx: _Ctx, out: Outcome) -> tuple[list[tuple[str, Any, Any]], Optional[RuleConfig]]:
        """Rule fields to change, and the changed configuration when the rule is evaluable.

        Only the threshold (and, if the target requires it, the operator) changes. Calculation, filter,
        aggregation and grouping are carried over unchanged. When the operator lives in the expression, the
        expression text is updated to the same values."""
        r = ctx.rule
        new_thr = next((b for p, a, b in out.changes if p == "threshold"), r.threshold)
        new_fire = next((b for p, a, b in out.changes if p == "threshold_operator"), None)
        changes = [c for c in out.changes if c[0] == "threshold"]
        if new_fire is not None and out.operator_source == "threshold_operator":
            changes.append(("threshold_operator", r.threshold_operator, new_fire))
        if out.operator_source != "expression" or not ctx.shape.supported:
            return changes, None
        cur_pass = ctx.shape.operator
        new_pass = PASS_WHEN_FIRES_IS[new_fire] if new_fire else cur_pass
        expr = r.expression or ""
        new_expr = re.sub(rf"(<=|>=|<|>)\s*{re.escape(_fmt_expr(ctx.shape.threshold))}\s*$",
                          f"{new_pass} {_fmt_expr(new_thr)}", expr)
        if new_expr != expr:
            changes.append(("expression", expr, new_expr))
        if not r.calculation_field:
            return changes, None
        return changes, ctx.config_with(threshold=new_thr, operator=new_pass)

    def _threshold_review_result(self, ctx: _Ctx, status: InvestigationStatus, corrections: list[ProposedCorrection],
                                 key_to_cid: dict[str, str]) -> Optional[ThresholdReview]:
        out = ctx.threshold_review
        if out is None:
            return None
        refs = ctx.threshold_refs
        decision, reason = out.decision, out.reason
        nxt = NextStep(type=out.next_type, action=out.next_action, source_ids=out.next_ids)  # type: ignore[arg-type]
        missing = list(out.missing)
        cid = key_to_cid.get("threshold_review")
        recommended = any(c.correction_id == cid and c.recommended for c in corrections)
        other = [f for f in ctx.findings if f.severity in ("BLOCKER", "WARNING") and f.check != "threshold_review"]
        if decision == "CHANGE_SUPPORTED" and not (status == InvestigationStatus.POSSIBLE_RESOLUTION and recommended):
            decision = "HOLD"
            blockers = (", ".join(f"{f.finding_id} ({f.blocker_type.value})" for f in other)
                        or ", ".join(q.question_id for q in ctx.questions) or "the overall assessment")
            reason = f"{out.reason} The change is withheld because other findings block the investigation: {blockers}."
            missing.append(f"resolution of {blockers}")
            nxt = NextStep(type="RESOLVE_OTHER_FINDINGS", action=f"Resolve {blockers} before submitting the threshold change.",
                           source_ids=out.next_ids)
        elif decision == "CONFIGURATION_CORRECT" and status != InvestigationStatus.NO_SUPPORTED_RESOLUTION:
            blockers = (", ".join(f"{f.finding_id} ({f.blocker_type.value})" for f in other)
                        or ", ".join(q.question_id for q in ctx.questions) or "the overall assessment")
            nxt = NextStep(type="RESOLVE_OTHER_FINDINGS", action=f"The threshold needs no change; resolve {blockers}.",
                           source_ids=out.next_ids)

        def tv(d: Optional[dict]) -> Optional[ThresholdValue]:
            return None if d is None else ThresholdValue(**d)

        return ThresholdReview(
            review_date=out.review_date, decision=ThresholdDecision(decision), reason=reason,
            configured=ThresholdValue(**out.configured), target=tv(out.target), comparison=out.comparison,  # type: ignore[arg-type]
            stricter_allowed=out.stricter_allowed,
            recommended_change=[ParameterChange(parameter=ch.field, current=ch.current, proposed=ch.proposed)
                                for c in corrections if c.correction_id == cid for ch in c.changes]
            if decision == "CHANGE_SUPPORTED" else [],
            correction_id=cid if decision == "CHANGE_SUPPORTED" else None,
            justifying_source_ids=list(out.justifying), missing=missing,
            sources=[SourceAssessment(source_id=v.note.note_id, authority=v.authority, status=v.status,
                                      effective_date=v.effective, role=v.role, reason=v.reason,  # type: ignore[arg-type]
                                      evidence_ref=refs["sources"][v.note.note_id]) for v in out.sources],
            statements=[ThresholdStatement(source_id=s.source_id, role=role, passage=s.passage,  # type: ignore[arg-type]
                                           value=ThresholdValue(amount=s.amount, unit=s.unit, operator=s.operator),
                                           complete=s.complete, problem=s.problem) for role, s in out.statements],
            not_reviewed=list(out.not_reviewed), next_step=nxt,
            evidence_refs=list(dict.fromkeys(refs["rule"] + [refs["check"]])))

    # ============================================================== step 7
    def _step7_tests(self, ctx: _Ctx) -> None:
        defs = ctx.index.definitions()
        failing = [t for t in ctx.tests if t.outcome == TestOutcome.FAIL and t.scenario_inputs]
        done = []
        for t in failing:
            exp, act = _outcome_word(t.expected_result), _outcome_word(t.actual_result)
            t_ref = ctx.ledger.record_field(t, "scenario_inputs", f"Failed test {t.test_id}: expected {t.expected_result!r}, "
                                                                  f"actual {t.actual_result!r}", etype=EvidenceType.TEST_RESULT,
                                            excerpt=t.scenario or "")
            cur = evaluate_rule(ctx.current_config(), t.scenario_inputs or {}, defs)
            info = {"expected": exp, "actual": act, "current": cur, "ref": t_ref}
            ctx.reproductions[t.test_id] = info
            if cur.outcome in NOT_EVALUATED:
                chk = ctx.ledger.check(f"reproduce:{t.test_id}", f"Current configuration could not be evaluated on {t.test_id}", cur.error)
                ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.CONTEXT,
                            f"The supported-subset evaluator could not evaluate the current configuration on {t.test_id}'s inputs: {cur.error}.",
                            [t_ref, chk], "INFO", "test_reproduction")
                continue
            chk = ctx.ledger.check(f"reproduce:{t.test_id}", f"Current configuration on {t.test_id} inputs: {cur.outcome}", cur.summary())
            if act and cur.outcome == act:
                ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.CONTEXT,
                            f"Re-evaluating the recorded configuration on {t.test_id}'s inputs reproduces the observed result "
                            f"({cur.summary()}), so the configuration explains the failure. (Supported-subset evaluator; not the target engine.)",
                            [t_ref, chk], "INFO", "test_reproduction")
            elif exp and cur.outcome == exp:
                ctx.finding(FindingKind.DETERMINISTIC_FINDING, BlockerType.UNEXPLAINED_TEST_FAILURE,
                            f"Re-evaluating the recorded configuration on {t.test_id}'s inputs gives the EXPECTED result "
                            f"({cur.summary()}), not the observed {act}. The failure is not explained by the recorded configuration; "
                            "the cause may lie in data, engine behavior or a configuration that differs from the export.",
                            [t_ref, chk], "BLOCKER", "test_reproduction")
                ctx.question(f"What inputs and configuration did the target engine actually use for {t.test_id}?",
                             "The recorded configuration produces the expected result, so the observed result cannot be traced to it.",
                             [t_ref, chk], "testing owner")
            for c in ctx.cands.values():
                if c.config is None:
                    continue
                ev = evaluate_rule(c.config, t.scenario_inputs or {}, defs)
                if ev.outcome in NOT_EVALUATED:
                    continue
                cref = ctx.ledger.check(f"reproduce:{t.test_id}:{c.key}", f"Candidate {c.key} on {t.test_id} inputs: {ev.outcome} "
                                        f"(expected {exp})", ev.summary())
                if exp and ev.outcome == exp:
                    c.supporting.append(cref)
                    if cref not in ctx.hyps[c.hyp].supporting:
                        ctx.hyps[c.hyp].supporting.append(cref)
                    if (c.upgrade_on_test and c.support == Support.PLAUSIBLE and act and cur.outcome == act):
                        c.support = Support.SUPPORTED
                        c.reason += (f" Recorded test {t.test_id} is reproduced: the current configuration gives the observed "
                                     f"{act}; this correction gives the expected {exp}.")
                        c.uncertainty = ("The description implies but does not name the aggregation; the recorded test "
                                         "expectation is the deciding evidence.")
                        ctx.hyps[c.hyp].defect = True
                elif exp:
                    c.contradicting.append(cref)
            done.append(t.test_id)
        ctx.step("7. Develop hypotheses", f"{len(ctx.hyps)} hypothesis(es); re-evaluated failed tests {done or 'none (no structured inputs)'}")

    # ============================================================== step 8
    def _step8_assess(self, ctx: _Ctx) -> None:
        for c in ctx.cands.values():
            if c.support == Support.SUPPORTED and c.contradicting:
                c.support = Support.CONTESTED
            elif c.support == Support.PLAUSIBLE and any(r.startswith("E") and "reproduce" in (self._ev(ctx, r).field or "") for r in c.contradicting):
                c.support = Support.CONTRADICTED
        for h in ctx.hyps.values():
            cands = [c for c in ctx.cands.values() if c.hyp == h.key]
            levels = [c.support for c in cands]
            if Support.SUPPORTED in levels:
                h.assessment = Support.SUPPORTED
            elif h.contradicting and h.supporting:
                h.assessment = Support.CONTESTED
            elif Support.CONTESTED in levels:
                h.assessment = Support.CONTESTED
            elif levels and all(lv == Support.CONTRADICTED for lv in levels):
                h.assessment = Support.CONTRADICTED
            else:
                h.assessment = Support.PLAUSIBLE
        # two or more structurally equal SUPPORTED candidates for one hypothesis cannot both be "the" answer
        for h in ctx.hyps.values():
            sup = [c for c in ctx.cands.values() if c.hyp == h.key and c.support == Support.SUPPORTED]
            if len(sup) > 1:
                for c in sup:
                    c.support = Support.PLAUSIBLE
                    c.uncertainty += " Several candidates are equally supported; a discriminating test is required."
                h.assessment = Support.PLAUSIBLE
        ctx.step("8. Evaluate potential corrections", "; ".join(
            f"{c.key}: {c.support.value} ({len(c.changes)} field change(s))" for c in sorted(ctx.cands.values(), key=self._rank)) or "no candidates")

    @staticmethod
    def _ev(ctx: _Ctx, ref: str):
        for e in ctx.ledger.items:
            if e.evidence_id == ref:
                return e
        raise KeyError(ref)

    @staticmethod
    def _rank(c: _Cand) -> tuple:
        order = {Support.SUPPORTED: 0, Support.PLAUSIBLE: 1, Support.CONTESTED: 2, Support.CONTRADICTED: 3}
        n_changes = len([ch for ch in c.changes if ch[0] != "expression"]) or 1
        return (order[c.support], n_changes, c.key)

    # ============================================================== step 9
    def _step9_validation(self, ctx: _Ctx) -> None:
        defs = ctx.index.definitions()
        # contradicted alternatives are kept: showing their outcome helps the analyst rule them out
        viable = [c for c in sorted(ctx.cands.values(), key=self._rank) if c.config is not None][:4]
        current = NamedConfig("current", f"current configuration of {ctx.rule.rule_id}", ctx.current_config(), _unit(ctx.rule, "threshold_unit"))
        named = [current] + [NamedConfig(c.key, "; ".join(f"{f}: {_fmt(a)} -> {_fmt(b)}" for f, a, b in c.changes if f != "expression"),
                                         c.config, c.unit) for c in viable]  # type: ignore[arg-type]
        supplied_disc = self._supplied_scenarios(ctx, named, viable, defs)
        if not viable:
            ctx.step("9. Identify validation requirements", "no evaluable candidate configuration; validation depends on missing information"
                     + (f"; {len(ctx.vtests)} supplied scenario(s) evaluated against the current configuration" if ctx.vtests else ""))
            return
        # (a) recorded test inputs
        for tid, info in ctx.reproductions.items():
            t = next(t for t in ctx.tests if t.test_id == tid)
            results = run_configs(named, t.scenario_inputs or {}, defs)
            vt_id = f"VT{len(ctx.vtests) + 1}"
            disc = is_discriminating(results)
            interp = [f"Recorded expectation for {tid}: {t.expected_result!r}; observed: {t.actual_result!r}."]
            for c, ev in results:
                if info["expected"] and ev.outcome == info["expected"]:
                    interp.append(f"{c.label} yields {ev.outcome}, matching the recorded expectation.")
                elif ev.outcome not in NOT_EVALUATED:
                    interp.append(f"{c.label} yields {ev.outcome}" + (", matching the observed result." if ev.outcome == info["actual"] else "."))
            if not disc:
                interp.append("These inputs do not separate every configuration; see the generated scenario.")
            ctx.vtests.append(ValidationTest(test_id=vt_id, purpose=f"Re-run recorded test {tid} against each configuration",
                                             basis=f"recorded test inputs ({tid})", distinguishes=[c.label for c in named],
                                             scenario=t.scenario_inputs or {}, results=outcomes(results), discriminating=disc,
                                             interpretation=interp))
            for c in viable:
                c.test_ids.append(vt_id)
        # (b) generated discriminating scenario, unless a supplied scenario already separates every configuration
        found = None if supplied_disc else search_discriminating_scenario(named, ctx.index)
        if found:
            scenario, results = found
            vt_id = f"VT{len(ctx.vtests) + 1}"
            disc = is_discriminating(results)
            interp = []
            for c, ev in results:
                interp.append(f"If the target engine reports {ev.summary()}, that is consistent with '{c.label}'.")
            if not disc:
                interp.append("No scenario within the bounded search separates every configuration; listed outcomes coincide for some.")
            elif not outcome_distinct(results):
                interp.append("Some configurations share a PASS/BREACH outcome here; they are distinguished by the reported value.")
            ctx.vtests.append(ValidationTest(test_id=vt_id, purpose="Synthetic scenario chosen to separate the current configuration "
                                             "from each candidate", basis="generated synthetic scenario (bounded search over position sizes)",
                                             distinguishes=[c.label for c in named], scenario=scenario, results=outcomes(results),
                                             discriminating=disc, interpretation=interp))
            for c in viable:
                c.test_ids.append(vt_id)
        ctx.step("9. Identify validation requirements", f"{len(ctx.vtests)} validation test(s); discriminating: "
                 f"{[v.test_id for v in ctx.vtests if v.discriminating]}"
                 + (f"; no generated scenario (supplied {', '.join(supplied_disc)} already separate(s) every configuration)"
                    if supplied_disc else ""))

    def _supplied_scenarios(self, ctx: _Ctx, named: list[NamedConfig], viable: list[_Cand], defs: Any) -> list[str]:
        """Evaluate analyst-supplied synthetic scenarios on every configuration. Inputs are shown as supplied.
        Returns the ids of the supplied tests that separate every configuration."""
        disc_ids: list[str] = []
        for sc in ctx.scenarios:
            scenario = {"portfolio": sc["portfolio"], "positions": sc["positions"]}
            results = run_configs(named, scenario, defs)
            vt_id = f"VT{len(ctx.vtests) + 1}"
            interp = []
            for c, ev in results:
                if ev.outcome == "HOLD":
                    why = ([f"missing {', '.join(ev.missing_inputs)}"] if ev.missing_inputs else []) + (
                        [f"conflicting {', '.join(ev.conflicting_inputs)}"] if ev.conflicting_inputs else [])
                    interp.append(f"{c.label} yields HOLD: {'; '.join(why)}; no PASS or BREACH is computed.")
                elif ev.outcome == "ERROR":
                    interp.append(f"{c.label} could not be evaluated: {ev.error}.")
                else:
                    interp.append(f"{c.label} yields {ev.outcome}: {ev.summary()}.")
            evaluated = {ev.outcome for _, ev in results if ev.outcome not in NOT_EVALUATED}
            if len(evaluated) > 1:
                interp.append("The configurations disagree on this scenario.")
            elif evaluated and len(results) > 1:
                interp.append("Every configuration gives the same outcome on this scenario (a control).")
            ctx.vtests.append(ValidationTest(
                test_id=vt_id, purpose=f"Supplied scenario {sc['scenario_id']}" + (f": {sc['description']}" if sc["description"] else ""),
                basis=f"supplied synthetic scenario {sc['scenario_id']} (analyst input, not source evidence)",
                distinguishes=[c.label for c in named], scenario=scenario, results=outcomes(results),
                discriminating=is_discriminating(results), interpretation=interp))
            if ctx.vtests[-1].discriminating and len(results) > 1:
                disc_ids.append(vt_id)
            for c in viable:
                c.test_ids.append(vt_id)
        return disc_ids

    # ============================================================== step 10
    def _step10_assemble(self, ctx: _Ctx, inv_id: str, created: str) -> InvestigationResult:
        cands = sorted(ctx.cands.values(), key=self._rank)
        gaps = [f for f in ctx.findings if f.severity == "BLOCKER" and f.blocker_type in GAP_TYPES]
        unexplained = [f for f in ctx.findings if f.blocker_type == BlockerType.UNEXPLAINED_TEST_FAILURE]
        defect_hyps = [h for h in ctx.hyps.values() if h.defect]
        disc_tests = [v for v in ctx.vtests if v.discriminating]
        recommended: set[str] = set()

        if ctx.authority_conflict:
            for c in cands:
                c.uncertainty = (c.uncertainty + " " if c.uncertainty else "") + (
                    f"Derived from {ctx.rule.source.ref_id}; other records of {ctx.rule.rule_id} disagree on "
                    f"{', '.join(ctx.authority_conflict)}, so it may not apply to the governing record.")
        if gaps:
            status = InvestigationStatus.NEEDS_INFORMATION
            rationale = "Blocking information is missing or conflicting: " + "; ".join(
                sorted({f.blocker_type.value for f in gaps})) + ". No change is recommended until it is resolved."
            if ctx.authority_conflict:
                rationale = (f"Rule authority is unresolved: records of {ctx.rule.rule_id} disagree on "
                             f"{', '.join(ctx.authority_conflict)}. " + rationale)
        elif defect_hyps and all(any(c.hyp == h.key and c.support == Support.SUPPORTED for c in cands) for h in defect_hyps):
            status = InvestigationStatus.POSSIBLE_RESOLUTION
            for h in defect_hyps:
                best = next(c for c in cands if c.hyp == h.key and c.support == Support.SUPPORTED)
                recommended.add(best.key)
            rationale = ("A deterministic defect was found and exactly one minimal correction per defect is supported by explicit "
                         "evidence. It still requires validation in the target engine; it is not verified.")
        elif defect_hyps and disc_tests and any(
                sum(1 for c in cands if c.hyp == h.key and c.support == Support.PLAUSIBLE) >= 2 for h in defect_hyps):
            status = InvestigationStatus.READY_FOR_VALIDATION
            rationale = ("A configuration defect is certain, but several corrections remain plausible. A discriminating test "
                         "has been defined; its expected outcome must be confirmed with the requirement owner.")
        elif defect_hyps or [h for h in ctx.hyps.values() if h.assessment in (Support.PLAUSIBLE, Support.CONTESTED)]:
            status = InvestigationStatus.NEEDS_INFORMATION
            rationale = ("Possible explanations were found, but the evidence does not determine a correction. "
                         "The open questions must be answered first.")
        else:
            status = InvestigationStatus.NO_SUPPORTED_RESOLUTION
            rationale = ("Deterministic checks found no configuration defect that explains the blocker"
                         + (", and the recorded configuration evaluates to the expected test result" if unexplained else "")
                         + ". No configuration change is supported by the evidence.")

        tr = ctx.threshold_review
        if tr is not None and tr.decision == "CONFIGURATION_CORRECT" and status == InvestigationStatus.NO_SUPPORTED_RESOLUTION:
            rationale = (f"Threshold review as of {tr.review_date}: {tr.reason} No configuration change is supported."
                         + (f" Parameters outside this review were not assessed: {', '.join(tr.not_reviewed)}." if tr.not_reviewed else ""))
        elif tr is not None and tr.decision == "HOLD" and status == InvestigationStatus.NEEDS_INFORMATION:
            rationale = f"Threshold review as of {tr.review_date or 'no review date'}: {tr.reason} " + rationale

        hyp_ids = {h.key: f"H{i + 1}" for i, h in enumerate(ctx.hyps.values())}
        corrections = []
        for i, c in enumerate(cands, start=1):
            corrections.append(ProposedCorrection(
                correction_id=f"C{i}", hypothesis_id=hyp_ids.get(c.hyp), target_record_type=c.target_type,  # type: ignore[arg-type]
                target_record_id=c.target_id,
                changes=[ConfigChange(field=f, current=a, proposed=b) for f, a, b in c.changes],
                support=c.support, recommended=c.key in recommended, reason=c.reason,
                supporting_evidence=list(dict.fromkeys(c.supporting)), contradicting_evidence=list(dict.fromkeys(c.contradicting)),
                behavioral_impact=c.impact, affected_rules=c.affected_rules or [c.target_id] if c.target_type == "rule" else c.affected_rules,
                required_validation=c.validation + (f" See {', '.join(dict.fromkeys(c.test_ids))}." if c.test_ids else ""),
                remaining_uncertainty=c.uncertainty))
        key_to_cid = {c.key: f"C{i}" for i, c in enumerate(cands, start=1)}
        for v in ctx.vtests:
            v.distinguishes = [key_to_cid.get(lbl, lbl) for lbl in v.distinguishes]
            for r in v.results:
                r.label = key_to_cid.get(r.label, r.label)
            v.interpretation = [self._relabel(s, key_to_cid) for s in v.interpretation]
        hypotheses = []
        for h in ctx.hyps.values():
            vts = sorted({t for c in ctx.cands.values() if c.hyp == h.key for t in c.test_ids})
            hypotheses.append(Hypothesis(hypothesis_id=hyp_ids[h.key], statement=h.statement, blocker_type=h.blocker,
                                         assessment=h.assessment or Support.PLAUSIBLE,
                                         supporting_evidence=list(dict.fromkeys(h.supporting)),
                                         contradicting_evidence=list(dict.fromkeys(h.contradicting)), validation_test_ids=vts))
        blockers = list(dict.fromkeys(f.blocker_type for f in ctx.findings if f.severity in ("BLOCKER", "WARNING")
                                      and f.blocker_type not in (BlockerType.CONTEXT, BlockerType.UNTRUSTED_CONTENT)))
        summary = self._summary(ctx, status, blockers, corrections)
        threshold_review = self._threshold_review_result(ctx, status, corrections, key_to_cid)
        result = InvestigationResult(
            investigation_id=inv_id, rule_id=ctx.rule.rule_id, created_at=created, status=status, status_rationale=rationale,
            summary=summary, identified_blocker_types=blockers, analyst_context=ctx.blocker,
            target_configuration={**rule_config(ctx.rule), "description": ctx.rule.description, "source_ref": ctx.rule.source.ref_id},
            requirement_signals=ctx.signals, findings=ctx.findings, evidence=ctx.ledger.items, hypotheses=hypotheses,
            proposed_corrections=corrections, configuration_differences=ctx.diffs, missing_information=ctx.questions,
            validation_tests=ctx.vtests, threshold_review=threshold_review,
            suggested_analyst_note=self._analyst_note(ctx, status, corrections),
            steps=ctx.steps + [StepRecord(step="10. Generate report", detail=f"status {status.value}")],
            model=ModelInfo(adapter="deterministic-engine", mode="offline", model_used=False, succeeded=True),
        )
        return result

    @staticmethod
    def _relabel(text: str, mapping: dict[str, str]) -> str:
        for k, v in sorted(mapping.items(), key=lambda kv: -len(kv[0])):
            text = text.replace(f"'{k}'", f"'{v}'").replace(f"{k} yields", f"{v} yields")
        return text

    def _summary(self, ctx: _Ctx, status: InvestigationStatus, blockers: list[BlockerType], corrections: list[ProposedCorrection]) -> str:
        r = ctx.rule
        rec = [c for c in corrections if c.recommended]
        parts = [f"{r.rule_id} ('{r.name}')."]
        main = [f for f in ctx.findings if f.severity == "BLOCKER"]
        if main:
            parts.append("Main finding: " + main[0].statement)
        if rec:
            ch = "; ".join(f"{x.field} {_fmt(x.current)} -> {_fmt(x.proposed)}" for c in rec for x in c.changes if x.field != "expression")
            parts.append(f"Smallest supported correction ({', '.join(c.correction_id for c in rec)}): {ch}. Requires validation.")
        elif status == InvestigationStatus.READY_FOR_VALIDATION:
            plaus = [c.correction_id for c in corrections if c.support == Support.PLAUSIBLE]
            parts.append(f"Competing corrections {', '.join(plaus)} remain; run the discriminating test before choosing.")
        elif status == InvestigationStatus.NEEDS_INFORMATION:
            parts.append(f"Unable to recommend a specific change until {len(ctx.questions)} open question(s) are answered.")
        elif status == InvestigationStatus.NO_SUPPORTED_RESOLUTION:
            parts.append("No configuration change is supported by the available evidence.")
        return " ".join(parts)

    def _analyst_note(self, ctx: _Ctx, status: InvestigationStatus, corrections: list[ProposedCorrection]) -> str:
        r = ctx.rule
        lines = [f"Investigation of {r.rule_id}: status {status.value}."]
        for f in [f for f in ctx.findings if f.severity == "BLOCKER"][:3]:
            lines.append(f"- {f.statement}")
        rec = [c for c in corrections if c.recommended]
        for c in rec:
            lines.append(f"- Proposed ({c.correction_id}, pending validation): " + "; ".join(
                f"{x.field}: {_fmt(x.current)} -> {_fmt(x.proposed)}" for x in c.changes if x.field != "expression") + ".")
        for q in ctx.questions[:3]:
            lines.append(f"- Open question: {q.question}")
        lines.append("No configuration was changed by this investigation.")
        return "\n".join(lines)


def _kept_parameters(r: Any, changes: list[tuple[str, Any, Any]], defs: Any = None) -> str:
    """' (kept as configured: grouping ISSUER, ...)' for the evaluated parameters a threshold change leaves as they are.
    The calculation is shown with its definition, so the denominator it divides by is visible."""
    changed = {c[0] for c in changes}
    kept = []
    for name in ("calculation_field", "aggregation", "grouping", "security_filter"):
        v = getattr(r, name, None)
        if name in changed or v in (None, ""):
            continue
        text = f"{name} {getattr(v, 'value', v)}"
        if name == "calculation_field" and defs is not None:
            formula = defs.calculation(v)
            if formula:
                text += f" = {formula}"
        kept.append(text)
    return f" (kept as configured: {', '.join(kept)})" if kept else ""


def _boundary_validation(target: Optional[dict[str, Any]]) -> str:
    """Which two cases separate the old and new threshold, given the target's firing operator."""
    op = (target or {}).get("operator")
    pair = {">": ("one exactly at the target", "one just above it"), ">=": ("one just below the target", "one exactly at it"),
            "<": ("one exactly at the target", "one just below it"), "<=": ("one just above the target", "one exactly at it")}
    if op not in pair:
        return "Run cases on both sides of the target in the target engine."
    quiet, fires = pair[op]
    return f"Run {quiet} and {fires} in the target engine; only the latter should fire."


def _fmt_expr(v: Optional[float]) -> str:
    if v is None:
        return ""
    return str(int(v)) if float(v).is_integer() else repr(v)
