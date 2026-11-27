"""B-01: environment and configuration. Runs offline except the `live` test."""
import json
import os

import pytest

from cloudserve.config import DATA_DIR, REPO_ROOT, load_settings
from cloudserve.llm import LLMClient, LLMError

TICKET_KEYS = {"ticket_id", "channel", "subject", "body", "received_at", "customer_id",
               "customer_name", "customer_tier", "customer_region", "language_fluency",
               "labels", "history"}

SENTINEL = "placeholder-api-key-value-for-tests"  # not a credential


@pytest.mark.parametrize("name,count", [
    ("development_tickets.json", 500),
    ("validation_tickets.json", 80),
    ("documentation.json", 29),
    ("ground_truth_responses.json", 200),
])
def test_data_files_present(name, count):
    data = json.loads((DATA_DIR / name).read_text(encoding="utf-8"))
    assert len(data) == count


def test_ticket_schema():
    for name in ("development_tickets.json", "validation_tickets.json"):
        for t in json.loads((DATA_DIR / name).read_text(encoding="utf-8")):
            assert TICKET_KEYS <= t.keys(), t["ticket_id"]


def test_settings_load_without_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    s = load_settings(env_file=tmp_path / "missing.env")
    assert 0 < s.confidence_threshold <= 1
    assert s.retrieval_top_k > 0
    assert s.chroma_path.is_absolute()


def test_public_settings_never_contain_key(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENROUTER_API_KEY", SENTINEL)
    s = load_settings(env_file=tmp_path / "missing.env")
    assert SENTINEL not in json.dumps(s.public_dict())


def test_missing_key_raises_clear_error(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENROUTER_API_KEY", "your_key_here")
    client = LLMClient(load_settings(env_file=tmp_path / "missing.env"))
    with pytest.raises(LLMError) as e:
        client.complete("sys", "user")
    assert e.value.kind == "no_key"


def test_env_example_lists_every_setting():
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for key in ("OPENROUTER_API_KEY", "MODEL_NAME", "CHROMA_PATH", "DATABASE_URL",
                "CONFIDENCE_THRESHOLD", "RETRIEVAL_TOP_K"):
        assert f"{key}=" in text


def test_env_file_is_ignored():
    assert ".env" in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


@pytest.mark.live
@pytest.mark.skipif(os.getenv("RUN_LIVE") != "1", reason="set RUN_LIVE=1 to call the provider")
def test_live_model_call():
    r = LLMClient(load_settings()).complete("Be terse.", "Say: ok", max_tokens=5)
    assert r.text


@pytest.mark.skipif(os.getenv("RUN_LIVE") == "1", reason="live runs keep the key")
def test_suite_runs_offline_even_with_a_key_in_env_file():
    assert load_settings().has_api_key is False
