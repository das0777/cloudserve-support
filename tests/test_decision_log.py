"""B-10, FR-09, NFR-05: persistent append-only decision log. T-22, T-23."""
import json
import sqlite3

import pytest

from cloudserve.config import DATA_DIR, load_settings
from cloudserve.decision_log import DecisionLog, input_hash, prompt_versions, reconstruct
from evaluation import harness

VAL = DATA_DIR / "validation_tickets.json"
FR09_COLUMNS = {"ticket_id", "logged_at", "input_sha256", "intent", "intent_confidence",
                "urgency", "urgency_confidence", "intent_alternatives", "retrieved",
                "guardrails", "action", "reason", "model_name", "prompt_versions"}


@pytest.fixture(scope="module")
def val_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("log_run")
    m = harness.run(VAL, out, quiet=True)
    return m, out


def _db():
    return DecisionLog(load_settings().decisions_db)


def test_t22_rows_equal_tickets_processed(val_run):
    m, _ = val_run
    run_id = m["run"]["run_id"]
    with _db() as log:
        assert log.count(run_id) == 80 == m["volume"]["tickets_processed"]
        assert log.run(run_id)["decisions_logged"] == 80
        assert log.run(run_id)["finished_at"]
    g = m["governance"]
    assert g["decisions_in_database"] == 80 and g["log_reconciles"] is True


def test_every_fr09_field_has_a_column_and_is_filled(val_run):
    m, _ = val_run
    with _db() as log:
        rows = log.rows(m["run"]["run_id"])
        assert FR09_COLUMNS <= set(rows[0].keys())
        for r in rows:
            for col in FR09_COLUMNS - {"model_name"}:   # null when no model was called
                assert r[col] is not None, (r["ticket_id"], col)


def test_t23_decision_reconstructed_from_row_alone(val_run):
    m, out = val_run
    jsonl = {e["ticket_id"]: e for e in
             (json.loads(l) for l in (out / "decisions.jsonl").read_text(encoding="utf-8").splitlines())}
    with _db() as log:
        for row in log.rows(m["run"]["run_id"]):
            d = reconstruct(row)
            original = jsonl[row["ticket_id"]]
            for key in ("action", "reason", "intent", "intent_confidence", "urgency", "retrieved",
                        "guardrails", "handoff", "components", "route_rule"):
                assert d[key] == original[key], (row["ticket_id"], key)
            assert d["_audit"]["run_id"] == m["run"]["run_id"]


def test_input_hash_matches_ticket_and_ignores_labels(val_run):
    m, _ = val_run
    raw = {t["ticket_id"]: t for t in json.loads(VAL.read_text(encoding="utf-8"))}
    with _db() as log:
        row = log.rows(m["run"]["run_id"])[0]
    t = raw[row["ticket_id"]]
    assert row["input_sha256"] == input_hash(t)
    unlabelled = {k: v for k, v in t.items() if k not in ("labels", "history")}
    assert input_hash(unlabelled) == input_hash(t)
    assert input_hash({**t, "body": t["body"] + "!"}) != input_hash(t)


def test_runs_are_separate_and_accumulate(val_run, tmp_path):
    m1, _ = val_run
    m2 = harness.run(VAL, tmp_path, limit=5, quiet=True)
    assert m1["run"]["run_id"] != m2["run"]["run_id"]
    with _db() as log:
        assert log.count(m1["run"]["run_id"]) == 80 and log.count(m2["run"]["run_id"]) == 5


def test_log_is_append_only(val_run):
    m, _ = val_run
    with _db() as log:
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            log.conn.execute("UPDATE decisions SET action='auto_respond'")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            log.conn.execute("DELETE FROM decisions")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            log.conn.execute("DELETE FROM runs")
        with pytest.raises(sqlite3.DatabaseError, match="closed once"):
            log.conn.execute("UPDATE runs SET decisions_logged=0 WHERE run_id=?",
                             (m["run"]["run_id"],))


def test_crash_mid_run_keeps_earlier_decisions(tmp_path):
    from cloudserve.pipeline import Pipeline

    class DiesOnFourth(Pipeline):
        n = 0

        def process(self, ticket):
            DiesOnFourth.n += 1
            if DiesOnFourth.n == 4:
                raise KeyboardInterrupt
            return super().process(ticket)

    with pytest.raises(KeyboardInterrupt):
        harness.run(VAL, tmp_path, limit=10, quiet=True, pipeline=DiesOnFourth(load_settings()))
    with _db() as log:
        unfinished = [r for r in log.runs(50) if r["finished_at"] is None]
        assert unfinished and log.count(unfinished[0]["run_id"]) == 3


def test_database_unavailable_does_not_stop_run(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{blocker / 'decisions.db'}")
    m = harness.run(VAL, tmp_path / "out", limit=3, quiet=True)
    assert m["volume"]["tickets_processed"] == 3
    assert m["run"]["decision_db_error"]
    assert m["governance"]["decisions_in_database"] is None
    assert m["governance"]["log_reconciles"] is False


def test_prompt_versions_recorded_only_when_used():
    assert prompt_versions({"generation": None, "guardrails": []}) == []
    d = {"generation": {"prompt": "PR-B3 v1.0"},
         "guardrails": [{"name": "grounding", "passed": True}],
         "components": {"validator": {"grounding_prompt": "PR-B5 v1.0", "grounding_check": True}}}
    assert prompt_versions(d) == ["PR-B3 v1.0", "PR-B5 v1.0"]


def test_cli_show_and_runs(val_run, capsys):
    from cloudserve import decision_log
    assert decision_log.main(["runs"]) == 0
    assert "logged" in capsys.readouterr().out
    assert decision_log.main(["show", "VAL-0001"]) == 0
    assert json.loads(capsys.readouterr().out)["ticket_id"] == "VAL-0001"
    assert decision_log.main(["show", "NOPE-1"]) == 1
