"""B-05 / FR-11, FR-13: the harness runs any file unattended and always produces a report.

T-25 runs on validation + a file never seen before; T-26 report has the Build Spec §04
figures; T-30 all / seen / novel columns.
"""
import json

import pytest

from cloudserve.config import DATA_DIR
from cloudserve.pipeline import Pipeline
from evaluation import harness

VAL = DATA_DIR / "validation_tickets.json"

SENTINEL = "placeholder-api-key-value-for-tests"  # not a credential


def _lines(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_t25_full_validation_run(tmp_path):
    result = harness.run(VAL, tmp_path, quiet=True)
    log = _lines(tmp_path / "decisions.jsonl")
    assert len(log) == 80
    assert result["governance"]["log_reconciles"] is True
    assert {e["ticket_id"] for e in log} == {t["ticket_id"] for t in json.loads(VAL.read_text(encoding="utf-8"))}
    assert all(e["action"] in ("auto_respond", "escalate") and e["reason"] for e in log)
    assert (tmp_path / "metrics.json").exists() and (tmp_path / "metrics.md").exists()


def test_t25_unseen_file_with_broken_tickets(tmp_path):
    src = tmp_path / "hidden.jsonl"
    good = {"ticket_id": "H-1", "channel": "forum", "subject": "", "body": "webhooks not arriving",
            "labels": {"intent": "webhook_issue", "expected_route": "auto_respond"}}
    src.write_text("\n".join([json.dumps(good), "{broken", json.dumps("a string"),
                              json.dumps({**good, "ticket_id": "H-2", "body": ""})]))
    out = tmp_path / "out"
    result = harness.run(src, out, quiet=True)
    log = _lines(out / "decisions.jsonl")
    assert len(log) == 4                                   # nothing silently dropped
    assert result["volume"]["ingest_failures"] == 2
    broken = [e for e in log if e["degraded"] == "ingest failure"]
    assert len(broken) == 2 and all(e["action"] == "escalate" for e in broken)
    assert next(e for e in log if e["ticket_id"] == "H-2")["action"] == "escalate"  # empty body
    assert result["governance"]["log_reconciles"] is True


def test_pipeline_exception_becomes_logged_escalation(tmp_path):
    class Exploding(Pipeline):
        def process(self, ticket):
            if ticket.ticket_id.endswith("2"):
                raise RuntimeError("boom")
            return super().process(ticket)

    from cloudserve.config import load_settings
    result = harness.run(VAL, tmp_path, limit=12, quiet=True,
                         pipeline=Exploding(load_settings()))
    log = _lines(tmp_path / "decisions.jsonl")
    assert len(log) == 12
    assert result["volume"]["errors"] == sum("boom" in (e["error"] or "") for e in log) > 0


def test_t26_report_contains_build_spec_figures(tmp_path):
    m = harness.run(VAL, tmp_path, quiet=True)
    v, b, t, g = m["volume"], m["business"], m["technical"], m["governance"]
    for key in ("tickets_processed", "answered_automatically", "escalated", "blocked_by_guardrails"):
        assert key in v
    for key in ("first_contact_resolution", "response_time_ms_mean", "response_time_ms_median",
                "escalation_rate"):
        assert key in b
    assert t["intent"]["per_class"] and "retrieval_hit_rate" in t
    assert "latency_ms_p50" in t and "latency_ms_p95" in t
    for key in ("decisions_logged", "guardrail_activations", "private_data_detections"):
        assert key in g
    md = (tmp_path / "metrics.md").read_text(encoding="utf-8")
    for heading in ("## Volume", "## Business", "## Technical", "## Governance"):
        assert heading in md


def test_t30_seen_novel_split_matches_manifest(tmp_path):
    m = harness.run(VAL, tmp_path, quiet=True)
    manifest = json.loads((DATA_DIR / "validation_split" / "split_manifest.json").read_text(encoding="utf-8"))
    assert m["splits"]["seen_in_development"]["n"] == manifest["counts"]["seen"]
    assert m["splits"]["novel"]["n"] == manifest["counts"]["novel"]


def test_report_never_contains_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", SENTINEL)
    harness.run(VAL, tmp_path, limit=3, quiet=True)
    for name in ("metrics.json", "metrics.md", "decisions.jsonl"):
        assert SENTINEL not in (tmp_path / name).read_text(encoding="utf-8")


def test_cli_requires_input_and_output():
    with pytest.raises(SystemExit):
        harness.main([])


def test_cli_unreadable_input_exits_2(tmp_path, capsys):
    assert harness.main(["--input", str(tmp_path / "nope.json"), "--output", str(tmp_path)]) == 2


def test_cli_success(tmp_path, capsys):
    assert harness.main(["--input", str(VAL), "--output", str(tmp_path / "r"), "--limit", "5"]) == 0
    assert "Processed 5 tickets" in capsys.readouterr().out


def test_startup_not_counted_as_ticket_latency(tmp_path):
    m = harness.run(VAL, tmp_path, limit=5, quiet=True)
    assert m["run"]["startup_seconds"] is not None
    assert m["technical"]["latency_ms_max"] < 5000      # no index build inside a ticket


def test_unparseable_line_reason_is_plain(tmp_path):
    src = tmp_path / "x.jsonl"
    src.write_text("{not json\n", encoding="utf-8")
    harness.run(src, tmp_path / "o", quiet=True)
    [e] = _lines(tmp_path / "o" / "decisions.jsonl")
    assert "not a JSON object" in e["reason"]
