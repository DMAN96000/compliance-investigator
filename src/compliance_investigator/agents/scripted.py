"""Scripted adapter: replays prepared model turns. Used by tests and demos; makes no network calls."""

from __future__ import annotations

import json
from typing import Any, Callable, Union

from .base import ModelError, ModelTurn, ToolCall, ToolSpec, TranscriptItem

Step = Union[ModelTurn, Exception, Callable[[list[TranscriptItem]], ModelTurn]]


def final(answer: Union[dict[str, Any], str]) -> ModelTurn:
    text = answer if isinstance(answer, str) else json.dumps(answer)
    return ModelTurn(stop="final", text=text, provider_stop_reason="end_turn")


def calls(*items: tuple[str, Any]) -> ModelTurn:
    return ModelTurn(stop="tool_calls", tool_calls=[ToolCall(f"call_{i}", n, a) for i, (n, a) in enumerate(items, 1)],
                     provider_stop_reason="tool_use")


class ScriptedAdapter:
    name = "scripted"

    def __init__(self, steps: list[Step], model: str = "scripted-model"):
        self.steps = list(steps)
        self.model = model
        self.requests: list[dict[str, Any]] = []

    def complete(self, system: str, transcript: list[TranscriptItem], tools: list[ToolSpec]) -> ModelTurn:
        self.requests.append({"system": system, "transcript": list(transcript), "tools": [t.name for t in tools]})
        if not self.steps:
            raise ModelError("script_exhausted", "no scripted response left")
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        if callable(step):
            return step(transcript)
        return step


def steps_from_json(data: Any) -> list[ModelTurn]:
    """Scripted turns from JSON: a list of ``{"tool_calls": [{"name": ..., "arguments": {...}}]}`` or
    ``{"final": <answer object or text>}`` items. Lets a reviewer replay their own model turns offline."""
    if not isinstance(data, list) or not data:
        raise ValueError("a script must be a non-empty JSON list of steps")
    out: list[ModelTurn] = []
    for i, step in enumerate(data, 1):
        if not isinstance(step, dict) or len(step) != 1 or not ({"tool_calls", "final"} & set(step)):
            raise ValueError(f"step {i}: expected an object with exactly one key, 'tool_calls' or 'final'")
        if "final" in step:
            out.append(final(step["final"]))
            continue
        items = step["tool_calls"]
        if not isinstance(items, list) or not items or not all(isinstance(c, dict) and "name" in c for c in items):
            raise ValueError(f"step {i}: tool_calls must be a non-empty list of {{name, arguments}} objects")
        out.append(calls(*[(c["name"], c.get("arguments", {})) for c in items]))
    return out
