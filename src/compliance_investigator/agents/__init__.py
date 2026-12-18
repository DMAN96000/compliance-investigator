"""Layer B: model adapters and the bounded investigation agent.

Nothing in the deterministic engine imports this package.
"""

from .agent import InvestigationAgent, parse_final_answer
from .base import ModelAdapter, ModelError, ModelTurn, ToolCall, ToolSpec
from .scripted import ScriptedAdapter
from .tools import TOOL_DEFINITIONS, ToolRegistry

__all__ = [
    "InvestigationAgent", "parse_final_answer", "ModelAdapter", "ModelError", "ModelTurn", "ToolCall", "ToolSpec",
    "ScriptedAdapter", "TOOL_DEFINITIONS", "ToolRegistry", "make_adapter",
]


def make_adapter(mode: str, model: str | None = None, **kwargs):
    """``offline`` -> None (deterministic engine only); ``anthropic`` -> AnthropicAdapter."""
    if mode == "offline":
        return None
    if mode == "anthropic":
        from .anthropic_adapter import AnthropicAdapter
        return AnthropicAdapter(model, **kwargs)
    raise ValueError(f"unknown model mode {mode!r}; expected 'offline' or 'anthropic'")
