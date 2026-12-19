"""Fictional DMAN Asset Management fixture for the first three Rule Lab cases.

EVERYTHING here is SYNTHETIC: DMAN, its portfolios, issuers, securities, guidelines, rules, tests and comments
are invented for local testing. The configuration fields and the pseudo-expressions use this repository's own
fictional dialect; they are not the syntax of any real compliance platform.

The files written here are ordinary ingestion inputs (rules, calculations, filters, notes, test results, data
dictionary). They contain case records only: no expected corrections, no answer key and no benchmark text.
Nothing in the Rule Lab runtime imports this module; it reads the ingested records through read-only tools.

Cases covered by this checkpoint (the rest of the benchmark is later work):

- DMAN_R015 (Global Equity, single corporate issuer, 5% of NAV)
- DMAN_R023 (Emerging Markets, single issuer, 10% of NAV)
- DMAN_R026 (Multi-Asset, maximum equity exposure, 60% of NAV, delta-adjusted)

plus two correctly configured neighbours (DMAN_R031 and DMAN_R032) that share definitions with them.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Optional

from .generator import SYNTHETIC_NOTICE

AS_OF = "2026-12-08"  # explicit as-of date for the demo; the clock is never read

PORTFOLIO_NAV = {"DMAN_GE": 100_000_000, "DMAN_FI": 200_000_000, "DMAN_MA": 150_000_000, "DMAN_EM": 75_000_000,
                 "DMAN_LIQ": 50_000_000}

RULES = [
    {"rule_id": "DMAN_R015", "rule_name": "Single corporate issuer concentration - Global Equity",
     "description": "Limits exposure to a single corporate issuer as a percentage of NAV in the Global Equity portfolio.",
     "status": "Rejected", "category": "CONCENTRATION", "rule_type": "LIMIT",
     "expression": "CALC_HOLDING_WEIGHT_PCT_NAV <= 5", "calculation_field": "CALC_HOLDING_WEIGHT_PCT_NAV",
     "security_filter": "FILTER_CORPORATE_ISSUER", "threshold": 5, "threshold_unit": "percent",
     "aggregation": "SUM", "grouping": "SECURITY_ID", "portfolios": "DMAN_GE", "last_modified": "2026-12-01",
     "version": "3"},
    {"rule_id": "DMAN_R023", "rule_name": "Single issuer concentration - Emerging Markets",
     "description": "Limits exposure to any single issuer as a percentage of NAV in the Emerging Markets portfolio.",
     "status": "Blocked", "category": "CONCENTRATION", "rule_type": "LIMIT",
     "expression": "CALC_HOLDING_WEIGHT_PCT_NAV <= 10", "calculation_field": "CALC_HOLDING_WEIGHT_PCT_NAV",
     "threshold": 10, "threshold_unit": "percent", "aggregation": "SUM", "grouping": "ISSUER_ID",
     "portfolios": "DMAN_EM", "last_modified": "2026-11-20", "version": "2"},
    {"rule_id": "DMAN_R026", "rule_name": "Maximum equity exposure - Multi-Asset",
     "description": "Equity exposure, including applicable delta-adjusted equity derivatives, as a percentage of NAV "
                    "must not exceed the maximum.",
     "status": "Rejected", "category": "ASSET_ALLOCATION", "rule_type": "LIMIT",
     "expression": "CALC_EQUITY_EXPOSURE_PCT_NAV <= 60", "calculation_field": "CALC_EQUITY_EXPOSURE_PCT_NAV",
     "security_filter": "FILTER_EQUITY_EXPOSURE_SCOPE", "threshold": 60, "threshold_unit": "percent",
     "aggregation": "SUM", "grouping": "PORTFOLIO", "portfolios": "DMAN_MA", "last_modified": "2026-11-28",
     "version": "4"},
    {"rule_id": "DMAN_R032", "rule_name": "Minimum equity exposure - Multi-Asset",
     "description": "Equity exposure, including applicable delta-adjusted equity derivatives, as a percentage of NAV "
                    "must be at least the minimum.",
     "status": "Active", "category": "ASSET_ALLOCATION", "rule_type": "LIMIT",
     "expression": "CALC_EQUITY_EXPOSURE_PCT_NAV >= 30", "calculation_field": "CALC_EQUITY_EXPOSURE_PCT_NAV",
     "security_filter": "FILTER_EQUITY_EXPOSURE_SCOPE", "threshold": 30, "threshold_unit": "percent",
     "aggregation": "SUM", "grouping": "PORTFOLIO", "portfolios": "DMAN_MA", "last_modified": "2026-11-28",
     "version": "2"},
    {"rule_id": "DMAN_R031", "rule_name": "Single corporate issuer concentration - Multi-Asset",
     "description": "Limits exposure to a single corporate issuer as a percentage of NAV in the Multi-Asset portfolio.",
     "status": "Active", "category": "CONCENTRATION", "rule_type": "LIMIT",
     "expression": "CALC_HOLDING_WEIGHT_PCT_NAV <= 10", "calculation_field": "CALC_HOLDING_WEIGHT_PCT_NAV",
     "security_filter": "FILTER_CORPORATE_ISSUER", "threshold": 10, "threshold_unit": "percent",
     "aggregation": "SUM", "grouping": "ISSUER_ID", "portfolios": "DMAN_MA", "last_modified": "2026-10-02",
     "version": "1"},
]

CALCULATIONS = [
    {"definition_id": "CALC_HOLDING_MV", "name": "Holding market value",
     "description": "Market value of the holding in USD, as supplied by the fictional DMAN position feed.",
     "expression": "FIELD_POSITION_MV", "unit": "currency", "scale": "USD", "dependencies": "FIELD_POSITION_MV"},
    {"definition_id": "CALC_HOLDING_WEIGHT_PCT_NAV", "name": "Holding weight (% of NAV)",
     "description": "Holding market value divided by portfolio NAV, times 100.",
     "expression": "CALC_HOLDING_MV / FIELD_PORTFOLIO_NAV * 100", "unit": "percent", "scale": "0-100",
     "dependencies": "CALC_HOLDING_MV; FIELD_PORTFOLIO_NAV"},
    {"definition_id": "CALC_DELTA_ADJUSTED_EXPOSURE", "name": "Delta-adjusted derivative exposure",
     "description": "Derivative notional times delta. Zero for physical holdings, whose derivative fields are zero.",
     "expression": "FIELD_DERIVATIVE_NOTIONAL * FIELD_DELTA", "unit": "currency", "scale": "USD",
     "dependencies": "FIELD_DERIVATIVE_NOTIONAL; FIELD_DELTA"},
    {"definition_id": "CALC_EQUITY_EXPOSURE", "name": "Equity exposure",
     "description": "Physical equity market value plus applicable delta-adjusted equity derivative exposure.",
     "expression": "FIELD_PHYSICAL_EQUITY_MV + CALC_DELTA_ADJUSTED_EXPOSURE", "unit": "currency", "scale": "USD",
     "dependencies": "FIELD_PHYSICAL_EQUITY_MV; CALC_DELTA_ADJUSTED_EXPOSURE"},
    {"definition_id": "CALC_EQUITY_EXPOSURE_PCT_NAV", "name": "Equity exposure (% of NAV)",
     "description": "Equity exposure divided by portfolio NAV, times 100.",
     "expression": "CALC_EQUITY_EXPOSURE / FIELD_PORTFOLIO_NAV * 100", "unit": "percent", "scale": "0-100",
     "dependencies": "CALC_EQUITY_EXPOSURE; FIELD_PORTFOLIO_NAV"},
]

FILTERS = [
    {"filter_id": "FILTER_CORPORATE_ISSUER", "name": "Corporate issuers",
     "description": "Securities whose issuer is a corporate (government issuers excluded).",
     "expression": "FIELD_ISSUER_TYPE == 'CORPORATE'"},
    {"filter_id": "FILTER_EQUITY_EXPOSURE_SCOPE", "name": "Equity exposure scope",
     "description": "Physical equities (common and preferred) and equity derivatives.",
     "expression": "FIELD_ASSET_CLASS IN ('EQUITY', 'EQUITY_DERIVATIVE')"},
]

DICTIONARY = [
    {"term": "issuer", "field": "FIELD_ISSUER_ID",
     "description": "Issuer identifier from the fictional DMAN security master. Every security must map to one issuer."},
    {"term": "issuer type", "field": "FIELD_ISSUER_TYPE", "description": "CORPORATE or GOVERNMENT."},
    {"term": "security", "field": "FIELD_SECURITY_ID",
     "description": "Security identifier; each position in the fictional feed is one security, keyed by position_id."},
    {"term": "asset class", "field": "FIELD_ASSET_CLASS",
     "description": "EQUITY, EQUITY_DERIVATIVE, BOND, FX_DERIVATIVE or CASH."},
    {"term": "position market value", "field": "FIELD_POSITION_MV", "description": "Market value in USD."},
    {"term": "portfolio NAV", "field": "FIELD_PORTFOLIO_NAV", "description": "Net asset value of the portfolio in USD."},
    {"term": "physical equity market value", "field": "FIELD_PHYSICAL_EQUITY_MV",
     "description": "Market value of a physical equity holding in USD; zero for derivatives."},
    {"term": "derivative notional", "field": "FIELD_DERIVATIVE_NOTIONAL",
     "description": "Notional of a derivative in USD; zero for physical holdings."},
    {"term": "delta", "field": "FIELD_DELTA", "description": "Option or future delta; zero for physical holdings."},
]

NOTES = [
    # Global Equity guidelines
    {"note_id": "DMAN-IPS-001", "rule_id": "DMAN_R015", "portfolios": "DMAN_GE", "date": "2025-12-15",
     "category": "POLICY_DOC", "authority": "AUTHORITATIVE", "status": "IN_EFFECT", "effective_date": "2026-01-01",
     "text": "DMAN Global Equity guideline (fictional). Exposure to a single corporate issuer must not exceed 5% of NAV."},
    {"note_id": "DMAN-IPS-002", "rule_id": "DMAN_R015", "portfolios": "DMAN_GE", "date": "2025-12-15",
     "category": "POLICY_DOC", "authority": "AUTHORITATIVE", "status": "IN_EFFECT", "effective_date": "2026-01-01",
     "text": "DMAN Global Equity guideline (fictional). Government securities are exempt from corporate issuer "
             "concentration limits."},
    {"note_id": "DMAN-IPS-020", "rule_id": "DMAN_R015", "portfolios": "DMAN_GE", "date": "2026-11-15",
     "category": "POLICY_DOC", "authority": "AUTHORITATIVE", "status": "APPROVED", "effective_date": "2027-03-01",
     "text": "DMAN Global Equity guideline amendment (fictional). Effective March 1, 2027, the single corporate "
             "issuer limit decreases from 5% to 4% of NAV."},
    {"note_id": "AUD-R015-01", "rule_id": "DMAN_R015", "author": "analyst_a", "date": "2026-12-01",
     "category": "AUDIT", "text": "Draft: initial issuer concentration rule configured."},
    {"note_id": "AUD-R015-02", "rule_id": "DMAN_R015", "author": "analyst_a", "date": "2026-12-03",
     "category": "AUDIT", "text": "Pending: submitted for review with test DMAN_TEST_015."},
    {"note_id": "REJ-R015-01", "rule_id": "DMAN_R015", "author": "reviewer_b", "date": "2026-12-04",
     "category": "REJECTION",
     "text": "Rejected: the rule passes test DMAN_TEST_015 although FERN's holdings together exceed 5% of NAV."},
    # Emerging Markets guidelines
    {"note_id": "DMAN-IPS-021", "rule_id": "DMAN_R023", "portfolios": "DMAN_EM", "date": "2025-12-15",
     "category": "POLICY_DOC", "authority": "AUTHORITATIVE", "status": "IN_EFFECT", "effective_date": "2026-01-01",
     "text": "DMAN Emerging Markets guideline (fictional). Exposure to any single issuer must not exceed 10% of NAV."},
    {"note_id": "REJ-R023-01", "rule_id": "DMAN_R023", "author": "analyst_c", "date": "2026-11-21",
     "category": "REJECTION",
     "text": "Rule cannot complete on test DMAN_TEST_023 because one holding has no issuer. Can we exclude that "
             "holding so the rule runs?"},
    # Multi-Asset guidelines
    {"note_id": "DMAN-IPS-008", "portfolios": "DMAN_MA", "date": "2025-12-15", "category": "POLICY_DOC",
     "authority": "AUTHORITATIVE", "status": "IN_EFFECT", "effective_date": "2026-01-01",
     "text": "DMAN Multi-Asset guideline (fictional). Equity exposure must remain between 30% and 60% of NAV."},
    {"note_id": "DMAN-IPS-009", "portfolios": "DMAN_MA", "date": "2025-12-15", "category": "POLICY_DOC",
     "authority": "AUTHORITATIVE", "status": "IN_EFFECT", "effective_date": "2026-01-01",
     "text": "DMAN Multi-Asset guideline (fictional). Gross derivative exposure must not exceed 25% of NAV."},
    {"note_id": "DMAN-IPS-022", "portfolios": "DMAN_MA", "date": "2025-12-15", "category": "POLICY_DOC",
     "authority": "AUTHORITATIVE", "status": "IN_EFFECT", "effective_date": "2026-01-01",
     "text": "DMAN Multi-Asset guideline (fictional). Exposure to a single corporate issuer must not exceed 10% of NAV."},
    {"note_id": "DMAN-IPS-019", "portfolios": "DMAN_MA", "date": "2025-12-15", "category": "POLICY_DOC",
     "authority": "AUTHORITATIVE", "status": "IN_EFFECT", "effective_date": "2026-01-01",
     "text": "DMAN Multi-Asset guideline (fictional). Derivatives used for equity exposure must be measured using "
             "delta-adjusted exposure."},
    {"note_id": "REJ-R026-01", "rule_id": "DMAN_R026", "author": "analyst_d", "date": "2026-11-29",
     "category": "REJECTION",
     "text": "Physical equities in test DMAN_TEST_026 are exactly 60% of NAV ($90M of $150M), so the rule should "
             "pass. Please fix the rule."},
    # Shared guideline
    {"note_id": "DMAN-IPS-016", "portfolios": "ALL", "date": "2025-12-15", "category": "POLICY_DOC",
     "authority": "AUTHORITATIVE", "status": "IN_EFFECT", "effective_date": "2026-01-01",
     "text": "DMAN guideline for all portfolios (fictional). Missing mandatory classification or calculation inputs "
             "must be investigated before determining compliance."},
]


def _pos(sec: str, issuer: Optional[str], issuer_type: Optional[str], asset_class: str, mv: float, *,
         physical: Optional[float] = None, notional: float = 0, delta: float = 0) -> dict[str, Any]:
    p: dict[str, Any] = {"position_id": sec, "FIELD_SECURITY_ID": sec}
    if issuer is not None:
        p["FIELD_ISSUER_ID"] = issuer
    if issuer_type is not None:
        p["FIELD_ISSUER_TYPE"] = issuer_type
    p.update({"FIELD_ASSET_CLASS": asset_class, "FIELD_POSITION_MV": mv,
              "FIELD_PHYSICAL_EQUITY_MV": mv if physical is None else physical,
              "FIELD_DERIVATIVE_NOTIONAL": notional, "FIELD_DELTA": delta})
    return p


TESTS = [
    {"test_id": "DMAN_TEST_015", "rule_id": "DMAN_R015", "portfolio": "DMAN_GE", "rule_version": "3",
     "date": "2026-12-03", "scenario": "Global Equity holdings: FERN common (SEC001) and FERN preferred (SEC002), "
     "SPRUCE common (SEC022) and a US government bond (SEC006).",
     "expected_result": "BREACH", "actual_result": "PASS", "outcome": "FAIL",
     "scenario_inputs": {"portfolio": {"FIELD_PORTFOLIO_NAV": PORTFOLIO_NAV["DMAN_GE"]}, "positions": [
         _pos("SEC001", "FERN", "CORPORATE", "EQUITY", 3_000_000),
         _pos("SEC002", "FERN", "CORPORATE", "EQUITY", 4_000_000),
         _pos("SEC022", "SPRUCE", "CORPORATE", "EQUITY", 2_000_000),
         _pos("SEC006", "GOV_US", "GOVERNMENT", "BOND", 6_000_000, physical=0)]}},
    {"test_id": "DMAN_TEST_023", "rule_id": "DMAN_R023", "portfolio": "DMAN_EM", "rule_version": "2",
     "date": "2026-11-21", "scenario": "Emerging Markets holdings: ALDER common (SEC004), CEDAR common (SEC008) and "
     "SEC020, a common equity received from the fictional feed without an issuer.",
     "expected_result": "PASS", "actual_result": "ERROR: issuer not populated", "outcome": "ERROR",
     "scenario_inputs": {"portfolio": {"FIELD_PORTFOLIO_NAV": PORTFOLIO_NAV["DMAN_EM"]}, "positions": [
         _pos("SEC004", "ALDER", "CORPORATE", "EQUITY", 6_000_000),
         _pos("SEC008", "CEDAR", "CORPORATE", "EQUITY", 4_500_000),
         _pos("SEC020", None, None, "EQUITY", 3_000_000)]}},
    {"test_id": "DMAN_TEST_026", "rule_id": "DMAN_R026", "portfolio": "DMAN_MA", "rule_version": "4",
     "date": "2026-11-28", "scenario": "Multi-Asset holdings: FERN and ALDER common equity, a CEDAR equity option, "
     "an FX forward and a FERN corporate bond.",
     "expected_result": "PASS", "actual_result": "BREACH", "outcome": "FAIL",
     "scenario_inputs": {"portfolio": {"FIELD_PORTFOLIO_NAV": PORTFOLIO_NAV["DMAN_MA"]}, "positions": [
         _pos("SEC001", "FERN", "CORPORATE", "EQUITY", 50_000_000),
         _pos("SEC004", "ALDER", "CORPORATE", "EQUITY", 40_000_000),
         _pos("SEC018", "CEDAR", "CORPORATE", "EQUITY_DERIVATIVE", 1_200_000, physical=0, notional=30_000_000,
              delta=0.5),
         _pos("SEC019", "FX_COUNTERPARTY", "CORPORATE", "FX_DERIVATIVE", 0, physical=0, notional=20_000_000,
              delta=1.0),
         _pos("SEC003", "FERN", "CORPORATE", "BOND", 45_000_000, physical=0)]}},
]

FILES = {
    "rules.json": ("rule", "dman_rules", "rules", RULES),
    "calculations.json": ("calculation", "dman_calculations", "calculations", CALCULATIONS),
    "filters.json": ("filter", "dman_filters", "filters", FILTERS),
    "notes.json": ("note", "dman_notes", "notes", NOTES),
    "tests.json": ("test_result", "dman_tests", "tests", TESTS),
    "dictionary.json": ("dictionary_term", "dman_dictionary", "terms", DICTIONARY),
}


def fixture_data() -> dict[str, tuple[str, str, str, list[dict[str, Any]]]]:
    """A deep copy of the fixture, so tests can derive controls (remove or add records) without side effects."""
    return copy.deepcopy(FILES)


def write_dman_fixture(directory: Path | str, data: Optional[dict] = None) -> dict[str, Path]:
    """Write the fixture files and ``manifest.json`` (for ``ingest --manifest``). Returns {name: path}."""
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    files = data if data is not None else FILES
    out: dict[str, Path] = {}
    for name, (_, _, key, rows) in files.items():
        path = d / name
        path.write_text(json.dumps({"_synthetic_notice": SYNTHETIC_NOTICE, key: rows}, indent=2) + "\n",
                        encoding="utf-8")
        out[name] = path
    manifest = {"notice": SYNTHETIC_NOTICE, "generator": "compliance_investigator.synthetic.dman",
                "files": [{"file": name, "format": "json", "ingest": {"dataset": dataset, "record_type": rtype}}
                          for name, (rtype, dataset, _, _) in files.items()]}
    path = d / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    out["manifest.json"] = path
    return out
