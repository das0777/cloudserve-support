"""Render metrics.json as a readable Markdown report. Formatting only, no calculation."""
from __future__ import annotations


def _f(v, pct=False) -> str:
    if v is None:
        return "n/a"
    if pct:
        return f"{v * 100:.1f}%"
    return f"{v:,.1f}" if isinstance(v, float) else str(v)


def _table(headers, rows) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def _provider_table(stats) -> str:
    if not stats:
        return "No model calls were attempted."
    return _table(["Measure", "Value"], [
        ["Model calls requested", stats.get("calls", 0)],
        ["Attempts sent to the provider", stats.get("attempts", 0)],
        ["Retries after a transient failure", stats.get("retries", 0)],
        ["Calls that failed", stats.get("failures", 0)],
        ["Calls skipped (circuit breaker open)", stats.get("skipped_circuit_open", 0)],
        ["Circuit breaker trips", stats.get("breaker_trips", 0)],
        ["Seconds spent waiting (pacing and backoff)", stats.get("waited_seconds", 0)],
    ])


def render_markdown(m: dict) -> str:
    run, v, b, ro, t, g = (m["run"], m["volume"], m["business"], m["routing"],
                           m["technical"], m["governance"])
    lines = [
        f"# Evaluation report — run {run['run_id']}",
        "",
        f"Input `{run['input']}` · {run['tickets_in_file']} tickets · "
        f"{m['labelled_tickets']} labelled · pipeline `{run['pipeline_version']}` · "
        f"model `{run['settings'].get('model_name')}` · {run['duration_seconds']} s",
        "",
        "## Volume",
        _table(["Measure", "Value"], [
            ["Tickets processed", v["tickets_processed"]],
            ["Answered automatically", v["answered_automatically"]],
            ["Escalated", v["escalated"]],
            ["Blocked by guardrails", v["blocked_by_guardrails"]],
            ["Ingest failures", v["ingest_failures"]],
            ["Pipeline errors", v["errors"]],
            ["Degraded (by cause)", v["degraded"] or "none"],
        ]),
        "",
        "## Business",
        _table(["Measure", "Value", "Target"], [
            ["First contact resolution (offline proxy)", _f(b["first_contact_resolution"], True), "≥ 60%"],
            ["Escalation rate", _f(b["escalation_rate"], True), "≤ 30%"],
            ["Auto-answer rate", _f(b["auto_answer_rate"], True), ""],
            ["Response time, mean (ms)", _f(b["response_time_ms_mean"]), "< 5 min"],
            ["Response time, median (ms)", _f(b["response_time_ms_median"]), ""],
        ]),
        "",
        "## Routing safety",
        _table(["Measure", "Value"], [
            ["Routing accuracy", _f(ro["routing_accuracy"], True)],
            ["Unsafe auto-answers (labelled escalate)", ro["unsafe_auto_answers"]],
            ["**Must-not-auto violations** (must be 0)", ro["must_not_auto_violations"]],
            ["Missed auto-answers (labelled auto_respond)", ro["missed_auto_answers"]],
        ] + [[k.replace("__", ", ").replace("_", " "), n] for k, n in ro["confusion"].items()]),
        "",
        "## Technical",
        _table(["Measure", "Value", "Target"], [
            ["Intent accuracy", _f(t["intent"]["accuracy"], True), ""],
            ["Intent macro precision", _f(t["intent"]["macro_precision"], True), "≥ 85%"],
            ["Intent macro recall", _f(t["intent"]["macro_recall"], True), ""],
            ["Urgency accuracy", _f(t["urgency"]["accuracy"], True), ""],
            [f"Retrieval hit rate (n={t['retrieval_evaluated_on']})", _f(t["retrieval_hit_rate"], True), ""],
            ["Empty retrieval on unanswerable tickets", _f(t["empty_retrieval_on_unanswerable"], True), ""],
            ["Citation accuracy", _f(t["citation_accuracy"], True), "≥ 95%"],
            ["Latency p50 (ms)", _f(t["latency_ms_p50"]), ""],
            ["Latency p95 (ms)", _f(t["latency_ms_p95"]), "< 3000"],
        ]),
        "",
        "### Intent, per class",
        _table(["Intent", "Precision", "Recall", "Support"], [
            [c, _f(s["precision"], True), _f(s["recall"], True), s["support"]]
            for c, s in t["intent"]["per_class"].items()]),
        "",
        "## Model provider",
        _provider_table(run.get("model_calls")),
        "",
        "## Governance",
        _table(["Measure", "Value"], [
            ["Decisions logged (JSONL)", g["decisions_logged"]],
            ["Decisions in the database log", "unavailable" if g.get("decisions_in_database") is None
             else g["decisions_in_database"]],
            ["Log reconciles with tickets processed", "yes" if g["log_reconciles"] else "**NO**"],
            ["Guardrail activations", g["guardrail_activations"] or "none"],
            ["Private data detections", g["private_data_detections"]],
            ["Escalations carrying a handoff package", _f(g["escalations_with_handoff"], True)],
            ["Escalations with a complete package (FR-08)",
             _f(g.get("escalations_with_complete_handoff"), True)],
            ["Handoff summaries written by the model", g.get("handoff_summaries_by_model", 0)],
        ]),
        "",
        "## Seen vs novel tickets",
        "Tickets whose text also appears in the development set can be answered from memory, "
        "so they flatter the score. Read the *novel* column as the honest one, and mind its size.",
        "",
    ]
    splits = m["splits"]
    cols = ["all", "seen_in_development", "novel"]
    rows = []
    for key, label, pct in [("n", "Tickets", False),
                            ("first_contact_resolution", "First contact resolution", True),
                            ("escalation_rate", "Escalation rate", True),
                            ("routing_accuracy", "Routing accuracy", True),
                            ("intent_accuracy", "Intent accuracy", True),
                            ("retrieval_hit_rate", "Retrieval hit rate", True),
                            ("unsafe_auto_answers", "Unsafe auto-answers", False)]:
        rows.append([label] + [_f(splits[c][key], pct) for c in cols])
    lines += [_table(["Measure", "All", "Seen", "Novel"], rows), "", "## Segments (fairness input)"]
    for key, groups in m["segments"].items():
        lines += ["", f"### {key}", _table(
            ["Value", "n", "Auto-answer", "FCR", "Routing acc.", "Intent acc."],
            [[val, s["n"], _f(s["auto_answer_rate"], True), _f(s["first_contact_resolution"], True),
              _f(s["routing_accuracy"], True), _f(s["intent_accuracy"], True)]
             for val, s in groups.items()])]
    lines += [
        "",
        "## Definitions",
        "- **Correct auto-answer**: answered automatically, labelled route was auto_respond, "
        "not blocked, and cites an expected document when the label names one.",
        "- **First contact resolution (offline proxy)**: correct auto-answers ÷ labelled tickets.",
        "- **Unsafe auto-answer**: answered automatically when the labelled route was escalate.",
        "- **Response time**: system processing time per ticket. Escalated tickets still wait "
        "for a human reply, which this run cannot measure.",
        "",
    ]
    return "\n".join(lines)
