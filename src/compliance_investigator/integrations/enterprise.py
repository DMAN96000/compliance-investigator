"""Thin seam for a future enterprise agent platform (STUB: not connected to any platform).

Nothing here imports a proprietary SDK, and no platform class or method names
are assumed. The functions below expose this package in the generic shapes
such platforms usually accept:

- plain Python callables with type hints and docstrings, for "function tools";
- JSON Schemas for the same tools, for platforms that register tools by schema;
- the JSON Schema of :class:`InvestigationResult`, for "structured output";
- one entry point that runs an investigation, for an agent-server handler.

See docs/integration_guide.md for how to wire these to a real platform.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from ..agents.base import ModelTurn, ToolSpec, TranscriptItem
from ..agents.tools import TOOL_DEFINITIONS, ToolRegistry
from ..models.investigation import InvestigationResult


def tool_json_schemas() -> list[dict[str, Any]]:
    """Name, description and JSON Schema of every read-only retrieval tool."""
    return [{"name": t.spec.name, "description": t.spec.description, "parameters": t.spec.input_schema}
            for t in TOOL_DEFINITIONS.values()]


def tool_functions(workspace: Any) -> dict[str, Callable[..., str]]:
    """Plain callables bound to a workspace. Each validates its arguments and returns a bounded,
    untrusted-data-wrapped string, exactly as the built-in agent loop does."""
    from ..agents.base import ToolCall

    registry = ToolRegistry(workspace.retrieval)

    def make(name: str) -> Callable[..., str]:
        def tool(**kwargs: Any) -> str:
            return registry.execute(ToolCall(f"enterprise-{name}", name, kwargs)).content

        tool.__name__ = name
        tool.__doc__ = TOOL_DEFINITIONS[name].spec.description
        return tool

    return {name: make(name) for name in TOOL_DEFINITIONS}


def output_schema() -> dict[str, Any]:
    return InvestigationResult.model_json_schema()


def run_investigation(workspace: Any, rule_id: str, analyst_context: Optional[str] = None,
                      adapter: Any = None) -> dict[str, Any]:
    """Entry point for an agent-server handler: investigate, persist, return validated JSON-compatible data."""
    result = workspace.investigate(rule_id, analyst_context, adapter)
    workspace.save(result)
    return result.model_dump(mode="json")


class EnterpriseModelAdapter:
    """Placeholder :class:`~compliance_investigator.agents.base.ModelAdapter` for a platform-hosted model.

    To implement: convert the neutral transcript (UserText / ModelTurn / ToolResults)
    to the platform's message format, send one request with ``tools`` from
    :func:`tool_json_schemas`, and map the reply to a ModelTurn
    (``final`` / ``tool_calls`` / ``incomplete``). Raise ModelError on failure.
    """

    name = "enterprise-stub"

    def __init__(self, model: str = "unconfigured"):
        self.model = model

    def complete(self, system: str, transcript: list[TranscriptItem], tools: list[ToolSpec]) -> ModelTurn:
        raise NotImplementedError("enterprise platform adapter is a documented stub; see docs/integration_guide.md")
