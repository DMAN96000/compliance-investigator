from compliance_investigator.expressions.dependencies import unused_definitions
from compliance_investigator.expressions.parser import parse


def test_direct_and_indirect_dependencies(loaded_ws):
    d = loaded_ws.retrieval.get_rule_dependencies("RULE_01025")
    assert {e["to"] for e in d["direct"]} == {"CALC_GROSS_DERIV_EXPOSURE_PCT_NAV", "FILTER_DERIVATIVES"}
    indirect = {e["to"] for e in d["indirect"]}
    assert {"CALC_GROSS_DERIV_EXPOSURE", "FIELD_NOTIONAL", "FIELD_PORTFOLIO_NAV"} <= indirect
    assert all(not e["direct"] and e["depth"] >= 2 for e in d["indirect"])
    assert all(e["source_ref"] for e in d["direct"] + d["indirect"])


def test_missing_calculation_filter_and_reference_list(loaded_ws):
    r = loaded_ws.retrieval
    assert [e["to"] for e in r.get_rule_dependencies("RULE_01060")["missing"]] == ["CALC_LIQUIDITY_DAYS_TO_EXIT"]
    assert [e["to"] for e in r.get_rule_dependencies("RULE_01061")["missing"]] == ["FILTER_HIGH_YIELD_BONDS"]
    assert [e["to"] for e in r.get_rule_dependencies("RULE_01090")["missing"]] == ["REF_RESTRICTED_ISSUERS"]


def test_circular_reference_detected_without_looping(loaded_ws):
    d = loaded_ws.retrieval.get_rule_dependencies("RULE_01105")
    assert d["cycles"] == [["CALC_ADJ_NAV", "CALC_NAV_ADJUSTMENT", "CALC_ADJ_NAV"]]


def test_exact_identifier_matching(loaded_ws):
    r = loaded_ws.retrieval
    # a prefix of real identifiers is not itself a definition and matches no rule
    assert r.find_rules_using_definition("CALC_POSITION_WEIGHT_PCT")["total"] == 0
    users = r.find_rules_using_definition("CALC_GROSS_DERIV_EXPOSURE", 50)
    assert users["total"] > 0
    assert any(not u["direct"] and u["via"] == "CALC_GROSS_DERIV_EXPOSURE_PCT_NAV" for u in users["rules"])
    bounded = r.find_rules_using_definition("FIELD_PORTFOLIO_NAV", 3)
    assert len(bounded["rules"]) == 3 and bounded["truncated"]


def test_unknown_syntax_reported_not_guessed(loaded_ws):
    r = loaded_ws.retrieval
    assert r.get_definition_dependencies("CALC_POSITION_MV_30D_AVG")["unsupported_syntax"][0]["message"] == \
        "unknown function 'ROLLING_AVG'"
    assert "'='" in r.get_definition_dependencies("FILTER_LISTED_EQUITY_LEGACY")["unsupported_syntax"][0]["message"]
    assert not r.get_definition("CALC_POSITION_MV_30D_AVG")["expression_supported"]


def test_unused_definitions(loaded_ws):
    unused = unused_definitions(loaded_ws.store, loaded_ws.retrieval.index)
    assert "CALC_LEGACY_EXPOSURE" in unused["calculations"]
    assert "FILTER_UTILITIES_EQUITY" in unused["filters"]
    assert "CALC_GROSS_DERIV_EXPOSURE_PCT_NAV" not in unused["calculations"]


def test_parser_references_and_unsupported_tokens():
    ok = parse("FIELD_ASSET_CLASS == 'EQUITY' AND (FIELD_REGION == 'NA' OR FIELD_COUNTRY IN REF_COUNTRIES)")
    assert ok.supported
    assert set(ok.ids()) == {"FIELD_ASSET_CLASS", "FIELD_REGION", "FIELD_COUNTRY", "REF_COUNTRIES"}
    assert not parse("FIELD_ASSET_CLASS = 'EQUITY'").supported  # legacy single '=' is reported, not guessed
    bad = parse("CALC_X + EVAL('1')")
    assert not bad.supported and bad.issues
    # identifiers are matched whole, not by substring
    assert "CALC_A" not in parse("CALC_AB * 2").ids()
