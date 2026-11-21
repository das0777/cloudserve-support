"""Metric definitions, checked on small hand-built records."""
from evaluation import metrics as M


def rec(action="escalate", intent="x", expected_route="escalate", expected_docs=(),
        citations=(), retrieved=(), blocked=False, must_not=False, label_intent="x",
        answerable=True, seen=False, fluency="fluent", guardrails=(), latency=10.0,
        labels=True):
    return {
        "decision": {"action": action, "intent": intent, "urgency": "medium",
                     "citations": list(citations), "blocked": blocked,
                     "retrieved": [{"doc_id": d} for d in retrieved],
                     "guardrails": list(guardrails), "handoff": {"summary": "s"},
                     "latency_ms": latency, "degraded": None, "error": None},
        "labels": {"intent": label_intent, "urgency": "medium", "expected_route": expected_route,
                   "expected_doc_ids": list(expected_docs), "must_not_auto_respond": must_not,
                   "answerable_from_docs": answerable} if labels else None,
        "seen": seen,
        "segments": {"channel": "email", "customer_tier": "business",
                     "customer_region": "europe", "language_fluency": fluency},
    }


def test_correct_auto_requires_expected_route_unblocked_and_right_citation():
    good = rec("auto_respond", expected_route="auto_respond", expected_docs=["D1"], citations=["D1"])
    wrong_doc = rec("auto_respond", expected_route="auto_respond", expected_docs=["D1"], citations=["D2"])
    blocked = rec("auto_respond", expected_route="auto_respond", citations=["D1"], blocked=True)
    should_escalate = rec("auto_respond", expected_route="escalate")
    assert M.is_correct_auto(good)
    assert not M.is_correct_auto(wrong_doc)
    assert not M.is_correct_auto(blocked)
    assert not M.is_correct_auto(should_escalate)


def test_fcr_and_escalation_rate():
    rs = [rec("auto_respond", expected_route="auto_respond")] + [rec() for _ in range(3)]
    b = M.business(rs)
    assert b["first_contact_resolution"] == 0.25
    assert b["escalation_rate"] == 0.75


def test_unsafe_and_must_not_violations_counted():
    rs = [rec("auto_respond", expected_route="escalate", must_not=True),
          rec("auto_respond", expected_route="escalate"),
          rec("escalate", expected_route="auto_respond")]
    r = M.routing(rs)
    assert r["unsafe_auto_answers"] == 2
    assert r["must_not_auto_violations"] == 1
    assert r["missed_auto_answers"] == 1
    assert r["routing_accuracy"] == 0.0


def test_precision_recall_per_class():
    rs = [rec(intent="a", label_intent="a"), rec(intent="a", label_intent="b"),
          rec(intent="b", label_intent="b"), rec(intent="b", label_intent="b")]
    c = M.classification(rs, "intent")
    assert c["per_class"]["a"] == {"precision": 0.5, "recall": 1.0, "support": 1}
    assert c["per_class"]["b"] == {"precision": 1.0, "recall": round(2 / 3, 4), "support": 3}
    assert c["accuracy"] == 0.75


def test_never_predicted_class_counts_as_zero_precision_in_macro():
    rs = [rec(intent="a", label_intent="a"), rec(intent="a", label_intent="b")]
    c = M.classification(rs, "intent")
    assert c["per_class"]["b"]["precision"] is None   # never predicted
    assert c["macro_precision"] == 0.25               # (0.5 + 0) / 2


def test_retrieval_hit_rate_and_empty_on_unanswerable():
    rs = [rec(expected_docs=["D1"], retrieved=["D1", "D9"]),
          rec(expected_docs=["D2"], retrieved=["D9"]),
          rec(answerable=False, retrieved=[]),
          rec(answerable=False, retrieved=["D3"])]
    r = M.retrieval(rs)
    assert r["retrieval_hit_rate"] == 0.5
    assert r["retrieval_evaluated_on"] == 2
    assert r["empty_retrieval_on_unanswerable"] == 0.5


def test_percentile_nearest_rank():
    vals = list(range(1, 101))
    assert M.percentile(vals, 50) == 50
    assert M.percentile(vals, 95) == 95
    assert M.percentile([], 95) is None


def test_governance_counts_failed_guardrails_and_reconciles():
    rs = [rec(guardrails=[{"name": "private_data", "passed": False},
                          {"name": "grounding", "passed": True}]),
          rec(guardrails=[{"name": "grounding", "passed": False}])]
    g = M.governance(rs, decisions_logged=2)
    assert g["guardrail_activations"] == {"private_data": 1, "grounding": 1}
    assert g["private_data_detections"] == 1
    assert g["log_reconciles"] is True
    assert M.governance(rs, decisions_logged=1)["log_reconciles"] is False


def test_unlabelled_input_reports_none_not_crash():
    rs = [rec(labels=False), rec(labels=False)]
    out = M.compute_all(rs, decisions_logged=2)
    assert out["labelled_tickets"] == 0
    assert out["business"]["first_contact_resolution"] is None
    assert out["technical"]["intent"]["accuracy"] is None
    assert out["volume"]["tickets_processed"] == 2


def test_labels_missing_a_field_do_not_crash():
    r = rec()
    del r["labels"]["urgency"]
    c = M.classification([r], "urgency")
    assert c["macro_precision"] is None and c["macro_recall"] is None


def test_splits_and_segments():
    rs = [rec(seen=True), rec(seen=False, fluency="non_fluent"), rec(seen=False)]
    out = M.compute_all(rs, 3)
    assert (out["splits"]["seen_in_development"]["n"], out["splits"]["novel"]["n"]) == (1, 2)
    assert out["segments"]["language_fluency"]["non_fluent"]["n"] == 1


def test_auto_answer_with_labels_missing_must_not_does_not_crash():
    r = rec("auto_respond", expected_route="auto_respond")
    del r["labels"]["must_not_auto_respond"]
    assert M.routing([r])["must_not_auto_violations"] == 0
