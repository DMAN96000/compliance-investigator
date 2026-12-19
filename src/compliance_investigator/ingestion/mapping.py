"""Source-to-normalized field mapping.

Mapping precedence for each table:

1. An explicit mapping from a mapping configuration file (JSON).
2. Automatic mapping, but only for *unambiguous exact synonym* matches after
   header normalization (case, spaces and punctuation ignored).

Ambiguous situations are never resolved silently:

* two source columns matching the same normalized field  -> ``review_required``
* a source column that only resembles a field name        -> ``suggestions``
  (reported, not applied)

Unmapped source columns are preserved on each record in ``extra``.
"""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

# normalized field -> accepted header synonyms (already in normalized form)
FIELD_SYNONYMS: dict[str, dict[str, list[str]]] = {
    "rule": {
        "rule_id": ["rule_id", "ruleid", "rule_identifier", "rule_code", "rule_ref"],
        "name": ["rule_name", "name", "title", "rule_title"],
        "description": ["description", "rule_description", "rule_text", "requirement", "requirement_text"],
        "status": ["status", "workflow_state", "workflow_status", "rule_status", "state"],
        "category": ["category", "rule_category"],
        "rule_type": ["rule_type", "type", "restriction_type"],
        "expression": ["expression", "rule_expression", "logic", "rule_logic"],
        "security_filter": ["security_filter", "filter", "filter_id", "security_selection", "scope_filter"],
        "calculation_field": ["calculation_field", "calculation", "calc_field", "calculation_id", "measure"],
        "threshold": ["threshold", "limit", "limit_value", "threshold_value"],
        "threshold_unit": ["threshold_unit", "unit", "limit_unit"],
        "threshold_operator": ["threshold_operator", "operator", "comparison_operator", "trigger_operator"],
        "currency": ["currency", "threshold_currency", "ccy"],
        "aggregation": ["aggregation", "aggregation_method", "aggregate"],
        "grouping": ["grouping", "group_by", "grouping_level"],
        "portfolios": ["portfolios", "portfolio_assignments", "portfolio_codes", "assigned_portfolios"],
        "last_modified": ["last_modified", "last_modified_at", "modified", "updated_at", "last_updated"],
        "version": ["version", "rule_version", "config_version", "configuration_version"],
    },
    "note": {
        "note_id": ["note_id", "noteid", "comment_id"],
        "rule_id": ["rule_id", "ruleid", "rule_ref"],
        "author": ["author", "author_label", "analyst", "written_by"],
        "timestamp": ["timestamp", "created_at", "date", "note_date"],
        "text": ["text", "note", "note_text", "comment", "body"],
        "category": ["category", "note_category", "note_type"],
        "authority": ["authority", "source_authority", "authority_level"],
        "source_status": ["source_status", "document_status", "status", "note_status"],
        "effective_date": ["effective_date", "effective_from", "in_force_from"],
    },
    "calculation": {
        "definition_id": ["definition_id", "calc_id", "calculation_id", "calculation_field", "field_id"],
        "name": ["name", "calc_name", "definition_name"],
        "description": ["description", "calc_description"],
        "expression": ["expression", "formula", "calc_expression"],
        "data_type": ["data_type", "datatype", "type"],
        "unit": ["unit", "units", "output_unit"],
        "scale": ["scale", "scaling"],
        "declared_dependencies": ["dependencies", "depends_on", "declared_dependencies", "inputs"],
    },
    "filter": {
        "filter_id": ["filter_id", "filterid", "filter_code"],
        "name": ["name", "filter_name"],
        "description": ["description", "filter_description"],
        "expression": ["expression", "filter_expression", "criteria"],
        "declared_references": ["referenced_definitions", "references", "declared_references"],
    },
    "test_result": {
        "test_id": ["test_id", "testid", "test_case_id"],
        "rule_id": ["rule_id", "ruleid"],
        "scenario": ["scenario", "test_scenario", "test_description"],
        "expected_result": ["expected_result", "expected"],
        "actual_result": ["actual_result", "actual"],
        "outcome": ["outcome", "result", "test_outcome", "pass_fail"],
        "timestamp": ["timestamp", "tested_at", "test_date", "date"],
        "scenario_inputs": ["scenario_inputs", "inputs", "test_inputs"],
        "validity": ["validity", "test_status", "test_validity", "applicability", "record_status"],
        "superseded_by": ["superseded_by", "replaced_by"],
        "supersedes": ["supersedes", "replaces"],
        "rule_version": ["rule_version", "tested_version", "tested_rule_version", "config_version", "version_tested"],
        "portfolio": ["portfolio", "portfolio_code", "tested_portfolio"],
    },
    "reference_entry": {
        "list_id": ["list_id", "reference_list", "list_name"],
        "value": ["value", "member", "code"],
        "description": ["description", "member_description"],
    },
    "dictionary_term": {
        "term": ["term", "business_term", "phrase"],
        "field": ["field", "field_id", "field_name"],
        "value": ["value", "field_value"],
        "description": ["description", "definition"],
    },
}

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "rule": ("rule_id",),
    "note": ("note_id", "text"),
    "calculation": ("definition_id",),
    "filter": ("filter_id",),
    "test_result": ("test_id",),
    "reference_entry": ("list_id", "value"),
    "dictionary_term": ("term", "field"),
}

# Fields that carry important meaning; reported if no source column maps to them.
IMPORTANT_FIELDS: dict[str, tuple[str, ...]] = {
    "rule": ("description", "expression", "calculation_field", "threshold", "threshold_unit", "status"),
    "calculation": ("expression", "unit"),
    "filter": ("expression",),
    "test_result": ("rule_id", "outcome"),
    "note": ("rule_id",),
}

TABLE_NAME_HINTS: dict[str, list[str]] = {
    "rule": ["rules", "rule", "compliance_rules", "rule_export", "rules_export"],
    "note": ["notes", "rule_notes", "comments", "history", "historical_notes"],
    "calculation": ["calculations", "calculation_definitions", "calcs", "calc_definitions", "definitions"],
    "filter": ["filters", "reusable_filters", "security_filters"],
    "test_result": ["tests", "test_results", "testing", "test_log"],
    "reference_entry": ["reference_data", "reference_lists", "references"],
    "dictionary_term": ["data_dictionary", "dictionary", "glossary"],
}


def normalize_header(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(header).strip().lower()).strip("_")


class MappingExplanation(BaseModel):
    record_type: Optional[str]
    mapped: dict[str, str] = Field(default_factory=dict)  # normalized field -> source header
    mapping_origin: dict[str, str] = Field(default_factory=dict)  # field -> explicit|auto_exact_synonym
    unmapped_source_columns: list[str] = Field(default_factory=list)
    missing_required: list[str] = Field(default_factory=list)
    missing_important: list[str] = Field(default_factory=list)
    review_required: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    record_type_origin: Optional[str] = None


class TableMapping(BaseModel):
    record_type: str
    fields: dict[str, str] = Field(default_factory=dict)


class MappingConfig(BaseModel):
    """Reusable explicit mapping for one source dataset.

    ``tables`` is keyed by worksheet / table name; the key ``"*"`` applies to any
    table not listed explicitly.
    """

    description: Optional[str] = None
    tables: dict[str, TableMapping] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "MappingConfig":
        return cls.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def for_table(self, table_name: str) -> Optional[TableMapping]:
        if table_name in self.tables:
            return self.tables[table_name]
        for key, tm in self.tables.items():
            if key.lower() == table_name.lower():
                return tm
        return self.tables.get("*")


def detect_record_type(table_name: str, headers: list[str]) -> tuple[Optional[str], str]:
    """Guess the record type of a table. Returns (record_type or None, reason)."""
    tname = normalize_header(table_name)
    for rtype, hints in TABLE_NAME_HINTS.items():
        if tname in hints:
            return rtype, f"table name '{table_name}' matches {rtype}"
    norm = {normalize_header(h) for h in headers}
    scores = []
    for rtype, fields in FIELD_SYNONYMS.items():
        id_field = REQUIRED_FIELDS[rtype][0]
        if not norm.intersection(fields[id_field]):
            continue
        score = sum(1 for syns in fields.values() if norm.intersection(syns))
        scores.append((score, rtype))
    scores.sort(reverse=True)
    if not scores:
        return None, "no record type has its identifier column in this table"
    if len(scores) > 1 and scores[0][0] == scores[1][0]:
        return None, f"ambiguous record type between {scores[0][1]} and {scores[1][1]}"
    return scores[0][1], f"columns best match {scores[0][1]} ({scores[0][0]} fields)"


def build_mapping(
    headers: list[str],
    record_type: str,
    explicit: Optional[dict[str, str]] = None,
) -> MappingExplanation:
    if record_type not in FIELD_SYNONYMS:
        raise ValueError(f"unknown record type {record_type!r}")
    synonyms = FIELD_SYNONYMS[record_type]
    expl = MappingExplanation(record_type=record_type)
    used_sources: set[str] = set()

    if explicit:
        header_set = set(headers)
        for norm_field, src in explicit.items():
            if norm_field not in synonyms:
                expl.review_required.append(f"explicit mapping targets unknown field '{norm_field}'")
                continue
            if src not in header_set:
                expl.review_required.append(f"explicit mapping for '{norm_field}' names missing column '{src}'")
                continue
            expl.mapped[norm_field] = src
            expl.mapping_origin[norm_field] = "explicit"
            used_sources.add(src)

    norm_to_src: dict[str, list[str]] = {}
    for h in headers:
        norm_to_src.setdefault(normalize_header(h), []).append(h)

    for norm_field, syns in synonyms.items():
        if norm_field in expl.mapped:
            continue
        matches = [h for s in syns for h in norm_to_src.get(s, []) if h not in used_sources]
        matches = list(dict.fromkeys(matches))
        if len(matches) == 1:
            expl.mapped[norm_field] = matches[0]
            expl.mapping_origin[norm_field] = "auto_exact_synonym"
            used_sources.add(matches[0])
        elif len(matches) > 1:
            expl.review_required.append(
                f"field '{norm_field}' matches several columns {matches}; not mapped until resolved explicitly"
            )

    for h in headers:
        if h in used_sources:
            continue
        expl.unmapped_source_columns.append(h)
        nh = normalize_header(h)
        unmapped_fields = [f for f in synonyms if f not in expl.mapped]
        candidates = {s: f for f in unmapped_fields for s in synonyms[f]}
        close = difflib.get_close_matches(nh, list(candidates), n=1, cutoff=0.75)
        if close:
            expl.suggestions.append(
                f"column '{h}' resembles field '{candidates[close[0]]}' (not applied; add an explicit mapping to use it)"
            )

    expl.missing_required = [f for f in REQUIRED_FIELDS[record_type] if f not in expl.mapped]
    expl.missing_important = [f for f in IMPORTANT_FIELDS.get(record_type, ()) if f not in expl.mapped]
    return expl
