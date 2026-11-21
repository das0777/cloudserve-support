"""Thin client for the model provider.

Week-two day one scope: one call with a timeout and a clear error type. Retries, backoff,
the circuit breaker and caching arrive with B-18 (FR-12); callers already handle LLMError,
so adding them won't change any call site.
"""
from __future__ import annotations

from dataclasses import dataclass

from openai import APIError, APITimeoutError, OpenAI, RateLimitError

from cloudserve.config import Settings


class LLMError(RuntimeError):
    """Any provider failure. `kind` is one of: no_key, timeout, rate_limited, provider, empty."""

    def __init__(self, kind: str, message: str):
        super().__init__(f"{kind}: {message}")
        self.kind = kind


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str


class LLMClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._client = None
        if settings.has_api_key:
            self._client = OpenAI(
                api_key=settings.openrouter_api_key,
                base_url=settings.openrouter_base_url,
                timeout=settings.llm_timeout_seconds,
                max_retries=0,  # retries are ours to control (B-18), not the SDK's
            )

    def complete(self, system: str, user: str, max_tokens: int = 512) -> LLMResponse:
        if self._client is None:
            raise LLMError("no_key", "OPENROUTER_API_KEY is not set (see .env.example)")
        try:
            resp = self._client.chat.completions.create(
                model=self.settings.model_name,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": user}],
                temperature=0,
                max_tokens=max_tokens,
            )
        except APITimeoutError as e:
            raise LLMError("timeout", str(e)) from e
        except RateLimitError as e:
            raise LLMError("rate_limited", str(e)) from e
        except APIError as e:
            raise LLMError("provider", str(e)) from e
        if not resp.choices or not (resp.choices[0].message.content or "").strip():
            raise LLMError("empty", "provider returned no text")
        return LLMResponse(text=resp.choices[0].message.content.strip(), model=resp.model)
