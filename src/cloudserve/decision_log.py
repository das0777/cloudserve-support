"""Persistent, append-only decision log (B-10, FR-09, NFR-05).

SQLite at DATABASE_URL (default storage/decisions.db). One `runs` row per run and one
`decisions` row per ticket processed, committed as each ticket finishes, so a crash keeps
everything logged up to that point.

Every FR-09 field has its own column (ticket ID, timestamp, input hash, intent and urgency
with confidence, alternatives, sources retrieved, guardrail results, action, reason, model and
prompt versions), and `decision_json` holds the complete decision, so any decision can be
reconstructed from its row alone (T-23).

Append-only is enforced by the database, not by convention: triggers abort any UPDATE or
DELETE on `decisions`, and a `runs` row can only be closed once.

    python -m cloudserve.decision_log runs                 # recent runs
    python -m cloudserve.decision_log show VAL-0004        # latest decision for a ticket
    python -m cloudserve.decision_log show VAL-0004 --run RUN_ID
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from cloudserve.ingest import EVALUATION_KEYS

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id            TEXT PRIMARY KEY,
    started_at        TEXT NOT NULL,
    finished_at       TEXT,
    input_path        TEXT NOT NULL,
    input_sha256      TEXT NOT NULL,
    tickets_in_file   INTEGER NOT NULL,
    pipeline_version  TEXT NOT NULL,
    settings_json     TEXT NOT NULL,
    decisions_logged  INTEGER
);
CREATE TABLE IF NOT EXISTS decisions (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id                  TEXT NOT NULL REFERENCES runs(run_id),
    seq                     INTEGER NOT NULL,
    ticket_id               TEXT NOT NULL,
    logged_at               TEXT NOT NULL,
    input_sha256            TEXT NOT NULL,
    action                  TEXT NOT NULL,
    reason                  TEXT NOT NULL,
    route_rule              TEXT,
    intent                  TEXT,
    intent_confidence       REAL,
    intent_alternatives     TEXT NOT NULL,
    urgency                 TEXT,
    urgency_confidence      REAL,
    retrieved               TEXT NOT NULL,
    citations               TEXT NOT NULL,
    guardrails              TEXT NOT NULL,
    blocked                 INTEGER NOT NULL,
    degraded                TEXT,
    error                   TEXT,
    model_name              TEXT,
    prompt_versions         TEXT NOT NULL,
    components              TEXT NOT NULL,
    latency_ms              REAL,
    decision_json           TEXT NOT NULL,
    UNIQUE (run_id, seq)
);
CREATE INDEX IF NOT EXISTS decisions_ticket ON decisions (ticket_id);
CREATE INDEX IF NOT EXISTS decisions_run ON decisions (run_id);

CREATE TRIGGER IF NOT EXISTS decisions_no_update BEFORE UPDATE ON decisions
BEGIN SELECT RAISE(ABORT, 'decision log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS decisions_no_delete BEFORE DELETE ON decisions
BEGIN SELECT RAISE(ABORT, 'decision log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS runs_no_delete BEFORE DELETE ON runs
BEGIN SELECT RAISE(ABORT, 'decision log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS runs_close_once BEFORE UPDATE ON runs
WHEN OLD.finished_at IS NOT NULL
  OR NEW.run_id IS NOT OLD.run_id OR NEW.started_at IS NOT OLD.started_at
  OR NEW.input_path IS NOT OLD.input_path OR NEW.input_sha256 IS NOT OLD.input_sha256
  OR NEW.tickets_in_file IS NOT OLD.tickets_in_file
  OR NEW.pipeline_version IS NOT OLD.pipeline_version
  OR NEW.settings_json IS NOT OLD.settings_json
BEGIN SELECT RAISE(ABORT, 'a run can only be closed once'); END;
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def input_hash(raw) -> str:
    """SHA-256 of a ticket as received, excluding evaluation-only keys (labels, history), so
    the same ticket hashes the same in a labelled and an unlabelled file."""
    if isinstance(raw, dict):
        raw = {k: v for k, v in raw.items() if k not in EVALUATION_KEYS}
        blob = json.dumps(raw, sort_keys=True, ensure_ascii=False, default=str)
    else:
        blob = raw if isinstance(raw, str) else json.dumps(raw, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def prompt_versions(decision: dict) -> list[str]:
    """Prompt IDs and versions actually used for this decision."""
    used = []
    gen = decision.get("generation")
    if gen and gen.get("prompt"):
        used.append(gen["prompt"])
    if any(g.get("name") == "grounding" for g in decision.get("guardrails") or []):
        v = (decision.get("components") or {}).get("validator") or {}
        if v.get("grounding_prompt") and v.get("grounding_check", True):
            used.append(v["grounding_prompt"])
    return used


def _j(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


class DecisionLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, SCHEMA_VERSION):
            raise RuntimeError(f"{self.path} has schema version {version}, "
                               f"expected {SCHEMA_VERSION}")
        self.conn.executescript(SCHEMA)
        self.conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- writing -----------------------------------------------------------------------
    def start_run(self, run_id: str, input_path: Path, tickets_in_file: int,
                  pipeline_version: str, settings: dict) -> None:
        try:
            digest = file_hash(input_path)
        except OSError:
            digest = "unreadable"
        with self.conn:
            self.conn.execute(
                "INSERT INTO runs (run_id, started_at, input_path, input_sha256, "
                "tickets_in_file, pipeline_version, settings_json) VALUES (?,?,?,?,?,?,?)",
                (run_id, now(), str(input_path), digest, tickets_in_file, pipeline_version,
                 _j(settings)))

    def append(self, run_id: str, seq: int, decision: dict, raw, model_name: str | None) -> None:
        d = decision
        with self.conn:
            self.conn.execute(
                "INSERT INTO decisions (run_id, seq, ticket_id, logged_at, input_sha256, action, "
                "reason, route_rule, intent, intent_confidence, intent_alternatives, urgency, "
                "urgency_confidence, retrieved, citations, guardrails, blocked, degraded, error, "
                "model_name, prompt_versions, components, latency_ms, decision_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, seq, d["ticket_id"], now(), input_hash(raw), d["action"], d["reason"],
                 d.get("route_rule"), d.get("intent"), d.get("intent_confidence"),
                 _j(d.get("intent_alternatives") or []), d.get("urgency"),
                 d.get("urgency_confidence"), _j(d.get("retrieved") or []),
                 _j(d.get("citations") or []), _j(d.get("guardrails") or []),
                 int(bool(d.get("blocked"))), d.get("degraded"), d.get("error"),
                 model_name if d.get("generation") else None, _j(prompt_versions(d)),
                 _j(d.get("components") or {}), d.get("latency_ms"), _j(d)))

    def finish_run(self, run_id: str) -> int:
        n = self.count(run_id)
        with self.conn:
            self.conn.execute("UPDATE runs SET finished_at=?, decisions_logged=? WHERE run_id=?",
                              (now(), n, run_id))
        return n

    # -- reading -----------------------------------------------------------------------
    def count(self, run_id: str) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM decisions WHERE run_id=?",
                                 (run_id,)).fetchone()[0]

    def rows(self, run_id: str) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM decisions WHERE run_id=? ORDER BY seq",
                                 (run_id,)).fetchall()

    def latest(self, ticket_id: str, run_id: str | None = None) -> sqlite3.Row | None:
        q = "SELECT * FROM decisions WHERE ticket_id=?"
        args = [ticket_id]
        if run_id:
            q += " AND run_id=?"
            args.append(run_id)
        return self.conn.execute(q + " ORDER BY id DESC LIMIT 1", args).fetchone()

    def runs(self, limit: int = 10) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?",
                                 (limit,)).fetchall()

    def run(self, run_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()


def reconstruct(row: sqlite3.Row) -> dict:
    """The complete decision from one log row, plus the audit fields stored beside it."""
    return {**json.loads(row["decision_json"]),
            "_audit": {"run_id": row["run_id"], "seq": row["seq"], "logged_at": row["logged_at"],
                       "input_sha256": row["input_sha256"], "model_name": row["model_name"],
                       "prompt_versions": json.loads(row["prompt_versions"])}}


def main(argv=None) -> int:
    from cloudserve.config import load_settings
    ap = argparse.ArgumentParser(prog="python -m cloudserve.decision_log")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("runs", help="list recent runs")
    r.add_argument("-n", type=int, default=10)
    s = sub.add_parser("show", help="show the logged decision for a ticket")
    s.add_argument("ticket_id")
    s.add_argument("--run", default=None)
    args = ap.parse_args(argv)
    path = load_settings().decisions_db
    if not path.exists():
        print(f"No decision log at {path} yet.", file=sys.stderr)
        return 1
    with DecisionLog(path) as log:
        if args.cmd == "runs":
            for row in log.runs(args.n):
                print(f"{row['run_id']}  {row['started_at']}  {row['decisions_logged']}/"
                      f"{row['tickets_in_file']} logged  {row['input_path']}")
            return 0
        row = log.latest(args.ticket_id, args.run)
        if row is None:
            print(f"No logged decision for {args.ticket_id}.", file=sys.stderr)
            return 1
        print(json.dumps(reconstruct(row), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
