"""Non-streaming Chat Completions transport for single-action agent turns."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import httpx
from pydantic import SecretStr

from agentaegis.domain.runtime.models import ModelProfile
from agentaegis.ports.errors import ModelCallError
from agentaegis.ports.execution import (
    ModelMetadata,
    ModelRequest,
    ModelResponse,
    ModelToolCall,
)


def is_deepseek_endpoint(base_url: str) -> bool:
    """Only explicit official HTTPS endpoints may use DeepSeek credentials."""
    return base_url.rstrip("/") in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}


def _messages(request: ModelRequest) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": request.instructions},
        {"role": "user", "content": request.objective},
    ]
    for exchange in request.history:
        call = exchange.call
        messages.append(
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": call.call_id,
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(call.arguments, ensure_ascii=False),
                        },
                    }
                ],
            }
        )
        messages.append(
            {
                "role": "tool",
                "tool_call_id": call.call_id,
                "content": exchange.observation.model_dump_json(
                    include={"status", "summary", "output"}
                ),
            }
        )
    return messages


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def _metadata(payload: dict[str, Any]) -> ModelMetadata:
    version = payload.get("model")
    if not isinstance(version, str) or not re.fullmatch(r"[\w./:@+-]{1,256}", version):
        version = None
    usage = payload.get("usage")
    counters = {}
    if isinstance(usage, dict):
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = usage.get(key)
            if type(value) is int and value >= 0:
                counters[key] = value
    return ModelMetadata(
        model_version=version,
        usage=counters,
    )


def _parse(payload: dict[str, Any], metadata: ModelMetadata) -> ModelResponse:
    choices = payload.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ModelCallError("invalid_choices", metadata)
    choice = choices[0]
    reason = choice.get("finish_reason")
    if reason == "length":
        raise ModelCallError("truncated_response", metadata)
    if reason == "content_filter":
        raise ModelCallError("content_filter", metadata)
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise ModelCallError("invalid_message", metadata)
    calls = message.get("tool_calls")
    if reason == "stop" and (calls is None or calls == []):
        text = message.get("content") or message.get("refusal")
        if isinstance(text, str) and text.strip() and not message.get("function_call"):
            return ModelResponse(result=text, metadata=metadata)
        raise ModelCallError("empty_response", metadata)
    if (
        reason != "tool_calls"
        or not isinstance(calls, list)
        or len(calls) != 1
        or message.get("refusal")
        or message.get("function_call")
    ):
        raise ModelCallError("unsupported_turn", metadata)
    call = calls[0]
    if not isinstance(call, dict) or call.get("type") != "function":
        raise ModelCallError("invalid_tool_call", metadata)
    function = call.get("function")
    if not isinstance(function, dict) or not isinstance(function.get("arguments"), str):
        raise ModelCallError("invalid_tool_call", metadata)
    arguments = json.loads(function["arguments"], object_pairs_hook=_unique_object)
    tool = ModelToolCall(call_id=call["id"], name=function["name"], arguments=arguments)
    return ModelResponse(result=tool, metadata=metadata)


class ChatCompletionsModel:
    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key: str | None = None,
        timeout_seconds: float = 30,
        max_completion_tokens: int = 1024,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        try:
            url = httpx.URL(base_url)
        except (httpx.InvalidURL, ValueError):
            raise ValueError("invalid AGENTAEGIS_BASE_URL") from None
        local = url.host in {"localhost", "127.0.0.1", "::1"}
        if (
            not url.host
            or url.userinfo
            or url.query
            or url.fragment
            or (url.scheme != "https" and not (local and url.scheme == "http"))
        ):
            raise ValueError("use HTTPS or loopback HTTP without credentials, query or fragment")
        if not local and not api_key:
            raise ValueError("AGENTAEGIS_API_KEY is required for remote models")
        if api_key and (not api_key.isascii() or not api_key.isprintable() or " " in api_key):
            raise ValueError("invalid AGENTAEGIS_API_KEY")
        if not model_id.strip() or not model_id.isprintable() or (api_key and api_key in model_id):
            raise ValueError("invalid model id")
        self._url = str(url).rstrip("/") + "/chat/completions"
        self._key = SecretStr(api_key or "")
        self._transport = transport
        self._deepseek = is_deepseek_endpoint(base_url)
        self._profile = ModelProfile(
            provider="deepseek_non_thinking" if self._deepseek else "chat_completions",
            model_id=model_id,
            endpoint_digest=hashlib.sha256(self._url.encode()).hexdigest(),
            timeout_seconds=timeout_seconds,
            max_completion_tokens=max_completion_tokens,
        )

    @property
    def profile(self) -> ModelProfile:
        return self._profile

    def complete(self, request: ModelRequest) -> ModelResponse:
        body: dict[str, Any] = {
            "model": self.profile.model_id,
            "messages": _messages(request),
        }
        if self._deepseek:
            # Keep tool history limited to the proposal and its observed result.
            body["thinking"] = {"type": "disabled"}
            body["max_tokens"] = self.profile.max_completion_tokens
        else:
            body["max_completion_tokens"] = self.profile.max_completion_tokens
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters_schema,
                    },
                }
                for tool in request.tools
            ]
            if not self._deepseek:
                body["parallel_tool_calls"] = False
        key = self._key.get_secret_value()
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            # No shared cookies or redirects, and no retries after an ambiguous timeout.
            with httpx.Client(
                transport=self._transport,
                timeout=self.profile.timeout_seconds,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = client.post(self._url, json=body, headers=headers)
        except httpx.TimeoutException:
            raise ModelCallError("model_timeout") from None
        except httpx.HTTPError:
            raise ModelCallError("model_transport_error") from None
        if not response.is_success:
            raise ModelCallError(f"model_http_{response.status_code}")
        metadata = None
        try:
            payload = json.loads(response.content, object_pairs_hook=_unique_object)
            if not isinstance(payload, dict):
                raise ModelCallError("invalid_response")
            if key and key in str(payload):
                raise ModelCallError("credential_in_response")
            metadata = _metadata(payload)
            reply = _parse(payload, metadata)
            # Check decoded arguments too, including nested JSON escape sequences.
            if key and key in str(reply.result):
                raise ModelCallError("credential_in_response")
            return reply
        except (ValueError, KeyError, TypeError, RecursionError):
            raise ModelCallError("invalid_response", metadata) from None
