"""The only shapes a Rule Lab model answer may take. Unknown keys are refused, not ignored."""

from __future__ import annotations

import json
from typing import Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError

Decision = Literal["PROPOSE_CHANGE", "HOLD", "LEAVE_AS_IS"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Claim(_Strict):
    text: str = Field(min_length=1, max_length=1500)
    evidence: list[str] = Field(min_length=1, max_length=20)


class Change(_Strict):
    field: str = Field(max_length=80)
    from_: Union[str, float, int, None] = Field(alias="from")
    to: Union[str, float, int]


class MissingFact(_Strict):
    fact: str = Field(min_length=1, max_length=1000)
    lookup: str = Field(min_length=1, max_length=1000)
    evidence: list[str] = Field(default_factory=list, max_length=20)


class RetestItem(_Strict):
    kind: Literal["expected_flag", "expected_non_flag", "missing_data"]
    configuration: Literal["current", "proposed"]
    target: str = Field(min_length=1, max_length=80, description="group key or position id")
    description: str = Field(min_length=1, max_length=1000)
    check: Optional[str] = Field(default=None, max_length=20, description="CHK id when executed locally")


class Impact(_Strict):
    scope: Literal["RULE_LOCAL", "SHARED"]
    other_rules_affected: list[str] = Field(default_factory=list, max_length=50)
    evidence: list[str] = Field(min_length=1, max_length=20)


class Recommendation(_Strict):
    decision: Decision
    issue: str = Field(min_length=1, max_length=1500)
    why: list[Claim] = Field(min_length=1, max_length=12)
    governing_policies: list[str] = Field(default_factory=list, max_length=10)
    proposed_changes: list[Change] = Field(default_factory=list, max_length=5)
    missing_facts: list[MissingFact] = Field(default_factory=list, max_length=10)
    retest: list[RetestItem] = Field(default_factory=list, max_length=12)
    impact: Optional[Impact] = None


class FollowUpAnswer(_Strict):
    answer: str = Field(min_length=1, max_length=4000)
    evidence: list[str] = Field(default_factory=list, max_length=30)
    retest: list[RetestItem] = Field(default_factory=list, max_length=12)
    impact: Optional[Impact] = None


def parse_answer(text: str, kind: str) -> Union[Recommendation, FollowUpAnswer]:
    s = text.strip()
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("answer contains no JSON object")
    try:
        data = json.loads(s[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"answer is not valid JSON: {exc.msg} at char {exc.pos}") from exc
    model = Recommendation if kind == "investigation" else FollowUpAnswer
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        e = exc.errors()[0]
        raise ValueError(f"answer does not match the required shape at {'.'.join(str(p) for p in e['loc'])}: "
                         f"{e['msg']}") from exc
