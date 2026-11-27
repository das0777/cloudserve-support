"""B-06, FR-02: intent and urgency classifier. T-03, T-04, T-05."""
import json
import time
from dataclasses import replace

import numpy as np
import pytest

from cloudserve import classify as K
from cloudserve.config import DATA_DIR, load_settings
from cloudserve.ingest import Ticket, ingest
from cloudserve.pipeline import Pipeline
from evaluation import classifier_study as S
from evaluation.harness import body_key

DEV = json.loads((DATA_DIR / "development_tickets.json").read_text(encoding="utf-8"))
INTENTS = {t["labels"]["intent"] for t in DEV}
URGENCIES = {"low", "medium", "high"}


@pytest.fixture(scope="module")
def clf():
    return K.Classifier(load_settings()).load_or_train()


def test_t03_output_schema_on_20_tickets(clf):
    val = json.loads((DATA_DIR / "validation_tickets.json").read_text(encoding="utf-8"))[:20]
    for t in val:
        c = clf.classify(f"{t['subject']}\n\n{t['body']}")
        assert c.intent in INTENTS and c.urgency in URGENCIES
        assert 0.0 <= c.intent_confidence <= 1.0 and 0.0 <= c.urgency_confidence <= 1.0
        assert len(c.intent_alternatives) == K.N_ALTERNATIVES
        assert all(a["intent"] in INTENTS and a["intent"] != c.predicted_intent
                   for a in c.intent_alternatives)
        assert [a["confidence"] for a in c.intent_alternatives] == \
            sorted((a["confidence"] for a in c.intent_alternatives), reverse=True)


@pytest.mark.parametrize("text", ["", "   ", "!!!", "12345 678", "a", "?? ok"])
def test_t05_garbage_falls_back_to_unclear(clf, text):
    c = clf.classify(text)
    assert c.intent == "unclear_request" and c.fallback and c.fallback_reason


def test_t05_low_confidence_falls_back(clf):
    strict = K.Classifier(replace(clf.settings, intent_floor=1.01))
    strict.models, strict.model_id = clf.models, clf.model_id
    c = strict.classify("my webhooks stopped arriving")
    assert c.intent == "unclear_request" and c.fallback
    assert c.predicted_intent == "webhook_issue"         # the guess is kept for the handoff


def test_known_tickets(clf):
    assert clf.classify("our webhooks are not being delivered").intent == "webhook_issue"
    assert clf.classify("I think someone accessed our account without permission, "
                        "we saw logins from an unknown country").intent == "security_incident"


def test_deterministic(clf):
    t = "builds that worked last week now fail during dependency resolution"
    assert clf.classify(t) == clf.classify(t)


def test_saved_model_reused_and_loads_fast(clf):
    t = time.time()
    again = K.Classifier(clf.settings).load_or_train()
    assert again.model_id == clf.model_id
    assert time.time() - t < 2.0                         # B-06: loads in under 2 s


def test_model_trained_on_development_only():
    assert K.TRAIN_PATH.name == "development_tickets.json"


def test_fingerprint_changes_with_training_labels():
    texts, labels = ["a b", "c d"], {"intent": ["x", "y"], "urgency": ["low", "low"]}
    flipped = {"intent": ["y", "x"], "urgency": ["low", "low"]}
    assert K.fingerprint(texts, labels, "m") != K.fingerprint(texts, flipped, "m")


# -- T-04 calibration, grouped cross-validation on the development set ------------------

@pytest.fixture(scope="module")
def cv_reports():
    texts, labels = K.load_training()
    keys = [body_key(t.split("\n\n", 1)[-1]) for t in texts]
    gid = {k: i for i, k in enumerate(dict.fromkeys(keys))}
    groups = np.array([gid[k] for k in keys])
    X = K.embed(texts)
    out = {}
    for head in K.HEADS:
        P, classes = S.grouped_cv_proba(X, np.array(labels[head]), groups, head)
        out[head] = S.head_report(labels[head], P, classes)
    return out


@pytest.mark.parametrize("head", list(K.HEADS))
def test_t04_calibration_error_within_5_points(cv_reports, head):
    assert cv_reports[head]["expected_calibration_error"] <= 0.05


@pytest.mark.parametrize("head", list(K.HEADS))
def test_t04_never_overconfident_by_more_than_5_points(cv_reports, head):
    """T-04 as accepted by the owner (D-08): no bucket's stated confidence may exceed its
    actual accuracy by more than 5 points. Under-confidence is allowed: it only makes the
    router escalate more, never answer wrongly."""
    for row in cv_reports[head]["calibration"]:
        if row["n"] >= S.MIN_BUCKET:
            assert row["gap"] >= -0.05, row


def test_intent_beats_95_percent_grouped_cv(cv_reports):
    assert cv_reports["intent"]["accuracy"] >= 0.95


# -- pipeline integration --------------------------------------------------------------

def _ticket(body):
    [t] = ingest([{"ticket_id": "T-1", "channel": "chat", "subject": "", "body": body}])
    assert isinstance(t, Ticket)
    return t


def test_pipeline_records_classification(clf):
    d = Pipeline(clf.settings, classifier=clf).process(_ticket("our webhooks are not being delivered"))
    assert d.intent == "webhook_issue" and d.intent_confidence > 0.5
    assert d.urgency in URGENCIES and len(d.intent_alternatives) == K.N_ALTERNATIVES
    assert d.components["classifier"]["model"] == clf.model_id


def test_escalation_handoff_carries_classification(clf):
    d = Pipeline(clf.settings, classifier=clf).process(
        _ticket("someone logged into our account from another country, we did not do this"))
    assert d.action == "escalate"
    assert d.handoff["intent"]["predicted"] == "security_incident"
    assert d.handoff["urgency"]["predicted"] in URGENCIES


def test_classifier_failure_escalates_with_reason(clf):
    class Broken(K.Classifier):
        def classify(self, text):
            raise RuntimeError("model exploded")
    d = Pipeline(clf.settings, classifier=Broken(clf.settings)).process(_ticket("webhooks failing"))
    assert d.action == "escalate" and d.intent == "unclear_request"
    assert "classifier unavailable" in d.degraded and "model exploded" in d.handoff["uncertainty"]


def test_intent_accuracy_shows_in_harness(tmp_path):
    from evaluation import harness
    m = harness.run(DATA_DIR / "validation_tickets.json", tmp_path, quiet=True)
    assert m["technical"]["intent"]["accuracy"] >= 0.85
    causes = " ".join(m["volume"]["degraded"])
    assert "classifier" not in causes and "retrieval" not in causes   # provider may be down
