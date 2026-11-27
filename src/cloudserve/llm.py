"""Client for the model provider, with the failure handling FR-12 asks for (B-18).

Every call goes through four layers:
  1. pacing       at least LLM_MIN_INTERVAL_SECONDS between calls (free-tier per-minute limit)
  2. retries      up to LLM_MAX_ATTEMPTS attempts on transient failures (rate limit, timeout,
                  connection error, 5xx, an empty reply), waiting base * 2^n plus random jitter, or the
                  provider's Retry-After when it sends one (capped at LLM_BACKOFF_MAX_SECONDS)
  3. circuit      after a call has used all its attempts, model calls are skipped for
     breaker      LLM_BREAKER_COOLDOWN_SECONDS (each skipped call fails at once with
                  kind "circuit_open"); then one trial call decides whether to close it
  4. hard stops   no key, rejected key (401/403) or an exhausted daily quota: retrying cannot
                  help, so the breaker stays open for the rest of the run

Reasoning models are asked for LLM_REASONING_EFFORT (default "low"): less time thinking, and
less risk of using the whole token allowance before writing the answer (D-19). An empty reply
is retried but never pauses calls for other tickets.

Callers only ever see LLMError(kind, message); the pipeline turns it into an escalation with
the cause logged, so the run always completes. Counters in `stats` go into the run report.

Kinds: no_key, auth, quota_exhausted, rate_limited, timeout, connection, provider,
bad_request, empty, circuit_open.
"""
from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass

from openai import (APIConnectionError, APIStatusError, APITimeoutError, AuthenticationError,
                    OpenAI, PermissionDeniedError, RateLimitError)

from cloudserve.config import Settings

RETRYABLE = frozenset({"rate_limited", "timeout", "connection", "provider", "empty"})
# Retried, but a model quirk rather than an outage: never pauses calls for other tickets.
NO_TRIP = frozenset({"empty"})
FATAL = frozenset({"no_key", "auth", "quota_exhausted"})   # breaker stays open for the run
_DAILY_HINTS = ("per-day", "per day", "daily", "free-models-per-day", "quota")


_USER_ID_FIELD = re.compile(r"""['"]?user_id['"]?\s*:\s*['"][^'"]*['"]\s*,?\s*""")
_USER_ID_VALUE = re.compile(r"\buser_[A-Za-z0-9]{12,}\b")
MAX_ERROR_CHARS = 300


def scrub(message: str) -> str:
    """Provider error text without account identifiers, and short enough to log. Error
    bodies can carry the account's user ID; it must not reach logs, handoffs or reports."""
    message = _USER_ID_VALUE.sub("user_…", _USER_ID_FIELD.sub("", str(message)))
    message = re.sub(r",\s*}", "}", message)
    return message if len(message) <= MAX_ERROR_CHARS else message[:MAX_ERROR_CHARS] + " …"


class LLMError(RuntimeError):
    """Any provider failure. `kind` names the cause (see module docstring)."""

    def __init__(self, kind: str, message: str, retry_after: float | None = None):
        message = scrub(message)
        super().__init__(f"{kind}: {message}")
        self.kind = kind
        self.retry_after = retry_after


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str


def _retry_after(exc) -> float | None:
    try:
        value = exc.response.headers.get("retry-after")
        return float(value) if value is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def classify_error(exc: Exception) -> LLMError:
    """Map an SDK exception to an LLMError kind."""
    if isinstance(exc, LLMError):
        return exc
    if isinstance(exc, APITimeoutError):          # subclass of APIConnectionError: check first
        return LLMError("timeout", str(exc))
    if isinstance(exc, APIConnectionError):
        return LLMError("connection", str(exc))
    if isinstance(exc, (AuthenticationError, PermissionDeniedError)):
        return LLMError("auth", str(exc))
    if isinstance(exc, RateLimitError):
        text = f"{exc} {getattr(exc, 'body', '')}".lower()
        kind = "quota_exhausted" if any(h in text for h in _DAILY_HINTS) else "rate_limited"
        return LLMError(kind, str(exc), _retry_after(exc))
    if isinstance(exc, APIStatusError):
        status = getattr(exc, "status_code", 0) or 0
        return LLMError("provider" if status >= 500 else "bad_request", str(exc),
                        _retry_after(exc))
    return LLMError("provider", f"{type(exc).__name__}: {exc}")


class LLMClient:
    def __init__(self, settings: Settings, sleep=time.sleep, clock=time.monotonic,
                 rng: random.Random | None = None):
        self.settings = settings
        self.sleep, self.clock = sleep, clock
        self.rng = rng or random.Random()
        self.stats = {"calls": 0, "attempts": 0, "retries": 0, "failures": 0,
                      "skipped_circuit_open": 0, "breaker_trips": 0, "waited_seconds": 0.0}
        self._last_call: float | None = None
        self._open_until: float | None = None       # None: closed; inf: open for the run
        self._open_kind: str | None = None
        self._client = None
        if settings.has_api_key:
            self._client = OpenAI(
                api_key=settings.openrouter_api_key,
                base_url=settings.openrouter_base_url,
                timeout=settings.llm_timeout_seconds,
                max_retries=0,  # retries are ours: counted, logged, and bounded
            )

    # -- the raw provider call (replaced in tests) -------------------------------------
    def request_kwargs(self, system: str, user: str, max_tokens: int) -> dict:
        kw = {"model": self.settings.model_name,
              "messages": [{"role": "system", "content": system},
                           {"role": "user", "content": user}],
              "temperature": 0, "max_tokens": max_tokens}
        if self.settings.llm_reasoning_effort:
            # OpenRouter's unified reasoning control; ignored by models that do not reason.
            kw["extra_body"] = {"reasoning": {"effort": self.settings.llm_reasoning_effort}}
        return kw

    def _send(self, system: str, user: str, max_tokens: int) -> LLMResponse:
        resp = self._client.chat.completions.create(**self.request_kwargs(system, user, max_tokens))
        choice = resp.choices[0] if resp.choices else None
        text = ((choice.message.content if choice else None) or "").strip()
        if not text:
            usage = getattr(resp, "usage", None)
            details = getattr(usage, "completion_tokens_details", None)
            raise LLMError("empty", "provider returned no text (finish_reason=%s, completion "
                           "tokens=%s, reasoning tokens=%s, max_tokens=%s)" % (
                               getattr(choice, "finish_reason", None),
                               getattr(usage, "completion_tokens", None),
                               getattr(details, "reasoning_tokens", None), max_tokens))
        return LLMResponse(text=text, model=resp.model)

    @property
    def cache_tag(self) -> str:
        """Request settings that change the reply, for the response cache key."""
        return f"reasoning={self.settings.llm_reasoning_effort or 'default'}"

    # -- helpers -----------------------------------------------------------------------
    def _wait(self, seconds: float) -> None:
        if seconds > 0:
            self.sleep(seconds)
            self.stats["waited_seconds"] = round(self.stats["waited_seconds"] + seconds, 3)

    def _pace(self) -> None:
        gap = self.settings.llm_min_interval_seconds
        if self._last_call is not None and gap > 0:
            self._wait(gap - (self.clock() - self._last_call))
        self._last_call = self.clock()

    def backoff(self, attempt: int, retry_after: float | None) -> float:
        cap = self.settings.llm_backoff_max_seconds
        if retry_after is not None:
            return min(max(retry_after, 0.0), cap)
        base = self.settings.llm_backoff_base_seconds
        return min(base * 2 ** (attempt - 1) + self.rng.uniform(0, base), cap)

    def _trip(self, kind: str) -> None:
        self.stats["breaker_trips"] += 1
        self._open_kind = kind
        self._open_until = (float("inf") if kind in FATAL
                            else self.clock() + self.settings.llm_breaker_cooldown_seconds)

    @property
    def circuit_open(self) -> bool:
        return self._open_until is not None and self.clock() < self._open_until

    # -- the public call ---------------------------------------------------------------
    def complete(self, system: str, user: str, max_tokens: int = 512) -> LLMResponse:
        self.stats["calls"] += 1
        if self._client is None:
            self.stats["failures"] += 1
            raise LLMError("no_key", "OPENROUTER_API_KEY is not set (see .env.example)")
        if self.circuit_open:
            self.stats["skipped_circuit_open"] += 1
            raise LLMError("circuit_open", f"model calls paused after repeated "
                                           f"{self._open_kind} failures")
        attempts = max(1, self.settings.llm_max_attempts)
        for attempt in range(1, attempts + 1):
            self._pace()
            self.stats["attempts"] += 1
            try:
                resp = self._send(system, user, max_tokens)
                self._open_until = self._open_kind = None   # a success closes the breaker
                return resp
            except Exception as exc:  # noqa: BLE001 - mapped to LLMError below
                err = classify_error(exc)
            if err.kind in RETRYABLE and attempt < attempts:
                self.stats["retries"] += 1
                self._wait(self.backoff(attempt, err.retry_after))
                continue
            self.stats["failures"] += 1
            if (err.kind in RETRYABLE and err.kind not in NO_TRIP) or err.kind in FATAL:
                self._trip(err.kind)
            raise err
        raise AssertionError("unreachable")
