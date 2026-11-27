"""Evaluation harness (B-05, FR-11, FR-13).

    python -m evaluation.harness --input data/validation_tickets.json --output evaluation/results

Processes every ticket in any file with the ticket schema, unattended. Every decision is
appended to the persistent SQLite decision log (DATABASE_URL, FR-09) and, in the output
directory:
    decisions.jsonl   one line per ticket, written as it is processed (survives a crash)
    metrics.json      every figure, machine-readable
    metrics.md        the same, readable
    escalation_queue.json   escalations ordered by predicted urgency, then oldest first (FR-10)

It never stops on a bad ticket: unreadable tickets and pipeline exceptions become logged
escalations. It exits non-zero only if the input file itself can't be read.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from cloudserve.config import DATA_DIR, load_settings
from cloudserve.decision_log import DecisionLog
from cloudserve.handoff import escalation_queue
from cloudserve.ingest import IngestFailure, load_raw, normalise
from cloudserve.pipeline import Pipeline, escalation_for_error, escalation_for_failure
from evaluation import metrics as M
from evaluation.report import render_markdown

DEFAULT_DEV_REFERENCE = DATA_DIR / "development_tickets.json"


def body_key(text) -> str:
    """Same matching rule as analysis/split_validation.py."""
    text = re.sub(r"[^\w\s]", " ", str(text or "").lower())
    return re.sub(r"\s+", " ", text).strip()


def load_seen_bodies(path: Path) -> set[str]:
    try:
        return {body_key(t.get("body")) for t in load_raw(path) if isinstance(t, dict)}
    except (OSError, ValueError) as e:
        print(f"warning: no development reference for seen/novel split ({e})", file=sys.stderr)
        return set()


def run(input_path: Path, output_dir: Path, dev_reference: Path = DEFAULT_DEV_REFERENCE,
        limit: int | None = None, pipeline: Pipeline | None = None, quiet: bool = False) -> dict:
    settings = load_settings()
    pipeline = pipeline or Pipeline(settings)
    startup_seconds = pipeline.warm_up() if hasattr(pipeline, "warm_up") else None
    raw_tickets = load_raw(input_path)  # raises only if the whole file is unreadable
    if limit:
        raw_tickets = raw_tickets[:limit]
    seen_bodies = load_seen_bodies(dev_reference)

    output_dir.mkdir(parents=True, exist_ok=True)
    log_path = output_dir / "decisions.jsonl"
    run_id = (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-"
              + uuid.uuid4().hex[:6])
    started = time.time()
    records = []

    # The database log must never stop the run: if it can't be opened or written, the run
    # continues on the JSONL log and the report shows that the database does not reconcile.
    db, db_error, db_failures = None, None, 0
    try:
        db = DecisionLog(settings.decisions_db)
        db.start_run(run_id, input_path, len(raw_tickets), pipeline.VERSION,
                     settings.public_dict())
    except Exception as e:  # noqa: BLE001
        db_error = f"{type(e).__name__}: {e}"
        print(f"warning: decision database unavailable ({db_error}); "
              f"continuing with {log_path.name} only", file=sys.stderr)
        db = None

    with log_path.open("w", encoding="utf-8") as log:
        for i, raw in enumerate(raw_tickets):
            labels = raw.get("labels") if isinstance(raw, dict) else None
            t0 = time.perf_counter()
            ticket = normalise(raw, i)
            if isinstance(ticket, IngestFailure):
                decision = escalation_for_failure(ticket, raw if isinstance(raw, str) else "")
                segs = {}
            else:
                try:
                    decision = pipeline.process(ticket)
                except Exception as e:  # noqa: BLE001 - one ticket must not stop the run
                    decision = escalation_for_error(ticket.ticket_id, ticket.channel, e, ticket)
                segs = {k: getattr(ticket, k) for k in M.SEGMENT_KEYS}
            decision.latency_ms = round((time.perf_counter() - t0) * 1000, 2)

            entry = {"run_id": run_id, "index": i, **decision.to_dict()}
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            log.flush()
            if db is not None:
                try:
                    db.append(run_id, i, decision.to_dict(), raw, settings.model_name)
                except Exception as e:  # noqa: BLE001
                    db_failures += 1
                    db_error = f"{type(e).__name__}: {e}"

            records.append({
                "decision": decision.to_dict(),
                "labels": labels if isinstance(labels, dict) else None,
                "seen": isinstance(raw, dict) and body_key(raw.get("body")) in seen_bodies,
                "segments": segs,
            })
            if not quiet and (i + 1) % 10 == 0:
                print(f"  {i + 1}/{len(raw_tickets)} processed", file=sys.stderr)

    with log_path.open(encoding="utf-8") as f:
        decisions_logged = sum(1 for line in f if line.strip())
    database_logged = None
    if db is not None:
        try:
            database_logged = db.finish_run(run_id)
        except Exception as e:  # noqa: BLE001
            db_error = f"{type(e).__name__}: {e}"
        finally:
            db.close()

    result = {
        "run": {
            "run_id": run_id,
            "input": str(input_path),
            "tickets_in_file": len(raw_tickets),
            "duration_seconds": round(time.time() - started, 2),
            "pipeline_version": pipeline.VERSION,
            "startup_seconds": startup_seconds,
            "settings": settings.public_dict(),
            "decision_db": str(settings.decisions_db),
            "decision_db_error": db_error,
            "decision_db_write_failures": db_failures,
            "model_calls": pipeline.llm_stats() if hasattr(pipeline, "llm_stats") else None,
        },
        **M.compute_all(records, decisions_logged, database_logged),
    }
    queue = escalation_queue([r["decision"] for r in records])
    (output_dir / "escalation_queue.json").write_text(
        json.dumps({"run_id": run_id, "order": "urgency (high, medium, low), then oldest first",
                    "escalations": queue}, indent=2, ensure_ascii=False), encoding="utf-8")
    (output_dir / "metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (output_dir / "metrics.md").write_text(render_markdown(result), encoding="utf-8")
    return result


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Run the full pipeline over a ticket file.")
    p.add_argument("--input", required=True, type=Path, help="ticket file (JSON array or JSONL)")
    p.add_argument("--output", required=True, type=Path, help="directory for results")
    p.add_argument("--dev-reference", type=Path, default=DEFAULT_DEV_REFERENCE,
                   help="development tickets, used to flag input tickets whose text was seen")
    p.add_argument("--limit", type=int, help="process only the first N tickets")
    args = p.parse_args(argv)

    try:
        result = run(args.input, args.output, args.dev_reference, args.limit)
    except (OSError, ValueError) as e:
        print(f"error: cannot read input file {args.input}: {e}", file=sys.stderr)
        return 2

    v, b, g = result["volume"], result["business"], result["governance"]
    print(f"Processed {v['tickets_processed']} tickets in {result['run']['duration_seconds']}s: "
          f"{v['answered_automatically']} answered, {v['escalated']} escalated, "
          f"{v['blocked_by_guardrails']} blocked, {v['errors']} errors.")
    print(f"FCR {b['first_contact_resolution']}, escalation rate {b['escalation_rate']}, "
          f"log reconciles: {g['log_reconciles']}.")
    print(f"Results in {args.output}/ (decisions.jsonl, metrics.json, metrics.md, "
          f"escalation_queue.json)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
