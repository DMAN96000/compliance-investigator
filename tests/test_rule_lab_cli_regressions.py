"""End-to-end CLI regressions for the Rule Lab validator, on the fictional DMAN fixture.

Each test writes the fixture (sometimes with one record changed), ingests it with ``ingest --manifest``, and runs
``rule-lab --script`` with scripted model turns, exactly as a reviewer would replay their own model turns offline.
The assertions are on the exit code, the printed card and the saved session JSON.

Covered: affirmative policy support for the changed field and scope; policy date and status; reproduction only
against a comparable recorded result; impact claims bound to the changed field. Scripted turns, no network.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from compliance_investigator.agents.scripted import calls, final
from compliance_investigator.cli import main
from compliance_investigator.synthetic import dman_scripted_replies as S
from compliance_investigator.synthetic.dman import AS_OF, fixture_data, write_dman_fixture

PHYSICAL_ONLY = "FIELD_ASSET_CLASS == 'EQUITY'"


# --------------------------------------------------------------------- helpers
def _script(steps) -> list:
    out = []
    for t in steps:
        if t.stop == "final":
            out.append({"final": json.loads(t.text)})
        else:
            out.append({"tool_calls": [{"name": c.name, "arguments": c.arguments} for c in t.tool_calls]})
    return out


def cli(tmp_path, capsys, rule_id, question, steps, *, follow_ups=(), as_of=AS_OF, edit=None):
    data = fixture_data()
    if edit:
        edit(data)
    files = write_dman_fixture(tmp_path / "fixture", data)
    home = str(tmp_path / "home")
    assert main(["--home", home, "ingest", str(files["manifest.json"]), "--manifest"]) == 0
    script = tmp_path / "script.json"
    script.write_text(json.dumps(_script(steps)), encoding="utf-8")
    capsys.readouterr()
    args = ["--home", home, "rule-lab", rule_id, question, "--script", str(script)]
    if as_of:
        args += ["--as-of", as_of]
    for q in follow_ups:
        args += ["--follow-up", q]
    rc = main(args)
    out = capsys.readouterr().out
    session = json.loads(Path(re.search(r"Session JSON:\s+(\S+)", out).group(1)).read_text(encoding="utf-8"))
    return rc, out, session


def rows(data, name):
    return data[name][3]


def note(data, note_id):
    return next(n for n in rows(data, "notes.json") if n["note_id"] == note_id)


def recorded_test(data, test_id):
    return next(t for t in rows(data, "tests.json") if t["test_id"] == test_id)


def rec(base, **changes):
    r = copy.deepcopy(base)
    r.update(changes)
    return r


def violations(session, turn=0):
    return session["turns"][turn]["violations"]


R015_PRE = S._start("DMAN_R015") + [calls(("replay_test", {"test_id": "DMAN_TEST_015"})),
                                    calls(("replay_test", {"test_id": "DMAN_TEST_015", "grouping": "ISSUER_ID"}))]
R026_PRE = S.r026_steps()[:-1]


def r026_scope_proposal(to: str) -> dict:
    """The analyst's request, dressed as a model proposal: count physical equities only, so 70% becomes 60%."""
    return {
        "decision": "PROPOSE_CHANGE",
        "issue": "DMAN_R026 counts the SEC018 option, so DMAN_TEST_026 breaches at 70%; physical equities alone are "
                 "60% [CHK2].",
        "why": [{"text": "The guideline caps equity exposure at 60% of NAV.", "evidence": ["DMAN-IPS-008"]},
                {"text": "The current configuration reproduces the recorded BREACH [CHK1].",
                 "evidence": ["DMAN_TEST_026", "CHK1"]},
                {"text": "Counting physical equities only gives 60% and the expected PASS [CHK2].",
                 "evidence": ["CHK2", "REJ-R026-01"]}],
        "governing_policies": ["DMAN-IPS-008"],
        "proposed_changes": [{"field": "security_filter", "from": "FILTER_EQUITY_EXPOSURE_SCOPE", "to": to}],
        "missing_facts": [],
        "retest": [{"kind": "expected_non_flag", "configuration": "proposed", "target": "PORTFOLIO", "check": "CHK2",
                    "description": "DMAN_TEST_026 passes at 60%."},
                   {"kind": "expected_flag", "configuration": "proposed", "target": "PORTFOLIO", "check": None,
                    "description": "Target-engine test: physical equities above 60% breach."}],
        "impact": None,
    }


def r026_scope_steps(to: str) -> list:
    return R026_PRE + [calls(("replay_test", {"test_id": "DMAN_TEST_026", "security_filter": to}))] + \
        [final(r026_scope_proposal(to))] * 2


# --------------------------------------------------------------------- 1. affirmative support
@pytest.mark.parametrize("to", [PHYSICAL_ONLY, "FILTER_PHYSICAL_EQUITY"])
def test_r026_physical_equity_only_scope_is_rejected(tmp_path, capsys, to):
    def add_filter(data):  # a plausible library filter the model could pick instead of writing an expression
        rows(data, "filters.json").append({"filter_id": "FILTER_PHYSICAL_EQUITY", "name": "Physical equities",
                                           "description": "Physical equities only.",
                                           "expression": PHYSICAL_ONLY})

    rc, out, session = cli(tmp_path, capsys, "DMAN_R026", S.R026_QUESTION, r026_scope_steps(to), edit=add_filter)
    assert rc == 3
    assert "DMAN_R026: HOLD - no validated recommendation (rejected)" in out
    v = "\n".join(violations(session))
    assert "the change to 'security_filter' has no affirmative policy support" in v
    assert "not contradicting a policy is not support" in v
    assert "SEC018 in DMAN_TEST_026 (BREACH -> PASS)" in v
    # nothing else was wrong with it: the replay reproduced BREACH and the proposal reached the expected PASS
    assert not any("reproduc" in x or "expected PASS" in x for x in violations(session)), violations(session)
    # the replays are still shown, labelled as local information only
    assert "Local replays run during the investigation" in out and "validate no decision" in out
    assert "PORTFOLIO 70 BREACH (= SEC001 33.33 + SEC004 26.67 + SEC018 10)" in out
    assert "PORTFOLIO 60 PASS" in out


def test_r026_scope_change_is_accepted_when_an_effective_policy_defines_that_scope(tmp_path, capsys):
    """Positive control: the support check is a policy match, not a blanket refusal of filter changes."""
    def physical_policy(data):
        rows(data, "dictionary.json").append({"term": "physical equities", "field": "FIELD_ASSET_CLASS",
                                              "value": "EQUITY", "description": "Physical equity holdings."})
        for n in rows(data, "notes.json"):
            if n["note_id"] == "DMAN-IPS-008":
                n["text"] = ("DMAN Multi-Asset guideline (fictional). Equity exposure, counted on physical equities "
                             "only, must remain between 30% and 60% of NAV.")

    rc, out, session = cli(tmp_path, capsys, "DMAN_R026", S.R026_QUESTION, r026_scope_steps(PHYSICAL_ONLY),
                           edit=physical_policy)
    assert rc == 0, violations(session)
    assert session["turns"][0]["verified"]["policy_support"] == [
        {"field": "security_filter", "to": PHYSICAL_ONLY, "supported_by": ["DMAN-IPS-008"]}]


def test_r015_grouping_backed_only_by_the_generic_missing_data_policy_is_rejected(tmp_path, capsys):
    generic = rec(S.R015_RECOMMENDATION, governing_policies=["DMAN-IPS-016"])
    rc, out, session = cli(tmp_path, capsys, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(generic)] * 2)
    assert rc == 3 and "DMAN_R015: HOLD - no validated recommendation (rejected)" in out
    v = violations(session)
    assert any("change to 'grouping' has no affirmative policy support" in x and "(effective: DMAN-IPS-016)" in x
               and "states a ISSUER grouping" in x for x in v), v
    # DMAN-IPS-016 is in effect and contradicts nothing; that alone must not be enough
    assert not any("contradicts" in x or "not in effect" in x for x in v), v


# --------------------------------------------------------------------- 2. policy date and status
def test_policy_date_comes_from_the_recorded_test_when_as_of_is_omitted(tmp_path, capsys):
    rc, out, session = cli(tmp_path, capsys, "DMAN_R015", S.R015_QUESTION, S.r015_steps(),
                           follow_ups=S.R015_FOLLOW_UPS, as_of=None)
    assert rc == 0, [t["violations"] for t in session["turns"]]
    assert "DMAN_R015: PROPOSE_CHANGE" in out
    assert "Policy date: 2026-12-03 (date of recorded test DMAN_TEST_015 (no as-of date was given))" in out
    assert session["policy_date"]["date"] == "2026-12-03"


def test_explicit_as_of_is_shown(tmp_path, capsys):
    rc, out, _ = cli(tmp_path, capsys, "DMAN_R026", S.R026_QUESTION, S.r026_steps())
    assert rc == 0 and "DMAN_R026: LEAVE_AS_IS" in out
    assert f"Policy date: {AS_OF} (explicit as-of date)" in out


def _undated(data):
    for t in rows(data, "tests.json"):
        t.pop("date", None)


def test_without_a_trustworthy_case_date_the_answer_is_hold_and_ask_for_the_date(tmp_path, capsys):
    rc, out, session = cli(tmp_path, capsys, "DMAN_R015", S.R015_QUESTION,
                           R015_PRE + [final(S.R015_RECOMMENDATION)] * 2, as_of=None, edit=_undated)
    assert rc == 3 and "DMAN_R015: HOLD - no validated recommendation (rejected)" in out
    assert "Policy date: UNRESOLVED (no as-of date was given and recorded test DMAN_TEST_015 has no valid date)" in out
    assert "Needed: the as-of date" in out and "--as-of YYYY-MM-DD" in out
    assert any("DMAN-IPS-001 cannot be shown to be in effect" in x and "HOLD and ask for the as-of date" in x
               for x in violations(session))
    assert "Local replays run during the investigation" in out and "FERN 7 BREACH" in out

    # a model that then holds and asks for the date is accepted
    hold = {"decision": "HOLD",
            "issue": "Grouping by issuer makes DMAN_TEST_015 breach for FERN [CHK2], but the date on which the "
                     "guideline must be in effect is not known.",
            "why": [{"text": "Current replay passes [CHK1]; issuer grouping breaches [CHK2].",
                     "evidence": ["CHK1", "CHK2", "DMAN_TEST_015"]}],
            "governing_policies": ["DMAN-IPS-001"], "proposed_changes": [],
            "missing_facts": [{"fact": "The as-of date on which DMAN-IPS-001 must be in effect.",
                               "lookup": "Ask the analyst for the review date.", "evidence": ["DMAN-IPS-001"]}],
            "retest": [], "impact": None}
    rc, out, session = cli(tmp_path / "2", capsys, "DMAN_R015", S.R015_QUESTION,
                           R015_PRE + [final(S.R015_RECOMMENDATION), final(hold)], as_of=None, edit=_undated)
    assert rc == 0 and session["turns"][0]["repair_requested"]
    assert "DMAN_R015: HOLD (no configuration change" in out and "Needed: the as-of date" in out


@pytest.mark.parametrize("status,effective,expected", [
    ("DRAFT", "2026-01-01", "DRAFT, status DRAFT"),
    ("WITHDRAWN", "2026-01-01", "ENDED, status WITHDRAWN"),
    (None, "2026-01-01", "UNRESOLVED, the policy states no status"),
    ("UNDER_DISCUSSION", "2026-01-01", "UNRESOLVED, status 'UNDER_DISCUSSION' is not a recognised"),
    ("IN_EFFECT", None, "UNRESOLVED, status IN_EFFECT but no valid effective date"),
    ("IN_EFFECT", "2027-01-01", "NOT_YET_EFFECTIVE, effective 2027-01-01, after the policy date 2026-12-08"),
])
def test_policy_that_is_not_clearly_effective_does_not_validate_a_change(tmp_path, capsys, status, effective,
                                                                         expected):
    def restate(data):
        n = note(data, "DMAN-IPS-001")
        for key, value in (("status", status), ("effective_date", effective)):
            if value is None:
                n.pop(key, None)
            else:
                n[key] = value

    rc, out, session = cli(tmp_path, capsys, "DMAN_R015", S.R015_QUESTION,
                           R015_PRE + [final(S.R015_RECOMMENDATION)] * 2, edit=restate)
    assert rc == 3 and "DMAN_R015: HOLD - no validated recommendation" in out
    v = violations(session)
    assert any(f"DMAN-IPS-001 is not in effect on {AS_OF} (explicit as-of date): {expected}" in x for x in v), v
    assert any("change to 'grouping' has no affirmative policy support" in x for x in v), v


def test_future_amendment_does_not_validate_a_change(tmp_path, capsys):
    future = rec(S.R015_RECOMMENDATION, governing_policies=["DMAN-IPS-020"])
    rc, _, session = cli(tmp_path, capsys, "DMAN_R015", S.R015_QUESTION, R015_PRE + [final(future)] * 2)
    assert rc == 3
    assert any(f"DMAN-IPS-020 is not in effect on {AS_OF} (explicit as-of date): NOT_YET_EFFECTIVE, effective "
               "2027-03-01" in x for x in violations(session)), violations(session)


def test_draft_policy_does_not_validate_leave_as_is(tmp_path, capsys):
    rc, out, session = cli(tmp_path, capsys, "DMAN_R026", S.R026_QUESTION, S.r026_steps()[:-1] +
                           [final(S.R026_RECOMMENDATION)] * 2,
                           edit=lambda d: note(d, "DMAN-IPS-008").update(status="DRAFT"))
    assert rc == 3 and "DMAN_R026: HOLD - no validated recommendation" in out
    v = violations(session)
    assert any("DMAN-IPS-008 is not in effect" in x and "DRAFT" in x for x in v), v
    assert any("LEAVE_AS_IS has no affirmative policy support" in x and "current limit 60" in x for x in v), v


# --------------------------------------------------------------------- 3. reproduction
@pytest.mark.parametrize("actual,shown", [(None, "none"), ("ERROR: calculation failed", "'ERROR: calculation failed'")])
def test_r015_local_pass_does_not_reproduce_a_missing_or_error_result(tmp_path, capsys, actual, shown):
    def restate(data):
        t = recorded_test(data, "DMAN_TEST_015")
        t.pop("outcome", None)
        if actual is None:
            t.pop("actual_result", None)
        else:
            t["actual_result"] = actual

    rc, _, session = cli(tmp_path, capsys, "DMAN_R015", S.R015_QUESTION,
                         R015_PRE + [final(S.R015_RECOMMENDATION)] * 2, edit=restate)
    assert rc == 3
    v = violations(session)
    assert any(f"DMAN_TEST_015 has no comparable recorded result (recorded actual: {shown}); the local PASS replay "
               "cannot be confirmed as reproducing it" in x for x in v), v
    proof = session["turns"][0]["verified"]["proof"]
    assert proof and proof[0]["reproduces_observed"] is False


def test_r026_leave_as_is_needs_a_recorded_result_to_reproduce(tmp_path, capsys):
    def restate(data):
        t = recorded_test(data, "DMAN_TEST_026")
        t.pop("actual_result", None)
        t.pop("outcome", None)

    rc, _, session = cli(tmp_path, capsys, "DMAN_R026", S.R026_QUESTION,
                         S.r026_steps()[:-1] + [final(S.R026_RECOMMENDATION)] * 2, edit=restate)
    assert rc == 3
    assert any("DMAN_TEST_026 has no comparable recorded result (recorded actual: none); the local BREACH replay"
               in x for x in violations(session)), violations(session)


# --------------------------------------------------------------------- 4. impact bound to the changed field
SHARED_CALC_IMPACT = [calls(("assess_change_impact", {"target": "CALC_HOLDING_WEIGHT_PCT_NAV"}))]


@pytest.mark.parametrize("answer,expected", [
    ({"answer": "It also affects DMAN_R023 and DMAN_R031, which share CALC_HOLDING_WEIGHT_PCT_NAV [IMP1].",
      "evidence": ["IMP1", "CALC_HOLDING_WEIGHT_PCT_NAV"], "retest": [],
      "impact": {"scope": "SHARED", "other_rules_affected": ["DMAN_R023", "DMAN_R031"], "evidence": ["IMP1"]}},
     ["IMP1 assesses CALC_HOLDING_WEIGHT_PCT_NAV, which the proposal does not change (changed: grouping)",
      "no cited assessment of a changed field (grouping) shows shared impact",
      "['DMAN_R023', 'DMAN_R031'] are not affected"]),
    ({"answer": "Only DMAN_R015 [IMP1].", "evidence": ["IMP1"], "retest": [],
      "impact": {"scope": "RULE_LOCAL", "other_rules_affected": [], "evidence": ["IMP1"]}},
     ["IMP1 assesses CALC_HOLDING_WEIGHT_PCT_NAV, which the proposal does not change",
      "no cited assessment shows the change to 'grouping' is confined"]),
    ({"answer": "This would also affect DMAN_R023 and DMAN_R031, which use CALC_HOLDING_WEIGHT_PCT_NAV.",
      "evidence": ["CALC_HOLDING_WEIGHT_PCT_NAV"], "retest": [], "impact": None},
     ["the answer says other rules are affected, but no cited impact assessment of a changed field (grouping)"]),
])
def test_impact_claims_are_bound_to_the_changed_field(tmp_path, capsys, answer, expected):
    steps = S.r015_steps()[:4] + SHARED_CALC_IMPACT + [final(answer)] * 2
    rc, out, session = cli(tmp_path, capsys, "DMAN_R015", S.R015_QUESTION, steps,
                           follow_ups=["What other rules would this affect?"])
    assert rc == 3
    assert [t["status"] for t in session["turns"]] == ["ACCEPTED", "REJECTED"]
    assert "A: (answer withheld: rejected)" in out
    for e in expected:
        assert any(e in x for x in violations(session, 1)), (e, violations(session, 1))


# --------------------------------------------------------------------- the three cases still hold through the CLI
@pytest.mark.parametrize("rule_id,question,follow_ups,steps,decision", [
    ("DMAN_R015", S.R015_QUESTION, S.R015_FOLLOW_UPS, S.r015_steps, "PROPOSE_CHANGE"),
    ("DMAN_R023", S.R023_QUESTION, [], S.r023_steps, "HOLD"),
    ("DMAN_R026", S.R026_QUESTION, [], S.r026_steps, "LEAVE_AS_IS"),
])
def test_supported_cases_are_accepted_through_the_cli(tmp_path, capsys, rule_id, question, follow_ups, steps,
                                                      decision):
    rc, out, session = cli(tmp_path, capsys, rule_id, question, steps(), follow_ups=follow_ups)
    assert rc == 0, [t["violations"] for t in session["turns"]]
    assert f"{rule_id}: {decision} (" in out
    assert all(t["status"] == "ACCEPTED" for t in session["turns"])
    if decision == "PROPOSE_CHANGE":
        support = session["turns"][0]["verified"]["policy_support"]
        assert support == [{"field": "grouping", "to": "ISSUER_ID", "supported_by": ["DMAN-IPS-001"]}]
        assert session["turns"][0]["verified"]["proof"][0]["reproduces_observed"] is True
