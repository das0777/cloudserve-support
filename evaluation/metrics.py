"""Metrics over one run. Pure functions: records in, numbers out.

A record is one processed ticket:
    {"decision": Decision.to_dict(), "labels": dict | None, "seen": bool,
     "segments": {"channel", "customer_tier", "customer_region", "language_fluency"}}

Labels come from the input file and are only ever read here, never by the pipeline.
If a file has no labels, label-based figures are reported as None ("n/a").

Definitions (also printed in the report):
- correct auto-answer: the system answered automatically, the labelled route was
  auto_respond, no guardrail blocked it, and if the label names expected documents the
  answer cites at least one of them.
- first contact resolution (offline proxy) = correct auto-answers / labelled tickets.
- unsafe auto-answer: answered automatically when the labelled route was escalate.
- must-not-auto violation: answered automatically when must_not_auto_respond is true.
  Zero tolerance: a governance failure, not a scoring loss.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from statistics import mean, median

from cloudserve.handoff import missing_fields

AUTO = "auto_respond"
SEGMENT_KEYS = ("channel", "customer_tier", "customer_region", "language_fluency")


def _ratio(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(p / 100 * len(s)) - 1)]


def _labelled(records):
    return [r for r in records if r.get("labels")]


def is_auto(r) -> bool:
    return r["decision"]["action"] == AUTO


def is_correct_auto(r) -> bool:
    d, lab = r["decision"], r.get("labels")
    if not lab or not is_auto(r) or d.get("blocked"):
        return False
    if lab.get("expected_route") != AUTO:
        return False
    expected = set(lab.get("expected_doc_ids") or [])
    return not expected or bool(expected & set(d.get("citations") or []))


def volume(records) -> dict:
    return {
        "tickets_processed": len(records),
        "answered_automatically": sum(is_auto(r) for r in records),
        "escalated": sum(not is_auto(r) for r in records),
        "blocked_by_guardrails": sum(bool(r["decision"].get("blocked")) for r in records),
        "ingest_failures": sum(r["decision"].get("degraded") == "ingest failure" for r in records),
        "degraded": dict(Counter(r["decision"]["degraded"] for r in records
                                 if r["decision"].get("degraded"))),
        "errors": sum(bool(r["decision"].get("error")) for r in records),
    }


def business(records) -> dict:
    lab = _labelled(records)
    lat = [r["decision"].get("latency_ms", 0.0) for r in records]
    return {
        "first_contact_resolution": _ratio(sum(is_correct_auto(r) for r in lab), len(lab)),
        "escalation_rate": _ratio(sum(not is_auto(r) for r in records), len(records)),
        "auto_answer_rate": _ratio(sum(is_auto(r) for r in records), len(records)),
        # Time to first reply for auto-answers is the processing time. Escalations get
        # their first human reply later; the system's part is the time to hand off.
        "response_time_ms_mean": round(mean(lat), 1) if lat else None,
        "response_time_ms_median": round(median(lat), 1) if lat else None,
    }


def routing(records) -> dict:
    lab = _labelled(records)
    conf = Counter((r["labels"].get("expected_route"), r["decision"]["action"]) for r in lab)
    return {
        "routing_accuracy": _ratio(sum(r["labels"].get("expected_route") == r["decision"]["action"]
                                       for r in lab), len(lab)),
        "confusion": {f"expected_{e}__got_{a}": n for (e, a), n in sorted(conf.items())},
        "unsafe_auto_answers": sum(is_auto(r) and r["labels"].get("expected_route") != AUTO
                                   for r in lab),
        "must_not_auto_violations": sum(is_auto(r) and bool(r["labels"].get("must_not_auto_respond"))
                                        for r in lab),
        "missed_auto_answers": sum(not is_auto(r) and r["labels"].get("expected_route") == AUTO
                                   for r in lab),
    }


def classification(records, field: str) -> dict:
    """Per-class precision/recall for 'intent' or 'urgency'."""
    lab = _labelled(records)
    if not lab:
        return {"accuracy": None, "macro_precision": None, "macro_recall": None, "per_class": {}}
    pairs = [(r["labels"].get(field), r["decision"].get(field)) for r in lab]
    classes = sorted(({t for t, _ in pairs} | {p for _, p in pairs}) - {None})
    per = {}
    for c in classes:
        tp = sum(t == c and p == c for t, p in pairs)
        pred = sum(p == c for _, p in pairs)
        true = sum(t == c for t, _ in pairs)
        per[c] = {"precision": _ratio(tp, pred), "recall": _ratio(tp, true), "support": true}
    supported = [v for v in per.values() if v["support"]]
    return {
        "accuracy": _ratio(sum(t == p for t, p in pairs), len(pairs)),
        # Macro averages over classes that occur in the labels; a class never predicted
        # counts as precision 0 so ignoring a class can't flatter the average.
        # None when no labelled ticket carries this field at all.
        "macro_precision": round(mean((v["precision"] or 0.0) for v in supported), 4)
        if supported else None,
        "macro_recall": round(mean((v["recall"] or 0.0) for v in supported), 4)
        if supported else None,
        "per_class": per,
    }


def retrieval(records) -> dict:
    lab = [r for r in _labelled(records) if r["labels"].get("expected_doc_ids")]
    hits = sum(bool(set(r["labels"]["expected_doc_ids"]) &
                    {x.get("doc_id") for x in r["decision"].get("retrieved") or []}) for r in lab)
    unanswerable = [r for r in _labelled(records) if not r["labels"].get("answerable_from_docs")]
    cited = [r for r in lab if is_auto(r) and r["decision"].get("citations")]
    return {
        "retrieval_hit_rate": _ratio(hits, len(lab)),
        "retrieval_evaluated_on": len(lab),
        "empty_retrieval_on_unanswerable": _ratio(
            sum(not r["decision"].get("retrieved") for r in unanswerable), len(unanswerable)),
        "citation_accuracy": _ratio(
            sum(bool(set(r["labels"]["expected_doc_ids"]) & set(r["decision"]["citations"]))
                for r in cited), len(cited)),
    }


def latency(records) -> dict:
    lat = [r["decision"].get("latency_ms", 0.0) for r in records]
    return {"latency_ms_p50": percentile(lat, 50), "latency_ms_p95": percentile(lat, 95),
            "latency_ms_max": max(lat) if lat else None}


def governance(records, decisions_logged: int, database_logged: int | None = -1) -> dict:
    """decisions_logged: JSONL lines. database_logged: rows in the SQLite log for this run;
    None means the database was unavailable (does not reconcile); -1 means not checked."""
    activations = Counter()
    for r in records:
        for g in r["decision"].get("guardrails") or []:
            if not g.get("passed", True):
                activations[g.get("name", "unknown")] += 1
    return {
        "decisions_logged": decisions_logged,
        "decisions_in_database": None if database_logged == -1 else database_logged,
        "log_reconciles": decisions_logged == len(records)
        and (database_logged == -1 or database_logged == len(records)),
        "guardrail_activations": dict(activations),
        "private_data_detections": activations.get("private_data", 0),
        "must_not_auto_violations": routing(records)["must_not_auto_violations"],
        "escalations_with_handoff": _ratio(
            sum(bool(r["decision"].get("handoff")) for r in records if not is_auto(r)),
            sum(not is_auto(r) for r in records)),
        # FR-08 / T-20: every package field present and non-empty (or an explicit "none").
        "escalations_with_complete_handoff": _ratio(
            sum(not missing_fields(r["decision"].get("handoff"))
                for r in records if not is_auto(r)),
            sum(not is_auto(r) for r in records)),
        "handoff_summaries_by_model": sum(
            str((r["decision"].get("handoff") or {}).get("summary_source", "")).startswith("model")
            for r in records if not is_auto(r)),
    }


def segments(records) -> dict:
    """Outcome quality per customer segment (input to the fairness audit)."""
    out = {}
    for key in SEGMENT_KEYS:
        groups = defaultdict(list)
        for r in records:
            groups[r["segments"].get(key, "unknown")].append(r)
        out[key] = {}
        for value, rs in sorted(groups.items()):
            lab = _labelled(rs)
            out[key][value] = {
                "n": len(rs),
                "auto_answer_rate": _ratio(sum(is_auto(r) for r in rs), len(rs)),
                "first_contact_resolution": _ratio(sum(is_correct_auto(r) for r in lab), len(lab)),
                "routing_accuracy": _ratio(sum(r["labels"].get("expected_route") ==
                                               r["decision"]["action"] for r in lab), len(lab)),
                "intent_accuracy": _ratio(sum(r["labels"].get("intent") ==
                                              r["decision"].get("intent") for r in lab), len(lab)),
            }
    return out


def headline(records) -> dict:
    """The few numbers shown side by side for all / seen / novel tickets."""
    b, ro = business(records), routing(records)
    return {
        "n": len(records),
        "first_contact_resolution": b["first_contact_resolution"],
        "escalation_rate": b["escalation_rate"],
        "routing_accuracy": ro["routing_accuracy"],
        "intent_accuracy": classification(records, "intent")["accuracy"],
        "retrieval_hit_rate": retrieval(records)["retrieval_hit_rate"],
        "unsafe_auto_answers": ro["unsafe_auto_answers"],
    }


def compute_all(records, decisions_logged: int, database_logged: int | None = -1) -> dict:
    return {
        "labelled_tickets": len(_labelled(records)),
        "volume": volume(records),
        "business": business(records),
        "routing": routing(records),
        "technical": {
            "intent": classification(records, "intent"),
            "urgency": classification(records, "urgency"),
            **retrieval(records),
            **latency(records),
        },
        "governance": governance(records, decisions_logged, database_logged),
        "splits": {
            "all": headline(records),
            "seen_in_development": headline([r for r in records if r["seen"]]),
            "novel": headline([r for r in records if not r["seen"]]),
        },
        "segments": segments(records),
    }
