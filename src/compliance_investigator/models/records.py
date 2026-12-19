"""Normalized domain records.

Every record carries a :class:`SourceRef` that identifies exactly where it came
from (dataset, file, worksheet/row or line range or JSON path, ingestion time).
Optional fields stay ``None`` when a source does not supply them; nothing is
fabricated. Source columns that do not map to a normalized field are kept in
``extra`` so information is not silently dropped.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, ClassVar, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


VERSION_CHARS = 12  # hex digits of the content hash used as a dataset version in references


class SourceRef(BaseModel):
    """Exact provenance of one imported record."""

    model_config = ConfigDict(frozen=True)

    dataset_id: str
    source_file: str
    location_kind: Literal["sheet_row", "line_range", "json_path", "file"]
    sheet: Optional[str] = None
    row: Optional[int] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None
    json_path: Optional[str] = None
    ingested_at: str
    # First 12 hex digits of the imported file's SHA-256. Binds the reference to the exact bytes that
    # were imported, so a refresh that moves rows cannot make an old citation point at a different record.
    dataset_version: Optional[str] = None

    @property
    def ref_id(self) -> str:
        """Stable, human-readable key, e.g. ``ds:rules_wb@1a2b3c4d5e6f/Rules!R12``.

        References without ``@version`` predate version binding; they are not resolved (see
        ``RetrievalService.get_source_record``)."""
        if self.location_kind == "sheet_row":
            loc = f"{self.sheet}!R{self.row}"
        elif self.location_kind == "line_range":
            loc = f"L{self.line_start}-{self.line_end}"
        elif self.location_kind == "json_path":
            loc = f"{self.json_path}"
        else:
            loc = "file"
        ver = f"@{self.dataset_version}" if self.dataset_version else ""
        return f"ds:{self.dataset_id}{ver}/{loc}"

    def describe(self) -> str:
        if self.location_kind == "sheet_row":
            return f"{self.source_file}, sheet '{self.sheet}', row {self.row}"
        if self.location_kind == "line_range":
            return f"{self.source_file}, lines {self.line_start}-{self.line_end}"
        if self.location_kind == "json_path":
            return f"{self.source_file}, {self.json_path}"
        return self.source_file


class WorkflowStatus(str, Enum):
    """Configuration workflow state. Says nothing about testing."""

    DRAFT = "DRAFT"
    PENDING = "PENDING"
    CONFIGURED = "CONFIGURED"
    ACTIVE = "ACTIVE"
    REJECTED = "REJECTED"
    BLOCKED = "BLOCKED"
    UNKNOWN = "UNKNOWN"


class TestingStatus(str, Enum):
    """Derived only from test-result records, never from workflow status."""

    __test__ = False  # not a pytest test class

    TESTED_SUCCESSFULLY = "TESTED_SUCCESSFULLY"
    TESTING_FAILED = "TESTING_FAILED"
    UNKNOWN = "UNKNOWN"


class Unit(str, Enum):
    CURRENCY = "CURRENCY"  # absolute amount in portfolio base currency
    PERCENT = "PERCENT"  # 0-100 scale
    RATIO = "RATIO"  # 0-1 scale
    BPS = "BPS"
    COUNT = "COUNT"
    DAYS = "DAYS"
    BOOLEAN = "BOOLEAN"
    UNKNOWN = "UNKNOWN"


class Aggregation(str, Enum):
    SUM = "SUM"
    MAX = "MAX"
    MIN = "MIN"
    AVG = "AVG"
    COUNT = "COUNT"
    UNKNOWN = "UNKNOWN"


class Grouping(str, Enum):
    PORTFOLIO = "PORTFOLIO"
    ISSUER = "ISSUER"
    SECTOR = "SECTOR"
    COUNTRY = "COUNTRY"
    POSITION = "POSITION"
    UNKNOWN = "UNKNOWN"


class TestOutcome(str, Enum):
    __test__ = False  # not a pytest test class

    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    UNKNOWN = "UNKNOWN"


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: SourceRef
    extra: dict[str, Any] = Field(default_factory=dict)
    # Original (pre-normalization) values for fields that were transformed.
    original_values: dict[str, Any] = Field(default_factory=dict)


class ComplianceRule(_Record):
    rule_id: str
    name: Optional[str] = None
    description: Optional[str] = None
    status: WorkflowStatus = WorkflowStatus.UNKNOWN
    category: Optional[str] = None
    rule_type: Optional[str] = None
    expression: Optional[str] = None
    security_filter: Optional[str] = None
    calculation_field: Optional[str] = None
    threshold: Optional[float] = None
    threshold_unit: Unit = Unit.UNKNOWN
    # Operator under which the rule fires (">=" fires at or above the threshold), as given by the source.
    # Kept as text; the threshold review normalizes it and never infers it from the expression.
    threshold_operator: Optional[str] = None
    # ISO currency code of a monetary threshold, when the source states it.
    currency: Optional[str] = None
    aggregation: Aggregation = Aggregation.UNKNOWN
    grouping: Grouping = Grouping.UNKNOWN
    portfolios: list[str] = Field(default_factory=list)
    last_modified: Optional[str] = None
    # Explicit configuration version, when the source provides one. Used to decide
    # whether a test recorded against a stated rule version still applies.
    version: Optional[str] = None

    record_type: Literal["rule"] = "rule"

    @property
    def record_id(self) -> str:
        return self.rule_id


class RuleNote(_Record):
    note_id: str
    rule_id: Optional[str] = None
    author: Optional[str] = None
    timestamp: Optional[str] = None
    text: str
    category: Optional[str] = None
    # Typed source metadata, kept verbatim. Only the threshold review reads them: a source can set a
    # target only when its authority, status and effective date say it governs on the review date.
    authority: Optional[str] = None
    source_status: Optional[str] = None
    effective_date: Optional[str] = None

    record_type: Literal["note"] = "note"

    @property
    def record_id(self) -> str:
        return self.note_id


class CalculationDefinition(_Record):
    definition_id: str
    name: Optional[str] = None
    description: Optional[str] = None
    expression: Optional[str] = None
    data_type: Optional[str] = None
    unit: Unit = Unit.UNKNOWN
    scale: Optional[str] = None
    declared_dependencies: list[str] = Field(default_factory=list)

    record_type: Literal["calculation"] = "calculation"

    @property
    def record_id(self) -> str:
        return self.definition_id


class ReusableFilter(_Record):
    filter_id: str
    name: Optional[str] = None
    description: Optional[str] = None
    expression: Optional[str] = None
    declared_references: list[str] = Field(default_factory=list)

    record_type: Literal["filter"] = "filter"

    @property
    def record_id(self) -> str:
        return self.filter_id


class TestResult(_Record):
    __test__: ClassVar[bool] = False  # not a pytest test class

    test_id: str
    rule_id: Optional[str] = None
    scenario: Optional[str] = None
    expected_result: Optional[str] = None
    actual_result: Optional[str] = None
    outcome: TestOutcome = TestOutcome.UNKNOWN
    timestamp: Optional[str] = None
    # Optional structured inputs (synthetic portfolio) that allow the
    # supported-subset evaluator to reproduce the scenario.
    scenario_inputs: Optional[dict[str, Any]] = None
    # Explicit applicability markers (see retrieval/applicability.py). All optional;
    # a test without them is treated as applicable. Dates alone never exclude a test.
    validity: Optional[str] = None  # e.g. CURRENT, OBSOLETE, SUPERSEDED, RETIRED
    superseded_by: Optional[str] = None
    supersedes: list[str] = Field(default_factory=list)
    rule_version: Optional[str] = None  # rule version the test was run against
    portfolio: Optional[str] = None  # portfolio the test was run on

    record_type: Literal["test_result"] = "test_result"

    @property
    def record_id(self) -> str:
        return self.test_id


class ReferenceListEntry(_Record):
    list_id: str
    value: str
    description: Optional[str] = None

    record_type: Literal["reference_entry"] = "reference_entry"

    @property
    def record_id(self) -> str:
        return f"{self.list_id}:{self.value}"


class DictionaryTerm(_Record):
    """Data-dictionary entry linking business wording to a field constraint."""

    term: str
    field: str
    value: Optional[str] = None
    description: Optional[str] = None

    record_type: Literal["dictionary_term"] = "dictionary_term"

    @property
    def record_id(self) -> str:
        return f"{self.term}->{self.field}={self.value}"


class DocumentChunk(_Record):
    document_id: str
    chunk_index: int
    heading: Optional[str] = None
    text: str

    record_type: Literal["document_chunk"] = "document_chunk"

    @property
    def record_id(self) -> str:
        return f"{self.document_id}#{self.chunk_index}"


AnyRecord = (
    ComplianceRule
    | RuleNote
    | CalculationDefinition
    | ReusableFilter
    | TestResult
    | ReferenceListEntry
    | DictionaryTerm
    | DocumentChunk
)

RECORD_CLASSES: dict[str, type[_Record]] = {
    "rule": ComplianceRule,
    "note": RuleNote,
    "calculation": CalculationDefinition,
    "filter": ReusableFilter,
    "test_result": TestResult,
    "reference_entry": ReferenceListEntry,
    "dictionary_term": DictionaryTerm,
    "document_chunk": DocumentChunk,
}
