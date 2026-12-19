"""Fictional issuer-concentration demo: a long-only portfolio whose rule allows 7% per issuer while the
governing (fictional) policy caps each issuer at 5% of NAV.

EVERYTHING here is SYNTHETIC: the portfolio, issuers, securities, policy and amounts are invented. The
files are ordinary ingestion inputs (rule, calculation definitions, sources) plus a scenarios file for
``investigate --scenarios``; nothing in the engine knows about this demo.
"""

from __future__ import annotations

import json
from pathlib import Path

from .generator import SYNTHETIC_NOTICE

RULE_ID = "RULE_03070"
REVIEW_DATE = "2026-12-01"
GOVERNING_SOURCE_ID = "IPS-LARCH-4.2"

RULES = {"rules": [{
    "rule_id": RULE_ID,
    "rule_name": "Single issuer concentration - Larch long-only equity",
    "description": "Limits each issuer's combined exposure, as a percentage of NAV, in the long-only portfolio.",
    "status": "Active",
    "category": "CONCENTRATION",
    "rule_type": "LIMIT",
    "expression": "CALC_POSITION_WEIGHT_PCT_NAV <= 7",
    "calculation_field": "CALC_POSITION_WEIGHT_PCT_NAV",
    "threshold": 7,
    "threshold_unit": "percent",
    "aggregation": "SUM",
    "grouping": "ISSUER",
    "portfolios": "PF_LARCH_EQUITY",
    "last_modified": "2026-03-02",
}]}

CALCULATIONS = {"calculations": [
    {"definition_id": "CALC_POSITION_MV", "name": "Position market value",
     "description": "Market value of the position in base currency.", "expression": "FIELD_POSITION_VALUE",
     "unit": "currency", "scale": "base currency units", "dependencies": "FIELD_POSITION_VALUE"},
    {"definition_id": "CALC_POSITION_WEIGHT_PCT_NAV", "name": "Position weight (% of NAV)",
     "description": "Position market value as a percentage of portfolio net asset value.",
     "expression": "CALC_POSITION_MV / FIELD_PORTFOLIO_NAV * 100", "unit": "percent", "scale": "0-100",
     "dependencies": "CALC_POSITION_MV; FIELD_PORTFOLIO_NAV"},
]}

SOURCES = {"notes": [{
    "note_id": GOVERNING_SOURCE_ID,
    "rule_id": RULE_ID,
    "date": "2025-11-14",
    "category": "POLICY_DOC",
    "authority": "AUTHORITATIVE",
    "status": "IN_EFFECT",
    "effective_date": "2026-01-01",
    "text": ("Larch Long-Only Equity investment policy (fictional), section 4.2. No single issuer may exceed 5% of NAV, "
             "counting all securities of that issuer together. An issuer at exactly 5% of NAV is within the limit "
             "and passes; a breach occurs only above 5%."),
}]}


def _pos(pid: str, security: str, issuer: str, value: float) -> dict:
    return {"position_id": pid, "security_id": security, "FIELD_ISSUER_ID": issuer, "FIELD_ASSET_CLASS": "EQUITY",
            "FIELD_POSITION_VALUE": value}


SCENARIOS = {"scenarios": [
    {"scenario_id": "S1_ISSUER_AT_6_PCT",
     "description": "Two securities of ISS_FERN total 60,000 on a NAV of 1,000,000 (3% each, 6% combined)",
     "portfolio": {"FIELD_PORTFOLIO_NAV": 1_000_000},
     "positions": [_pos("P1", "SEC_FERN_ORD", "ISS_FERN", 30_000), _pos("P2", "SEC_FERN_PREF", "ISS_FERN", 30_000),
                   _pos("P3", "SEC_ALDER_ORD", "ISS_ALDER", 40_000)]},
    {"scenario_id": "S2_ISSUER_AT_5_PCT_BOUNDARY",
     "description": "Boundary control: ISS_FERN totals exactly 50,000 on a NAV of 1,000,000 (5% combined)",
     "portfolio": {"FIELD_PORTFOLIO_NAV": 1_000_000},
     "positions": [_pos("P1", "SEC_FERN_ORD", "ISS_FERN", 20_000), _pos("P2", "SEC_FERN_PREF", "ISS_FERN", 30_000),
                   _pos("P3", "SEC_ALDER_ORD", "ISS_ALDER", 40_000)]},
    {"scenario_id": "S3_NAV_MISSING",
     "description": "Same positions as S1, but the portfolio NAV is not supplied",
     "portfolio": {},
     "positions": [_pos("P1", "SEC_FERN_ORD", "ISS_FERN", 30_000), _pos("P2", "SEC_FERN_PREF", "ISS_FERN", 30_000),
                   _pos("P3", "SEC_ALDER_ORD", "ISS_ALDER", 40_000)]},
]}

FILES = {"rules.json": ("rule", RULES), "calculations.json": ("calculation", CALCULATIONS),
         "sources.json": ("note", SOURCES)}
DATASETS = {"rules.json": "issuer_limit_rules", "calculations.json": "issuer_limit_calculations",
            "sources.json": "issuer_limit_sources"}


def write_issuer_limit_demo(directory: Path | str) -> dict[str, Path]:
    """Write the demo inputs plus ``manifest.json`` (for ``ingest --manifest``).
    Returns {name: path} for rules, calculations, sources, scenarios and the manifest."""
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, (_, data) in FILES.items():
        path = d / name
        path.write_text(json.dumps({"_synthetic_notice": SYNTHETIC_NOTICE, **data}, indent=2) + "\n", encoding="utf-8")
        out[name] = path
    path = d / "scenarios.json"
    path.write_text(json.dumps({"_synthetic_notice": SYNTHETIC_NOTICE, **SCENARIOS}, indent=2) + "\n", encoding="utf-8")
    out["scenarios.json"] = path
    manifest = {"notice": SYNTHETIC_NOTICE, "generator": "compliance_investigator.synthetic.issuer_limit",
                "files": [{"file": name, "format": "json", "ingest": {"dataset": DATASETS[name], "record_type": rtype}}
                          for name, (rtype, _) in FILES.items()]
                + [{"file": "scenarios.json", "format": "json",
                    "contents": "synthetic scenarios for investigate --scenarios (not ingested)"}]}
    path = d / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    out["manifest.json"] = path
    return out
