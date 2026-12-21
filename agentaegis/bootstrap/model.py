"""Opt-in model configuration. Never read credentials for offline evaluations."""

import os

from agentaegis.adapters.models import ChatCompletionsModel
from agentaegis.adapters.models.chat_completions import is_deepseek_endpoint
from agentaegis.ports.execution import ModelClient


def model_from_env(model_id: str | None = None) -> ModelClient:
    if model_id is None:
        model_id = os.getenv("AGENTAEGIS_MODEL")
    if not model_id:
        raise ValueError("set --model or AGENTAEGIS_MODEL for --agent llm")
    base_url = os.getenv("AGENTAEGIS_BASE_URL")
    if not base_url:
        raise ValueError("set AGENTAEGIS_BASE_URL for --agent llm")
    try:
        timeout = float(os.getenv("AGENTAEGIS_MODEL_TIMEOUT", "30"))
        limit = int(os.getenv("AGENTAEGIS_MAX_COMPLETION_TOKENS", "1024"))
    except ValueError:
        raise ValueError("invalid model timeout or completion limit") from None
    api_key = os.getenv("AGENTAEGIS_API_KEY")
    if is_deepseek_endpoint(base_url):
        api_key = os.getenv("DEEPSEEK_API_KEY") or api_key
    return ChatCompletionsModel(
        base_url=base_url,
        model_id=model_id,
        api_key=api_key,
        timeout_seconds=timeout,
        max_completion_tokens=limit,
    )
