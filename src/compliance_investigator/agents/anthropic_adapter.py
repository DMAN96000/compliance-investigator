"""Claude adapter built on the official ``anthropic`` Python SDK (optional extra).

Install with ``pip install 'compliance-investigator[anthropic]'``. Credentials
are resolved by the SDK itself (``ANTHROPIC_API_KEY`` or an ``ant auth login``
profile); nothing is stored by this package.

Status: the request/response mapping is covered by tests that use a fake
client object. It has NOT been exercised against the live API in this
repository, so treat live compatibility as unverified until you run it.
"""

from __future__ import annotations

import os
from typing import Any, Optional

from .base import ModelError, ModelTurn, ToolCall, ToolResults, ToolSpec, TranscriptItem, UserText

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


class AnthropicAdapter:
    """One non-streaming Messages API request per :meth:`complete` call.

    ``server_fallback`` (default on) asks the API to re-run a request that a
    safety classifier declines on a fallback model it chooses
    (``fallbacks="default"`` with the ``server-side-fallback-2026-07-01`` beta).
    Set it to ``False`` to send plain ``messages.create`` requests.
    """

    name = "anthropic"

    def __init__(self, model: Optional[str] = None, *, timeout: float = 120.0, max_retries: int = 2,
                 max_tokens: int = 16000, effort: str = "high", server_fallback: bool = True,
                 client: Any = None):
        self.model = model or os.environ.get("COMPLIANCE_INVESTIGATOR_MODEL", DEFAULT_MODEL)
        self.max_tokens = max_tokens
        self.effort = effort
        self.server_fallback = server_fallback
        if client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise ModelError("not_installed", "the 'anthropic' package is not installed; "
                                 "install the optional extra: pip install 'compliance-investigator[anthropic]'") from exc
            client = anthropic.Anthropic(timeout=timeout, max_retries=max_retries)
        self.client = client

    # ------------------------------------------------------------ conversion
    @staticmethod
    def to_messages(transcript: list[TranscriptItem]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in transcript:
            if isinstance(item, UserText):
                out.append({"role": "user", "content": item.text})
            elif isinstance(item, ModelTurn):
                # replay the provider's own content blocks unchanged (thinking and fallback blocks included)
                out.append({"role": "assistant", "content": item.provider_content})
            elif isinstance(item, ToolResults):
                out.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": r.call_id, "content": r.content, "is_error": r.is_error}
                    for r in item.results
                ]})
            else:  # pragma: no cover - defensive
                raise TypeError(f"unknown transcript item {type(item).__name__}")
        return out

    @staticmethod
    def to_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
        return [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools]

    @staticmethod
    def to_turn(response: Any) -> ModelTurn:
        content = list(_get(response, "content", []) or [])
        stop_reason = _get(response, "stop_reason")
        usage_obj = _get(response, "usage")
        usage = {}
        for key in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
            val = _get(usage_obj, key) if usage_obj is not None else None
            if isinstance(val, int):
                usage[key] = val
        text = "".join(_get(b, "text", "") or "" for b in content if _get(b, "type") == "text")
        calls = [ToolCall(_get(b, "id"), _get(b, "name"), _get(b, "input"))
                 for b in content if _get(b, "type") == "tool_use"]
        if stop_reason == "tool_use" and calls:
            stop = "tool_calls"
        elif stop_reason == "end_turn" and text.strip():
            stop = "final"
        else:  # max_tokens, refusal, pause_turn, stop_sequence, empty answers ...
            stop = "incomplete"
        turn = ModelTurn(stop=stop, text=text, tool_calls=calls, provider_stop_reason=stop_reason, usage=usage,
                         provider_content=content)
        if stop_reason == "refusal":
            details = _get(response, "stop_details")
            category = _get(details, "category") if details is not None else None
            turn.usage = {**usage, "refusal_category": category}
        return turn

    # ---------------------------------------------------------------- request
    def complete(self, system: str, transcript: list[TranscriptItem], tools: list[ToolSpec]) -> ModelTurn:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": self.to_messages(transcript),
            "tools": self.to_tools(tools),
            "output_config": {"effort": self.effort},
        }
        try:
            if self.server_fallback:
                response = self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
            else:
                response = self.client.messages.create(**kwargs)
        except Exception as exc:
            raise ModelError(self._classify(exc), str(exc)[:500] or type(exc).__name__,
                             f"exception={type(exc).__name__}; status={getattr(exc, 'status_code', None)}; "
                             f"request_id={getattr(exc, 'request_id', None)}") from exc
        return self.to_turn(response)

    @staticmethod
    def _classify(exc: Exception) -> str:
        name = type(exc).__name__
        mapping = {
            "APITimeoutError": "timeout", "APIConnectionError": "connection", "AuthenticationError": "authentication",
            "PermissionDeniedError": "permission", "NotFoundError": "not_found", "RateLimitError": "rate_limited",
            "BadRequestError": "bad_request", "InternalServerError": "server_error",
        }
        return mapping.get(name, "api_error" if hasattr(exc, "status_code") else "error")
