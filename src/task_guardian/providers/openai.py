"""Official OpenAI Chat Completions API adapter with usage and rate-limit header parsing."""

import os

import httpx

from task_guardian.core.enums import ExecutionMode, ResourceConfidence
from task_guardian.core.exceptions import ProviderError
from task_guardian.core.models import TaskStep
from task_guardian.providers.base import ProviderAdapter, ProviderCapabilities, ProviderResponse


def _parse_int(headers: httpx.Headers, key: str) -> int | None:
    val = headers.get(key)
    if val is None:
        return None
    try:
        return int(val)
    except ValueError:
        return None


class OpenAIProvider(ProviderAdapter):
    """OpenAI API adapter reading API key from OPENAI_API_KEY."""

    API_URL = "https://api.openai.com/v1/chat/completions"

    def __init__(
        self,
        *,
        model: str = "gpt-4o",
        api_key: str | None = None,
        timeout_sec: float = 60.0,
    ) -> None:
        self.model = model
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self._timeout_sec = timeout_sec

    @property
    def name(self) -> str:
        return "openai"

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
            raise ProviderError("OPENAI_API_KEY is not set in environment.")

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
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        try:
            with httpx.Client(timeout=self._timeout_sec) as client:
                resp = client.post(self.API_URL, json=payload, headers=headers)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"OpenAI API request failed: {exc}") from exc

        data = resp.json()
        usage = data.get("usage", {})
        choices = data.get("choices", [])
        text = choices[0].get("message", {}).get("content", "") if choices else ""

        return ProviderResponse(
            content=text,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            provider_remaining_tokens=_parse_int(resp.headers, "x-ratelimit-remaining-tokens"),
            rate_limit_remaining=_parse_int(resp.headers, "x-ratelimit-remaining-tokens"),
            rate_limit_limit=_parse_int(resp.headers, "x-ratelimit-limit-tokens"),
            confidence=ResourceConfidence.HEADER_DERIVED,
        )
