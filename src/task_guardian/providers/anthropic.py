"""Official Anthropic Messages API adapter with usage and rate-limit header parsing."""

import os
from datetime import datetime

import httpx

from task_guardian.core.enums import ExecutionMode, ResourceConfidence
from task_guardian.core.exceptions import ProviderError
from task_guardian.core.models import TaskStep
from task_guardian.providers.base import ProviderAdapter, ProviderCapabilities, ProviderResponse


def _parse_int_header(headers: httpx.Headers, key: str) -> int | None:
    val = headers.get(key)
    if val is None:
        return None
    try:
        return int(val)
    except ValueError:
        return None


def _parse_iso_header(headers: httpx.Headers, key: str) -> datetime | None:
    val = headers.get(key)
    if not val:
        return None
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        return None


class AnthropicProvider(ProviderAdapter):
    """Anthropic Messages API adapter reading API key from ANTHROPIC_API_KEY."""

    API_URL = "https://api.anthropic.com/v1/messages"

    def __init__(
        self,
        *,
        model: str = "claude-sonnet-4-20250514",
        api_key: str | None = None,
        timeout_sec: float = 60.0,
    ) -> None:
        self.model = model
        self._api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        self._timeout_sec = timeout_sec

    @property
    def name(self) -> str:
        return "anthropic"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_token_usage=True,
            supports_rate_limit_headers=True,
            supports_account_quota_query=False,
            supports_server_pause=False,
            supports_local_resume=True,
        )

    def execute_step(self, step: TaskStep, mode: ExecutionMode) -> ProviderResponse:
        if not self._api_key:
            raise ProviderError("ANTHROPIC_API_KEY is not set in environment.")

        concise_hint = (
            "Be concise and minimize output tokens."
            if mode in (ExecutionMode.RESOURCE_OPTIMIZATION, ExecutionMode.COMPLETION_PRIORITY)
            else "Provide thorough analysis."
        )
        payload = {
            "model": self.model,
            "max_tokens": 1024 if mode == ExecutionMode.RESOURCE_OPTIMIZATION else 2048,
            "messages": [
                {
                    "role": "user",
                    "content": f"{concise_hint}\nStep {step.step_id}: {step.title}\n{step.description}",
                }
            ],
        }
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

        try:
            with httpx.Client(timeout=self._timeout_sec) as client:
                resp = client.post(self.API_URL, json=payload, headers=headers)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Anthropic API request failed: {exc}") from exc

        data = resp.json()
        usage = data.get("usage", {})
        text_blocks = [b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"]

        return ProviderResponse(
            content="\n".join(text_blocks),
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            cached_tokens=int(usage.get("cache_read_input_tokens", 0)),
            provider_remaining_tokens=_parse_int_header(
                resp.headers, "anthropic-ratelimit-tokens-remaining"
            ),
            rate_limit_remaining=_parse_int_header(
                resp.headers, "anthropic-ratelimit-tokens-remaining"
            ),
            rate_limit_limit=_parse_int_header(resp.headers, "anthropic-ratelimit-tokens-limit"),
            rate_limit_reset_at=_parse_iso_header(
                resp.headers, "anthropic-ratelimit-tokens-reset"
            ),
            confidence=ResourceConfidence.HEADER_DERIVED,
        )
