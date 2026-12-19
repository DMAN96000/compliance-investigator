"""Deterministic validation of a Rule Lab model answer.

The model proposes; this module decides whether the proposal is supported by what the tools actually returned in
this investigation. It recomputes every replay itself instead of trusting the model's account of one. Nothing here
depends on a particular rule, case or answer.

Checks, in short:

- citations: each cited identifier was returned by a tool in this investigation and belongs to this rule's case
  (rule, its notes and tests, policies covering it, its dependency closure, its fields); check and impact ids
  must have been produced in this investigation; excluded (inapplicable) tests are not evidence;
- changes: only editable configuration fields, ``from`` equal to the current value, ``to`` usable in this case
  (real definitions and fields, a known grouping or aggregation); data values can never be set;
- policy date and status: every governing policy cited for PROPOSE_CHANGE or LEAVE_AS_IS must be EFFECTIVE on
  the case's policy date (explicit as-of date, else the single date of the recorded test under review). Draft,
  ended, future-dated or unresolved policies, or no policy date at all, validate nothing (the answer is to HOLD and
  ask for the date);
- PROPOSE_CHANGE: each changed field has affirmative support from an effective, authoritative governing policy
  (the policy states the new grouping, aggregation or limit, names the new calculation, or defines exactly the
  scope the new filter sets). Not contradicting a policy is not support. The changed configuration also must not
  contradict a governing policy. Replaying each applicable recorded test reproduces a comparable (PASS/BREACH)
  recorded result on the current configuration and gives the expected result on the proposed one. No position
  with missing inputs is dropped from scope. The retest has one expected flag and one expected non-flag;
- HOLD: no change; each missing input found by replay is named, with a lookup;
- LEAVE_AS_IS: no change; an effective governing policy states the current limit; replay reproduces a comparable
  recorded result with no missing inputs;
- retest items that cite a check must match what that check computed, on the configuration they claim;
- impact claims need an impact assessment from this investigation of a field the proposal actually changes; an
  assessment of an unchanged shared definition is not evidence of shared impact.
"""

from __future__ import annotations

import re
from typing import Any, Optional, Union

from ..expressions.dependencies import is_filter_reference
from ..expressions.parser import BoolOp, Compare, InList, Ref, Str, parse
from ..investigation.requirements import extract
from .answer import Change, FollowUpAnswer, Impact, Recommendation, RetestItem
from .case import COMPARABLE, Case, canonical_aggregation, canonical_grouping, recorded_outcome
from .tools import RuleLabTools

_INLINE = re.compile(r"\[([A-Za-z][A-Za-z0-9_\-]{0,79})\]")
_SCOPE_CLAIM = re.compile(r"\b(?:rule[- ]local|no (?:other|shared|downstream) (?:rules?|impact|definitions?)|"
                          r"(?:does not|doesn't|will not|won't) affect (?:any )?other rules?|only affects)\b", re.IGNORECASE)
_SHARED_CLAIM = re.compile(r"\b(?:(?:would|will|could|may) )?also (?:affect|impact|change)s?\b|\bshared impact\b|"
                           r"\b(?:affect|impact)s? (?:other|several|multiple|downstream) rules\b", re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:not|no|never|n't|nor|without)\W*(?:\w+\W+){0,2}$", re.IGNORECASE)


def _canon(field: str, value: Any) -> Any:
    if field == "grouping":
        return canonical_grouping(value)
    if field == "aggregation":
        return canonical_aggregation(value)
    if field == "threshold":
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    return None if value is None else str(value).strip()


def changes_dict(changes: list[Change]) -> dict[str, Any]:
    return {c.field: c.to for c in changes}


def _same_changes(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return set(a) == set(b) and all(_canon(k, a[k]) == _canon(k, b[k]) for k in a)


class _Ctx:
    def __init__(self, case: Case, tools: RuleLabTools):
        self.case = case
        self.tools = tools
        self.violations: list[str] = []
        self.warnings: list[str] = []
        self.replay_errors: list[str] = []
        self._scope: Optional[set[str]] = None
        self.tests = {t["record"].test_id: t for t in case.tests()}

    @property
    def scope(self) -> set[str]:
        if self._scope is None:
            self._scope = self.case.scope_ids()
        return self._scope

    def bad(self, msg: str) -> None:
        if msg not in self.violations:
            self.violations.append(msg)

    def cite(self, ident: str, where: str) -> None:
        if re.fullmatch(r"CHK\d+", ident):
            if ident not in self.tools.checks:
                self.bad(f"{where}: check {ident} was not produced in this investigation")
            return
        if re.fullmatch(r"IMP\d+", ident):
            if ident not in self.tools.impacts:
                self.bad(f"{where}: impact assessment {ident} was not produced in this investigation")
            return
        if ident not in self.tools.retrieved:
            self.bad(f"{where}: {ident} was not returned by any tool in this investigation (unsupported citation)")
            return
        if ident not in self.scope:
            self.bad(f"{where}: {ident} is not part of the {self.case.rule_id} case (unrelated evidence)")
            return
        t = self.tests.get(ident)
        if t is not None and not t["applicable"]:
            self.bad(f"{where}: test {ident} does not apply to the current rule ({t['excluded_reason']})")


def _cite_all(ctx: _Ctx, ids: list[str], where: str) -> None:
    for i in ids:
        ctx.cite(i, where)


def _inline(ctx: _Ctx, text: str, where: str) -> list[str]:
    ids = _INLINE.findall(text or "")
    _cite_all(ctx, ids, where)
    return ids


def _check_changes(ctx: _Ctx, changes: list[Change]) -> dict[str, Any]:
    seen: set[str] = set()
    for c in changes:
        if c.field in seen:
            ctx.bad(f"change to '{c.field}' is listed twice")
        seen.add(c.field)
    as_dict = changes_dict(changes)
    for problem in ctx.case.validate_changes(as_dict):
        ctx.bad(f"proposed change rejected: {problem}")
    for c in changes:
        if c.field not in as_dict or ctx.case.validate_changes({c.field: c.to}):
            continue
        current = ctx.case.source_value(c.field)
        if _canon(c.field, c.from_) != _canon(c.field, current):
            ctx.bad(f"change to '{c.field}' states from={c.from_!r}, but the current value is {current!r}")
        if _canon(c.field, c.to) == _canon(c.field, current):
            ctx.bad(f"change to '{c.field}' does not change anything (already {current!r})")
    return as_dict


def _policy_consistency(ctx: _Ctx, policy_ids: list[str], config: dict[str, Any], label: str) -> list[dict[str, Any]]:
    """Each governing policy must be retrieved, in the case, authoritative and in effect, and the configuration
    must agree with the policy's explicit wording (threshold, bound direction, grouping, aggregation)."""
    if not policy_ids:
        ctx.bad(f"{label}: no governing policy is named; a decision about the configuration needs an authoritative "
                "requirement")
        return []
    policies = {p["note"].note_id: p for p in ctx.case.policies()}
    run = ctx.case.run_config({k: config[k] for k in ("grouping", "aggregation", "threshold") if config.get(k) is not None})
    out = []
    for pid in policy_ids:
        ctx.cite(pid, "governing policy")
        p = policies.get(pid)
        if p is None:
            ctx.bad(f"governing policy {pid} is not a policy record that covers {ctx.case.rule_id}")
            continue
        if not p["authoritative"]:
            ctx.bad(f"governing policy {pid} is not marked authoritative")
        if not p["in_effect"]:
            basis = ctx.case.policy_date()
            if basis["date"] is None:
                ctx.bad(f"governing policy {pid} cannot be shown to be in effect: the policy date is unresolved "
                        f"({basis['source']}); HOLD and ask for the as-of date")
            else:
                ctx.bad(f"governing policy {pid} is not in effect on {basis['date']} ({basis['source']}): "
                        f"{p['effective_status']}, {p['effective_reason']}")
        sig = extract(p["note"].text, ctx.case.dictionary())
        row: dict[str, Any] = {"policy": pid, "configuration": label, "agrees": [], "contradicts": []}
        for s in sig.get("threshold"):
            v, unit = s.value["value"], s.value["unit"]
            cfg_unit = str(config.get("threshold_unit") or "").upper()
            if unit == "PERCENT" and cfg_unit.startswith("PERCENT") and config.get("threshold") is not None:
                (row["agrees"] if float(config["threshold"]) == v else row["contradicts"]).append(
                    f"threshold: policy '{s.passage}', configuration {config['threshold']}")
        for s in sig.get("bound_direction"):
            op = run.operator
            if op in ("<", "<=", ">", ">="):
                ok = (s.value == "UPPER") == (op in ("<", "<="))
                (row["agrees"] if ok else row["contradicts"]).append(
                    f"bound: policy '{s.passage}' ({s.value.lower()} bound), configuration passes when value {op} limit")
        for s in sig.get("grouping"):
            (row["agrees"] if run.grouping == s.value else row["contradicts"]).append(
                f"grouping: policy '{s.passage}', configuration {config['grouping']}")
        for s in sig.get("aggregation"):
            (row["agrees"] if run.aggregation == s.value else row["contradicts"]).append(
                f"aggregation: policy '{s.passage}', configuration {config['aggregation']}")
        for c in row["contradicts"]:
            ctx.bad(f"{label} configuration contradicts governing policy {pid}: {c}")
        out.append(row)
    return out


def _supporting(ctx: _Ctx, policy_ids: list[str]) -> list[dict[str, Any]]:
    """Governing policies that can support a decision: in the case, authoritative and EFFECTIVE on the policy date."""
    return [p for p in ctx.case.policies()
            if p["note"].note_id in policy_ids and p["authoritative"] and p["in_effect"]]


def _percentages(text: str) -> set[float]:
    return {float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b)", text or "")}


def _stated_limits(ctx: _Ctx, policy_ids: list[str]) -> set[float]:
    """Percentages written in the governing policies that are authoritative and effective."""
    out: set[float] = set()
    for p in _supporting(ctx, policy_ids):
        out |= _percentages(p["note"].text)
    return out


def _filter_scope(ctx: _Ctx, value: Any) -> Optional[dict[str, set[str]]]:
    """field -> allowed literal values, when the filter is FIELD == 'v' / FIELD IN ('v', ...) joined by AND; None for
    anything else (other operators, OR, negation, nested filters), which Rule Lab cannot match to policy wording."""
    text = str(value or "").strip()
    if is_filter_reference(text):
        f = ctx.case.retrieval.index.filt(text)
        text = f.expression if f is not None else ""
    pr = parse(text)
    if not pr.supported or pr.ast is None:
        return None
    parts = pr.ast.operands if isinstance(pr.ast, BoolOp) and pr.ast.op == "AND" else (pr.ast,)
    out: dict[str, set[str]] = {}
    for n in parts:
        if (isinstance(n, Compare) and n.op == "==" and isinstance(n.left, Ref) and n.left.kind == "field"
                and isinstance(n.right, Str)):
            field, vals = n.left.name, {n.right.value.upper()}
        elif (isinstance(n, InList) and not n.negated and isinstance(n.operand, Ref) and n.operand.kind == "field"
              and isinstance(n.values, tuple) and n.values and all(isinstance(v, Str) for v in n.values)):
            field, vals = n.operand.name, {v.value.upper() for v in n.values}
        else:
            return None
        out[field] = out[field] & vals if field in out else vals
    return out


def _policy_scope(ctx: _Ctx, text: str) -> dict[str, set[str]]:
    """field -> values the policy wording names through data-dictionary terms that carry a value."""
    out: dict[str, set[str]] = {}
    for s in extract(text, ctx.case.dictionary()).get("scope"):
        if s.value.get("value"):
            out.setdefault(s.value["field"], set()).add(str(s.value["value"]).upper())
    return out


def _dropped_positions(replays: list[dict[str, Any]]) -> list[str]:
    """Positions the current configuration counts but the proposed one leaves out of scope, per replayed test."""
    out = []
    for r in replays:
        cur, prop = r["current"], r.get("proposed")
        if not prop:
            continue
        dropped = sorted(set(prop["out_of_scope_positions"]) - set(cur["out_of_scope_positions"]))
        if dropped:
            out.append(f"{', '.join(dropped)} in {r['test_id']} ({cur['outcome']} -> {prop['outcome']})")
    return out


def _affirmative_support(ctx: _Ctx, changes: dict[str, Any], policy_ids: list[str],
                         replays: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each changed field needs a governing policy that is authoritative, effective on the policy date and states
    the new value for that field and scope. Silence (no contradiction) is not support."""
    supporting = _supporting(ctx, policy_ids)
    names = ", ".join(p["note"].note_id for p in supporting) or "none"
    rows = []
    for field, to in changes.items():
        backers: list[str] = []
        for p in supporting:
            n = p["note"]
            sig = extract(n.text, ctx.case.dictionary())
            if field == "grouping":
                ok = any(s.value == canonical_grouping(to) for s in sig.get("grouping"))
            elif field == "aggregation":
                ok = any(s.value == canonical_aggregation(to) for s in sig.get("aggregation"))
            elif field == "threshold":
                ok = float(to) in _percentages(n.text)
            elif field == "calculation_field":
                calc = ctx.case.retrieval.index.calc(str(to))
                ok = str(to) in n.text or bool(calc is not None and calc.name and
                                               calc.name.lower() in n.text.lower())
            elif field == "security_filter":
                want, have = _filter_scope(ctx, to), _policy_scope(ctx, n.text)
                ok = bool(want) and all(have.get(f) == v for f, v in want.items())
            else:
                ok = False
            if ok:
                backers.append(n.note_id)
        rows.append({"field": field, "to": to, "supported_by": backers})
        if backers:
            continue
        what = {"grouping": f"a {canonical_grouping(to) or to} grouping",
                "aggregation": f"a {canonical_aggregation(to) or to} aggregation",
                "threshold": f"a limit of {to}", "calculation_field": f"the calculation {to}",
                "security_filter": f"the scope the filter {to!r} sets"}.get(field, repr(to))
        msg = (f"the change to '{field}' has no affirmative policy support: no effective, authoritative governing "
               f"policy (effective: {names}) states {what}; not contradicting a policy is not support")
        if field == "security_filter":
            dropped = _dropped_positions(replays)
            if dropped:
                msg += f". The proposed scope removes positions the current configuration counts: {'; '.join(dropped)}"
        ctx.bad(msg)
    return rows


def _check_retest(ctx: _Ctx, items: list[RetestItem], proposal: Optional[dict[str, Any]]) -> None:
    for i, item in enumerate(items, 1):
        where = f"retest item {i}"
        if item.configuration == "proposed" and not proposal:
            ctx.bad(f"{where}: refers to a proposed configuration, but no change is proposed")
            continue
        if item.check is None:
            continue
        ctx.cite(item.check, where)
        chk = ctx.tools.checks.get(item.check)
        if chk is None:
            continue
        if item.configuration == "current" and chk["changes"]:
            ctx.bad(f"{where}: {item.check} ran a what-if configuration, not the current one")
            continue
        if item.configuration == "proposed" and not _same_changes(chk["changes"], proposal or {}):
            ctx.bad(f"{where}: {item.check} did not run the proposed change {proposal}")
            continue
        groups = {g["group"]: g for g in chk["groups"]}
        missing = {m["position_id"] for m in chk["missing_inputs"]} | {m["security_id"] for m in chk["missing_inputs"]}
        if item.kind == "missing_data":
            if item.target not in missing or chk["outcome"] != "HOLD":
                ctx.bad(f"{where}: {item.check} does not show {item.target} held for missing input")
        elif item.kind == "expected_flag":
            if groups.get(item.target, {}).get("result") != "BREACH":
                ctx.bad(f"{where}: {item.check} does not flag {item.target}")
        else:
            g = groups.get(item.target)
            clear = (g is not None and g["result"] == "PASS") or item.target in chk["out_of_scope_positions"]
            if not clear:
                ctx.bad(f"{where}: {item.check} does not show {item.target} clear")


def _claims_shared(text: str) -> bool:
    return any(not _NEGATION.search(text[: m.start()]) for m in _SHARED_CLAIM.finditer(text or ""))


def _check_impact(ctx: _Ctx, impact: Optional[Impact], changed: list[str], text: str) -> None:
    """Impact claims are about the fields the proposal changes. An assessment of anything else, such as a shared
    calculation the proposal leaves untouched, is not evidence of what the change affects."""
    if impact is None or impact.scope == "RULE_LOCAL":
        if _claims_shared(text):
            ctx.bad("the answer says other rules are affected, but no cited impact assessment of a changed field "
                    f"({', '.join(changed) or 'no change proposed'}) shows shared impact")
    if impact is None:
        if _SCOPE_CLAIM.search(text or ""):
            if not any(i["rule_local"] and i["target"] in changed for i in ctx.tools.impacts.values()) or not changed:
                ctx.bad("the answer claims the change is confined to this rule without a matching impact assessment")
        return
    _cite_all(ctx, impact.evidence, "impact")
    if not changed:
        ctx.bad("impact: there is no proposed change to assess")
        return
    relevant = []
    for iid in impact.evidence:
        c = ctx.tools.impacts.get(iid)
        if c is None:
            continue
        if c["target"] not in changed:
            ctx.bad(f"impact: {iid} assesses {c['target']}, which the proposal does not change (changed: "
                    f"{', '.join(changed)}); an unchanged definition is not evidence of the change's impact")
        else:
            relevant.append(c)
    if impact.scope == "RULE_LOCAL":
        for f in changed:
            if not any(c["target"] == f and c["rule_local"] for c in relevant):
                ctx.bad(f"impact: no cited assessment shows the change to '{f}' is confined to {ctx.case.rule_id}")
        if impact.other_rules_affected:
            ctx.bad("impact: RULE_LOCAL cannot list other affected rules")
    else:
        if not any(not c["rule_local"] for c in relevant):
            ctx.bad(f"impact: no cited assessment of a changed field ({', '.join(changed)}) shows shared impact")
        affected = {r for c in relevant for r in c["rules_affected"]}
        extra = set(impact.other_rules_affected) - affected
        if extra:
            ctx.bad(f"impact: {sorted(extra)} are not affected according to the cited assessments of the changed "
                    "field(s)")


def _replays(ctx: _Ctx, changes: Optional[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for tid, t in ctx.tests.items():
        if not t["applicable"] or not t["record"].scenario_inputs:
            continue
        cur = ctx.case.replay(tid)
        prop = ctx.case.replay(tid, changes) if changes is not None else None
        failed = [r for r in (cur, prop) if r is not None and not r.get("ok")]
        if failed:
            ctx.replay_errors.append(f"{tid}: {failed[0]['error']}")
            continue
        row = {"test_id": tid, "recorded_expected": t["record"].expected_result,
               "recorded_actual": t["record"].actual_result, "current": cur}
        if prop is not None:
            row["proposed"] = prop
        out.append(row)
    return out


def _reproduces(ctx: _Ctx, r: dict[str, Any]) -> bool:
    """A local replay reproduces a recorded result only when that result is a comparable PASS/BREACH and equal."""
    cur, actual = r["current"], recorded_outcome(r["recorded_actual"])
    if actual not in COMPARABLE:
        shown = repr(r["recorded_actual"]) if r["recorded_actual"] not in (None, "") else "none"
        ctx.bad(f"{r['test_id']} has no comparable recorded result (recorded actual: {shown}); the local "
                f"{cur['outcome']} replay cannot be confirmed as reproducing it")
        return False
    if cur["outcome"] != actual:
        ctx.bad(f"replaying {r['test_id']} on the current configuration gives {cur['outcome']}, not the recorded "
                f"{r['recorded_actual']}; the observed result is not reproduced")
        return False
    return True


def _n(v: Any) -> str:
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


def _brief(rep: dict[str, Any]) -> dict[str, Any]:
    return {k: rep.get(k) for k in ("outcome", "groups", "missing_inputs", "out_of_scope_positions")}


def validate_recommendation(rec: Recommendation, case: Case, tools: RuleLabTools) -> tuple[list[str], dict[str, Any]]:
    ctx = _Ctx(case, tools)
    for i, claim in enumerate(rec.why, 1):
        _cite_all(ctx, claim.evidence, f"why[{i}]")
        _inline(ctx, claim.text, f"why[{i}]")
    _inline(ctx, rec.issue, "issue")
    for i, m in enumerate(rec.missing_facts, 1):
        _cite_all(ctx, m.evidence, f"missing_facts[{i}]")
    if case.conflicting_records and rec.decision != "HOLD":
        ctx.bad(f"the records of {case.rule_id} disagree; only HOLD is supported until one authoritative "
                "configuration is identified")
    for c in case.definition_conflicts():
        if rec.decision != "HOLD":
            ctx.bad(f"definition {c['definition_id']} has {len(c['occurrences'])} conflicting records; only HOLD is "
                    "supported until one authoritative definition is identified")

    before = case.configuration()
    verified: dict[str, Any] = {"policy_date": case.policy_date(), "configuration_before": before}
    if rec.decision == "PROPOSE_CHANGE":
        if not rec.proposed_changes:
            ctx.bad("PROPOSE_CHANGE without a proposed change")
        changes = _check_changes(ctx, rec.proposed_changes)
        valid = bool(changes) and not case.validate_changes(changes)
        after = case.configuration_after(changes) if valid else before
        verified.update(configuration_after=after, changed=sorted(changes),
                        preserved={k: v for k, v in before.items() if after.get(k) == v and k not in changes})
        verified["policy_consistency"] = _policy_consistency(ctx, rec.governing_policies, after, "proposed")
        if valid and changes:
            replays = _replays(ctx, changes)
            verified["policy_support"] = _affirmative_support(ctx, changes, rec.governing_policies, replays)
            proof = []
            for r in replays:
                cur, prop = r["current"], r["proposed"]
                actual, expected = recorded_outcome(r["recorded_actual"]), recorded_outcome(r["recorded_expected"])
                if expected not in COMPARABLE:
                    continue
                ok_cur = _reproduces(ctx, r)
                ok_prop = prop["outcome"] == expected
                proof.append({"test_id": r["test_id"], "recorded_actual": r["recorded_actual"],
                              "recorded_expected": r["recorded_expected"], "current": _brief(cur),
                              "proposed": _brief(prop), "reproduces_observed": ok_cur, "achieves_expected": ok_prop})
                if not ok_prop:
                    ctx.bad(f"replaying {r['test_id']} with the proposed change gives {prop['outcome']}, not the "
                            f"expected {r['recorded_expected']}")
                dropped = {m["position_id"] for m in cur["missing_inputs"]} & set(prop["out_of_scope_positions"])
                if dropped:
                    ctx.bad(f"the proposed change removes {sorted(dropped)} from scope although their inputs are "
                            "missing; missing inputs must be resolved, not excluded")
            if not proof:
                ctx.bad("no applicable recorded test with an expected PASS/BREACH result demonstrates the change; "
                        "HOLD and ask for one")
            verified["proof"] = proof
        kinds = {(r.kind, r.configuration) for r in rec.retest}
        if ("expected_flag", "proposed") not in kinds or ("expected_non_flag", "proposed") not in kinds:
            ctx.bad("PROPOSE_CHANGE needs a retest with one expected flag and one expected non-flag on the proposed "
                    "configuration")
        _check_retest(ctx, rec.retest, changes)
        _check_impact(ctx, rec.impact, sorted(changes), rec.issue + " " + " ".join(c.text for c in rec.why))
    else:
        if rec.proposed_changes:
            ctx.bad(f"{rec.decision} cannot carry a proposed change")
        if rec.impact is not None:
            ctx.bad("impact: there is no proposed change to assess")
        _check_retest(ctx, rec.retest, None)
        replays = _replays(ctx, None)
        verified["replays"] = [{"test_id": r["test_id"], "recorded_actual": r["recorded_actual"],
                                "recorded_expected": r["recorded_expected"], "current": _brief(r["current"])}
                               for r in replays]
        if rec.decision == "HOLD":
            if not rec.missing_facts:
                ctx.bad("HOLD must name at least one missing fact and the lookup that resolves it")
            named = " ".join(f"{m.fact} {m.lookup}" for m in rec.missing_facts)
            for r in replays:
                for m in r["current"]["missing_inputs"]:
                    who = [x for x in (m["position_id"], m["security_id"]) if x]
                    if m["field"] not in named or not any(w in named for w in who):
                        ctx.bad(f"HOLD does not name the missing input found by replay: {m['field']} for "
                                f"{'/'.join(who)} in {r['test_id']}")
            if rec.governing_policies:
                verified["policy_consistency"] = []
                for pid in rec.governing_policies:
                    ctx.cite(pid, "governing policy")
        else:  # LEAVE_AS_IS
            verified["policy_consistency"] = _policy_consistency(ctx, rec.governing_policies, before, "current")
            stated = _stated_limits(ctx, rec.governing_policies)
            if before.get("threshold") is not None and float(before["threshold"]) not in stated:
                ctx.bad(f"LEAVE_AS_IS has no affirmative policy support: no effective, authoritative governing policy "
                        f"states the current limit {_n(before['threshold'])} (stated: "
                        f"{', '.join(_n(x) for x in sorted(stated)) or 'none'})")
            if not replays:
                ctx.bad("LEAVE_AS_IS needs an applicable recorded test that Rule Lab can replay to confirm the result")
            for r in replays:
                cur = r["current"]
                if cur["outcome"] not in COMPARABLE:
                    ctx.bad(f"replaying {r['test_id']} on the current configuration gives {cur['outcome']}; the result "
                            "cannot be confirmed, so HOLD")
                else:
                    _reproduces(ctx, r)
    if ctx.replay_errors:
        verified["replay_errors"] = ctx.replay_errors
        if rec.decision != "HOLD":
            for e in ctx.replay_errors:
                ctx.bad(f"the validator could not replay {e}")
    verified["warnings"] = ctx.warnings
    return ctx.violations, verified


def validate_follow_up(ans: FollowUpAnswer, case: Case, tools: RuleLabTools,
                       accepted: Optional[Recommendation]) -> tuple[list[str], dict[str, Any]]:
    ctx = _Ctx(case, tools)
    _cite_all(ctx, ans.evidence, "evidence")
    _inline(ctx, ans.answer, "answer")
    proposal = changes_dict(accepted.proposed_changes) if accepted and accepted.decision == "PROPOSE_CHANGE" else None
    _check_retest(ctx, ans.retest, proposal)
    _check_impact(ctx, ans.impact, sorted(proposal or {}), ans.answer)
    executed = [r.check for r in ans.retest if r.check]
    return ctx.violations, {"executed_checks": executed, "warnings": ctx.warnings}


def validate(answer: Union[Recommendation, FollowUpAnswer], case: Case, tools: RuleLabTools,
             accepted: Optional[Recommendation] = None) -> tuple[list[str], dict[str, Any]]:
    if isinstance(answer, Recommendation):
        return validate_recommendation(answer, case, tools)
    return validate_follow_up(answer, case, tools, accepted)
