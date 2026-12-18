"""Provider-neutral model adapter interface.

The deterministic engine never imports anything from this package. An adapter
turns a neutral transcript into one provider request and returns a neutral
:class:`ModelTurn`. Adapters do not run tools; the agent loop does, through the
allowlisted :class:`~compliance_investigator.agents.tools.ToolRegistry`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Protocol, Union


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: Any  # whatever the model sent; validated by the registry, never trusted


@dataclass
class ModelTurn:
    """One model response, reduced to what the agent loop needs.

    ``stop`` is one of ``final`` (the model answered), ``tool_calls`` (it wants
    tools run) or ``incomplete`` (truncated, refused or otherwise unusable).
    ``provider_content`` is the adapter's own representation of the response
    so it can be replayed unchanged on the next request.
    """

    stop: str
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    provider_stop_reason: Optional[str] = None
    usage: dict[str, Any] = field(default_factory=dict)
    provider_content: Any = None

    def diagnostics(self) -> str:
        parts = [f"stop={self.stop}", f"provider_stop_reason={self.provider_stop_reason}",
                 f"text_chars={len(self.text)}", f"tool_calls={len(self.tool_calls)}"]
        if self.usage:
            parts.append("usage=" + ",".join(f"{k}={v}" for k, v in sorted(self.usage.items())))
        return "; ".join(parts)


@dataclass(frozen=True)
class UserText:
    text: str


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class ToolResults:
    results: tuple[ToolResult, ...]


TranscriptItem = Union[UserText, ModelTurn, ToolResults]


class ModelError(RuntimeError):
    """A model call failed. ``kind`` is a short category; ``diagnostics`` explains the cause."""

    def __init__(self, kind: str, message: str, diagnostics: str = ""):
        super().__init__(f"{kind}: {message}" + (f" ({diagnostics})" if diagnostics else ""))
        self.kind = kind
        self.diagnostics = diagnostics


class ModelAdapter(Protocol):
    """The whole provider surface the agent depends on."""

    name: str
    model: str

    def complete(self, system: str, transcript: list[TranscriptItem], tools: list[ToolSpec]) -> ModelTurn:
        """Send one request. Raise :class:`ModelError` on any failure (timeouts included)."""
        ...
