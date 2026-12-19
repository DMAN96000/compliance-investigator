"""Concise analyst card and detailed Markdown report for a Rule Lab session."""

from __future__ import annotations

import json
from typing import Any

from .session import effective_decision

_WIDTH = 100


def _n(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _groups(chk: dict[str, Any]) -> str:
    def one(g: dict[str, Any]) -> str:
        base = f"{g['group']} {_n(g['value'])} {g['result']}"
        contrib = g.get("contributions") or []
        if len(contrib) > 1:
            base += " (= " + " + ".join(f"{p} {_n(round(v, 2))}" for p, v in contrib) + ")"
        return base

    parts = [one(g) for g in chk["groups"]]
    if chk["missing_inputs"]:
        parts += [f"{m['position_id']} missing {m['field']}" for m in chk["missing_inputs"]]
    return "; ".join(parts) or "no groups"


def _check_line(chk: dict[str, Any]) -> str:
    cfg = "current" if not chk["changes"] else "what-if " + ", ".join(f"{k}={_n(v)}" for k, v in chk["changes"].items())
    rec = []
    if chk.get("recorded_actual"):
        rec.append(f"recorded actual {chk['recorded_actual']}")
    if chk.get("recorded_expected"):
        rec.append(f"recorded expected {chk['recorded_expected']}")
    return f"{chk['check_id']} {chk['test_id']} [{cfg}]: {chk['outcome']} - {_groups(chk)} ({'; '.join(rec)})"


def _retest_lines(items: list[dict[str, Any]], checks: dict[str, Any]) -> list[str]:
    label = {"expected_flag": "Expected flag", "expected_non_flag": "Expected non-flag", "missing_data": "Missing data"}
    executed = [i for i in items if i.get("check")]
    planned = [i for i in items if not i.get("check")]
    out = []
    if executed:
        out.append("  Observed locally (Rule Lab replay, simplified evaluator, fictional inputs):")
        for i in executed:
            out.append(f"    - {label[i['kind']]} ({i['configuration']}): {i['target']} - {i['description']} [{i['check']}]")
    if planned:
        out.append("  Proposed target-engine tests (expected outcomes; NOT executed here):")
        for i in planned:
            out.append(f"    - {label[i['kind']]} ({i['configuration']}): {i['target']} - {i['description']}")
    return out


def _policy_date_lines(session: dict[str, Any]) -> list[str]:
    basis = session.get("policy_date") or {}
    if basis.get("date"):
        return [f"  Policy date: {basis['date']} ({basis['source']})"]
    return [f"  Policy date: UNRESOLVED ({basis.get('source') or 'no case'})",
            "  Needed: the as-of date on which policy effectiveness is judged; rerun with --as-of YYYY-MM-DD. "
            "No policy can validate a change or LEAVE_AS_IS until then."]


def guide_lines(g: dict[str, Any]) -> list[str]:
    """The guide lookup, kept apart from what the case evidence and replay show."""
    if g["status"] == "NOT_RUN":
        return ["", f"Guide lookup: not run ({g['reason']}; decision {g['decision']})."]
    lines = ["", "Guide lookup (separate from the case evidence and replay above; the decision is unchanged: "
             f"{g['decision']})", f"  {g['notice']}"]
    lib = g.get("library") or {}
    lines.append(f"  Guides: {lib.get('files', 0)} PDF files, {lib.get('pages_with_text', 0)} pages with text, "
                 f"read from {g['guides_dir']}")
    for u in lib.get("unreadable") or []:
        lines.append(f"  Not readable: {u['file']} ({u['problem']})")
    for u in lib.get("order_unverified") or []:
        lines.append(f"  Page order not verified: {u['file']} from page {u['from_page']} on ({u['problem']}); no page "
                     "there is cited.")
    if g["status"] == "UNAVAILABLE":
        return lines + [f"  Guides unavailable: {g['reason']}. The case result above stands."]
    for m in g["missing_inputs"]:
        who = m["security_id"] or m["position_id"]
        lines.append(f"  Missing input (from replay of {m['test_id']}): {m['field']} for {who}; searched for "
                     f"{', '.join(m['search_terms'])}" + (f" with context {', '.join(m['context_terms'])}"
                                                           if m["context_terms"] else ""))
        if m["pages"]:
            lines.append("  Relevant guide pages (what the guide says, verbatim):")
            for h in m["pages"]:
                lines.append(f"    - {h['title']}, page {h['page']} [{h['file']}; title from {h['title_source']}]")
                lines += [f"        \"{p}\"" for p in h["passages"]]
        if m.get("withheld"):
            lines.append("  Withheld (a matching passage is on a page whose position could not be verified, so no "
                         "page number is cited):")
            lines += [f"    - {w['title']} [{w['file']}]: {w['reason']}" for w in m["withheld"]]
        if not m["pages"] and not m.get("withheld"):
            lines.append("  No guide page in this directory addresses this missing input; nothing is cited.")
        lines.append("  Next analyst action:")
        lines += [f"    {i}. {a}" for i, a in enumerate(m["next_actions"], 1)]
    return lines


def card(session: dict[str, Any]) -> str:
    """Short analyst-facing summary of every turn."""
    lines: list[str] = []
    checks = session.get("checks", {})
    for turn in session["turns"]:
        if turn["kind"] == "investigation":
            lines += _investigation_card(session, turn, checks)
            if session.get("guide_lookup") is not None:
                lines += guide_lines(session["guide_lookup"])
        else:
            lines += ["", f"Q: {turn['question']}"]
            if turn["status"] == "ACCEPTED":
                a = turn["answer"]
                lines.append(f"A: {a['answer']}")
                if a.get("impact"):
                    imp = a["impact"]
                    lines.append(f"   Impact: {imp['scope']}" + (f" (also affects {', '.join(imp['other_rules_affected'])})"
                                                               if imp["other_rules_affected"] else "")
                                 + f" [{', '.join(imp['evidence'])}]")
                lines += _retest_lines(a.get("retest", []), checks)
                for cid in sorted({i for i in a.get("evidence", []) if i in checks}
                                  | {i['check'] for i in a.get("retest", []) if i.get("check")}):
                    lines.append(f"   {_check_line(checks[cid])}")
            else:
                lines.append(f"A: (answer withheld: {turn['status'].lower()})")
                lines += [f"   - {v}" for v in turn["violations"]]
    return "\n".join(lines)


def _investigation_card(session: dict[str, Any], turn: dict[str, Any], checks: dict[str, Any]) -> list[str]:
    rule = session.get("rule_id") or "?"
    decision = effective_decision(turn)
    if turn["status"] != "ACCEPTED":
        lines = [f"{rule}: {decision} - no validated recommendation ({turn['status'].lower()})"]
        if session.get("policy_date") is not None:
            lines += _policy_date_lines(session)
        if turn.get("model_error"):
            lines.append(f"  Model: {turn['model_error']}" + (f" [{turn['diagnostics']}]" if turn.get("diagnostics") else ""))
        lines.append("  The model's answer was not accepted:")
        lines += [f"  - {v}" for v in turn["violations"]]
        ran = [c["check_id"] for c in turn["tool_calls"] if c.get("check_id") in checks]
        if ran:
            lines.append("  Local replays run during the investigation (simplified evaluator, fictional inputs; shown "
                         "for information only, they validate no decision):")
            lines += [f"    {_check_line(checks[c])}" for c in ran]
        return lines
    a, v = turn["answer"], turn["verified"]
    tag = {"PROPOSE_CHANGE": "proposed only, not applied; validate in the target engine before use",
           "HOLD": "no configuration change; resolve the missing fact first",
           "LEAVE_AS_IS": "no configuration change; the result is expected"}[decision]
    lines = [f"{rule}: {decision} ({tag})"] + _policy_date_lines(session) + [f"Issue: {a['issue']}", "Why:"]
    lines += [f"  - {c['text']} [{', '.join(c['evidence'])}]" for c in a["why"]]
    if a["proposed_changes"]:
        lines.append("Change (fictional Rule Lab configuration schema, not platform syntax):")
        lines += [f"  {c['field']}: {_n(c['from'])} -> {_n(c['to'])}" for c in a["proposed_changes"]]
        keep = {k: x for k, x in v.get("preserved", {}).items() if k not in ("status", "version")}
        lines.append("  Unchanged: " + ", ".join(f"{k} {_n(x) if not isinstance(x, list) else ','.join(x)}"
                                                for k, x in keep.items()))
    if a["missing_facts"]:
        lines.append("Missing / next lookup:")
        lines += [f"  - {m['fact']} -> {m['lookup']}" for m in a["missing_facts"]]
    lines.append("Retest:")
    lines += _retest_lines(a["retest"], checks)
    cited = sorted({i for c in a["why"] for i in c["evidence"] if i in checks}
                   | {i["check"] for i in a["retest"] if i.get("check")}, key=lambda x: int(x[3:]))
    if cited:
        lines.append("Checks executed (simplified local evaluator; not target-engine results):")
        lines += [f"  {_check_line(checks[c])}" for c in cited]
    lines.append(f"Validation: accepted; {len(turn['tool_calls'])} tool calls; "
                 f"{'one correction round' if turn['repair_requested'] else 'no correction needed'}.")
    return lines


def report(session: dict[str, Any]) -> str:
    """Detailed Markdown: the card, then configuration, proof, policy checks, all checks with traces and the tool log."""
    out = [f"# Rule Lab investigation: {session.get('rule_id')}", "",
           "> SYNTHETIC: fictional data. " + session["configuration_notice"] +
           " Local checks use the repository's simplified evaluator; they are not target-engine results. "
           "Nothing was applied.", "",
           f"- Policy date: {(session.get('policy_date') or {}).get('date') or 'UNRESOLVED'} "
           f"({(session.get('policy_date') or {}).get('source') or 'no case'})",
           f"- Model adapter: {session.get('adapter')} ({session.get('model')})", "",
           "## Summary", "", "```", card(session), "```", ""]
    for turn in session["turns"]:
        out += [f"## Turn {turn['turn']}: {turn['kind'].replace('_', ' ')} ({turn['status']})", "",
                f"Question: {turn['question']}", ""]
        v = turn.get("verified") or {}
        if v.get("configuration_before"):
            after = v.get("configuration_after")
            out += ["| Field | Current |" + (" Proposed |" if after else ""), "|---|---|" + ("---|" if after else "")]
            for k, x in v["configuration_before"].items():
                out.append(f"| {k} | {_n(x)} |" + (f" {_n(after.get(k))} |" if after else ""))
            out.append("")
        for p in v.get("policy_support") or []:
            out.append(f"- Policy support for {p['field']} -> {_n(p['to'])}: "
                       f"{', '.join(p['supported_by']) or 'NONE (no effective governing policy states it)'}")
        if v.get("policy_support"):
            out.append("")
        if v.get("proof"):
            out += ["Proof of fix (independent replay by the validator):", ""]
            for p in v["proof"]:
                out.append(f"- {p['test_id']}: current {p['current']['outcome']} (recorded {p['recorded_actual']}; "
                           f"reproduced: {p['reproduces_observed']}), proposed {p['proposed']['outcome']} (expected "
                           f"{p['recorded_expected']}; achieved: {p['achieves_expected']})")
            out.append("")
        if v.get("replays"):
            out += ["Replays of the current configuration (independent, by the validator):", ""]
            out += [f"- {r['test_id']}: {r['current']['outcome']} (recorded actual {r['recorded_actual']})"
                    for r in v["replays"]]
            out.append("")
        for p in v.get("policy_consistency") or []:
            out.append(f"- Policy {p['policy']} vs {p['configuration']} configuration: agrees "
                       f"{p['agrees'] or 'nothing explicit'}; contradicts {p['contradicts'] or 'nothing'}")
        if v.get("warnings"):
            out += [f"- Warning: {w}" for w in v["warnings"]]
        if turn["violations"]:
            out += ["", "Validator violations:"] + [f"- {x}" for x in turn["violations"]]
        out += ["", "Tool calls:", ""]
        out += [f"- {c['tool']}({json.dumps(c.get('arguments', {}), sort_keys=True)})"
                + (f" -> {c['check_id']}" if c.get("check_id") else "") + (f" -> {c['impact_id']}" if c.get("impact_id") else "")
                + ("" if c["ok"] else f" ERROR {c.get('error')}") + (f" refused: {c['refused']}" if c.get("refused") else "")
                for c in turn["tool_calls"]] or ["- none"]
        out += ["", "Model answer (as returned):", "", "```json", json.dumps(turn["answer"], indent=2), "```", ""]
    out += ["## Executed checks (full trace)", ""]
    for cid, chk in session.get("checks", {}).items():
        out += [f"### {cid}", "", _check_line(chk), "", "```"] + chk["trace"] + ["```", ""]
    for iid, imp in session.get("impacts", {}).items():
        out += [f"### {iid}: {imp['target']}", "", f"- rule-local: {imp['rule_local']}; affects "
                f"{', '.join(imp['rules_affected'])}", f"- {imp['basis']}"]
        for s in imp.get("shared_definitions_left_unchanged", []):
            out.append(f"- unchanged shared definition {s['definition_id']} is also used by {', '.join(s['other_rules'])}")
        out.append("")
    if session.get("guide_lookup") is not None:
        out += ["## Guide lookup (not case evidence)", "", "```"] + guide_lines(session["guide_lookup"])[1:] + ["```", ""]
    out += ["## Identifiers returned by tools", "", ", ".join(session.get("retrieved_ids", [])), ""]
    return "\n".join(out)
