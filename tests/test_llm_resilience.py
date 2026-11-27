"""B-18, FR-12: retries with backoff, pacing, circuit breaker, degraded escalation.
T-27 (dead provider host), T-28 (simulated 429s). Nothing here really waits: sleep and the
clock are injected."""
import json
import random
from dataclasses import replace

import httpx
import openai
import pytest

from cloudserve.cache import ResponseCache
from cloudserve.config import DATA_DIR, load_settings
from cloudserve.generate import Generator
from cloudserve.llm import LLMClient, LLMError, LLMResponse, classify_error
from cloudserve.pipeline import Pipeline
from cloudserve.validate import Validator

DUMMY_KEY = "placeholder-not-a-key"


class FakeClock:
    def __init__(self):
        self.t, self.slept = 1000.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(round(s, 3))
        self.t += s


def client(script, **overrides):
    """LLMClient whose provider call follows `script` (exceptions are raised in order)."""
    s = replace(load_settings(), **{"openrouter_api_key": DUMMY_KEY,
                                    "llm_min_interval_seconds": 0, **overrides})
    clock = FakeClock()
    c = LLMClient(s, sleep=clock.sleep, clock=clock, rng=random.Random(0))
    seq = list(script)

    def send(system, user, max_tokens):
        item = seq.pop(0) if seq else "ok"
        if isinstance(item, Exception):
            raise item
        return LLMResponse(item, "fake")
    c._send = send
    return c, clock


def _status_error(cls, status, body=None, headers=None):
    req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    resp = httpx.Response(status, request=req, headers=headers or {})
    return cls("error", response=resp, body=body)


# -- error mapping ---------------------------------------------------------------------

def test_classify_real_sdk_errors():
    req = httpx.Request("POST", "http://x")
    assert classify_error(openai.APIConnectionError(request=req)).kind == "connection"
    assert classify_error(openai.APITimeoutError(request=req)).kind == "timeout"
    assert classify_error(_status_error(openai.RateLimitError, 429)).kind == "rate_limited"
    assert classify_error(_status_error(openai.RateLimitError, 429,
                          body={"message": "Rate limit exceeded: free-models-per-day"})
                          ).kind == "quota_exhausted"
    assert classify_error(_status_error(openai.AuthenticationError, 401)).kind == "auth"
    assert classify_error(_status_error(openai.InternalServerError, 503)).kind == "provider"
    assert classify_error(_status_error(openai.BadRequestError, 400)).kind == "bad_request"
    e = classify_error(_status_error(openai.RateLimitError, 429, headers={"retry-after": "7"}))
    assert e.retry_after == 7.0


# -- T-28 retries and backoff ----------------------------------------------------------

def test_t28_rate_limits_retried_with_exponential_backoff_and_jitter():
    rl = LLMError("rate_limited", "429")
    c, clock = client([rl, rl, "answer"], llm_max_attempts=3, llm_backoff_base_seconds=2)
    assert c.complete("s", "u").text == "answer"
    assert c.stats["attempts"] == 3 and c.stats["retries"] == 2 and c.stats["failures"] == 0
    first, second = clock.slept
    assert 2 <= first <= 4 and 4 <= second <= 6          # base*2^n + jitter in [0, base)


def test_retry_after_header_honoured_and_capped():
    c, clock = client([LLMError("rate_limited", "429", retry_after=7), "ok"])
    c.complete("s", "u")
    assert clock.slept == [7.0]
    c, clock = client([LLMError("rate_limited", "429", retry_after=500), "ok"],
                      llm_backoff_max_seconds=30)
    c.complete("s", "u")
    assert clock.slept == [30.0]


@pytest.mark.parametrize("kind", ["timeout", "connection", "provider"])
def test_transient_failures_are_retried(kind):
    c, _ = client([LLMError(kind, "x"), "ok"])
    assert c.complete("s", "u").text == "ok" and c.stats["retries"] == 1


@pytest.mark.parametrize("kind", ["bad_request"])
def test_non_transient_failures_not_retried_and_do_not_trip(kind):
    c, _ = client([LLMError(kind, "x"), "ok"])
    with pytest.raises(LLMError) as e:
        c.complete("s", "u")
    assert e.value.kind == kind and c.stats["attempts"] == 1 and not c.circuit_open
    assert c.complete("s", "u").text == "ok"


# -- circuit breaker -------------------------------------------------------------------

def test_breaker_opens_after_exhausted_retries_then_recovers():
    rl = LLMError("rate_limited", "429")
    c, clock = client([rl, rl, rl], llm_max_attempts=3, llm_breaker_cooldown_seconds=60)
    with pytest.raises(LLMError):
        c.complete("s", "u")
    assert c.circuit_open and c.stats["breaker_trips"] == 1
    attempts = c.stats["attempts"]
    with pytest.raises(LLMError) as e:
        c.complete("s", "u")
    assert e.value.kind == "circuit_open" and c.stats["attempts"] == attempts   # no call made
    clock.t += 61
    assert c.complete("s", "u").text == "ok" and not c.circuit_open


@pytest.mark.parametrize("kind", ["auth", "quota_exhausted"])
def test_fatal_failures_keep_breaker_open_for_the_run(kind):
    c, clock = client([LLMError(kind, "x")])
    with pytest.raises(LLMError):
        c.complete("s", "u")
    assert c.stats["attempts"] == 1          # not retried
    clock.t += 10_000
    with pytest.raises(LLMError) as e:
        c.complete("s", "u")
    assert e.value.kind == "circuit_open"


def test_no_key_fails_fast_without_waiting():
    s = replace(load_settings(), openrouter_api_key="")
    clock = FakeClock()
    c = LLMClient(s, sleep=clock.sleep, clock=clock)
    with pytest.raises(LLMError) as e:
        c.complete("s", "u")
    assert e.value.kind == "no_key" and clock.slept == []


# -- pacing ----------------------------------------------------------------------------

def test_calls_are_paced():
    c, clock = client(["a", "b"], llm_min_interval_seconds=3.2)
    c.complete("s", "u")
    c.complete("s", "u")
    assert clock.slept == [3.2]


# -- T-27 dead provider host, real SDK client, whole run -------------------------------

def _dead_host_pipeline():
    s = replace(load_settings(), openrouter_api_key=DUMMY_KEY,
                openrouter_base_url="http://127.0.0.1:9/v1",   # nothing listens on port 9
                llm_timeout_seconds=2, llm_min_interval_seconds=0)
    clock = FakeClock()
    llm = LLMClient(s, sleep=clock.sleep, clock=clock, rng=random.Random(0))
    off = ResponseCache(None, enabled=False)
    return Pipeline(s, generator=Generator(s, llm=llm, cache=off),
                    validator=Validator(s, llm=llm, cache=off)), llm


def test_t27_dead_host_run_completes_and_escalates_with_cause(tmp_path):
    from evaluation import harness
    pipeline, llm = _dead_host_pipeline()
    m = harness.run(DATA_DIR / "validation_tickets.json", tmp_path, quiet=True, pipeline=pipeline)
    log = [json.loads(l) for l in (tmp_path / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(log) == 80 and m["governance"]["log_reconciles"]
    assert m["volume"]["answered_automatically"] == 0 and m["volume"]["errors"] == 0
    tried = [e for e in log if e["route_rule"] == "thresholds_met"]
    assert tried and all(e["action"] == "escalate" and e["degraded"] for e in tried)
    # A closed port is refused at once on Linux/macOS but usually times out on Windows;
    # both mean the provider is unreachable.
    causes = {e["degraded"] for e in tried}
    first = causes - {"provider circuit_open"}
    assert "provider circuit_open" in causes and len(first) == 1
    assert first <= {"provider connection", "provider timeout"}
    assert any("could not be reached" in e["reason"] or "timed out" in e["reason"] for e in tried)
    assert any("paused after repeated provider failures" in e["reason"] for e in tried)
    # One call used all its attempts; the breaker spared every other call (answers and
    # handoff summaries alike), and every escalation still got a complete package.
    assert llm.stats["attempts"] == 3
    assert llm.stats["skipped_circuit_open"] == llm.stats["calls"] - 1
    esc = [e for e in log if e["action"] == "escalate"]
    assert all(e["handoff"]["summary_source"].startswith("fallback") for e in esc)
    assert m["run"]["model_calls"]["breaker_trips"] == 1
    assert "## Model provider" in (tmp_path / "metrics.md").read_text(encoding="utf-8")


def test_grounding_provider_failure_is_degraded_not_a_content_block(tmp_path):
    from cloudserve.ingest import ingest
    from tests.test_generate import FakeLLM, answer
    s = load_settings()
    llm = FakeLLM(json.dumps(answer()), LLMError("rate_limited", "429"))
    cache = ResponseCache(tmp_path / "c")
    p = Pipeline(s, generator=Generator(s, llm=llm, cache=cache),
                 validator=Validator(s, llm=llm, cache=cache))
    [t] = ingest([{"ticket_id": "T-1", "channel": "email", "subject": "",
                   "body": "Signature verification fails for every webhook delivery."}])
    d = p.process(t)
    assert d.action == "escalate" and d.blocked and d.degraded == "provider rate_limited"
    assert "could not be checked" in d.reason and "rate-limiting" in d.reason


def test_error_text_never_carries_the_account_user_id():
    body = {"error": {"message": "Provider returned error", "code": 429},
            "user_id": "user_3AbcdefGhijklmnopQrstu"}
    e = classify_error(_status_error(openai.RateLimitError, 429, body=body))
    text = str(e)
    assert "user_3Abcdef" not in text and "user_id" not in text
    assert e.kind == "rate_limited"
    long = LLMError("provider", "x" * 5000)
    assert len(str(long)) < 400


# -- empty replies and reasoning effort (D-19) -----------------------------------------

def test_empty_reply_is_retried():
    c, _ = client([LLMError("empty", "no text"), "answer"])
    assert c.complete("s", "u").text == "answer" and c.stats["retries"] == 1


def test_repeated_empty_replies_fail_without_pausing_other_calls():
    e = LLMError("empty", "no text")
    c, _ = client([e, e, e, "next ticket ok"], llm_max_attempts=3)
    with pytest.raises(LLMError) as err:
        c.complete("s", "u")
    assert err.value.kind == "empty" and not c.circuit_open and c.stats["breaker_trips"] == 0
    assert c.complete("s", "u").text == "next ticket ok"


def test_reasoning_effort_sent_to_provider_and_part_of_cache_key():
    c, _ = client([], llm_reasoning_effort="low")
    kw = c.request_kwargs("s", "u", 100)
    assert kw["extra_body"] == {"reasoning": {"effort": "low"}} and kw["temperature"] == 0
    off, _ = client([], llm_reasoning_effort="")
    assert "extra_body" not in off.request_kwargs("s", "u", 100)
    assert c.cache_tag != off.cache_tag


def test_empty_reply_error_says_why():
    from types import SimpleNamespace as NS
    c, _ = client([])
    resp = NS(choices=[NS(message=NS(content=""), finish_reason="length")], model="m",
              usage=NS(completion_tokens=3000, completion_tokens_details=NS(reasoning_tokens=3000)))
    c._client = NS(chat=NS(completions=NS(create=lambda **kw: resp)))
    with pytest.raises(LLMError) as err:
        LLMClient._send(c, "s", "u", 3000)
    assert err.value.kind == "empty" and "finish_reason=length" in str(err.value)
    assert "reasoning tokens=3000" in str(err.value)
