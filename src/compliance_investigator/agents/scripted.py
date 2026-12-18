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
