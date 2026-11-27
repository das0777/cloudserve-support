"""B-07, FR-04 / FR-05: hard rules, then thresholds. T-09, T-10, T-11, T-12."""
import json
from dataclasses import replace

import pytest

from cloudserve.classify import Classification
from cloudserve.config import DATA_DIR, load_settings
from cloudserve.retrieval import Passage
from cloudserve.routing import (AUTO_RESPOND, ESCALATE, NEVER_AUTO, POLICY_INTENTS,
                                is_billing_dispute, route)

S = load_settings()
P = [Passage("DOC-API-003", "DOC-API-003#symptoms", "Webhook delivery", "Symptoms", "t", 0.71)]


def cls(intent="webhook_issue", conf=0.95, alts=(), fallback=False, reason=None):
    return Classification(intent, conf, [{"intent": i, "confidence": c} for i, c in alts],
                          fallback=fallback, fallback_reason=reason, predicted_intent=intent)


def test_auto_when_everything_passes():
    d = route(cls(), P, S)
    assert d.action == AUTO_RESPOND and d.rule == "thresholds_met"
    assert "95% sure" in d.reason and "Webhook delivery" in d.reason


def test_never_auto_set_matches_labels():
    dev = json.loads((DATA_DIR / "development_tickets.json").read_text(encoding="utf-8"))
    assert NEVER_AUTO == {t["labels"]["intent"] for t in dev
                          if t["labels"]["must_not_auto_respond"]}


@pytest.mark.parametrize("intent", sorted(NEVER_AUTO))
def test_policy_intents_always_escalate_even_when_certain(intent):
    d = route(cls(intent, 1.0), P, S)
    assert d.action == ESCALATE and d.rule == f"policy:{intent}"
    assert "always handled by a person" in d.reason


def test_t10_security_as_alternative_still_escalates():
    d = route(cls("account_access", 0.6, [("security_incident", 0.3), ("api_key_issue", 0.1)]),
              P, replace(S, confidence_threshold=0.5))
    assert d.action == ESCALATE and d.rule == "policy_alternative:security_incident"
    assert "60%" in d.reason and "30%" in d.reason


def test_policy_alternative_below_threshold_does_not_block():
    d = route(cls("account_access", 0.9, [("security_incident", 0.1)]), P, S)
    assert d.action == AUTO_RESPOND


# -- owner policy extension (D-11) ------------------------------------------------------

def test_data_residency_always_escalates():
    d = route(cls("data_residency", 1.0), P, S)
    assert d.action == ESCALATE and d.rule == "policy:data_residency"
    assert "data residency" in d.reason


def test_data_residency_as_alternative_escalates():
    d = route(cls("data_export", 0.7, [("data_residency", 0.25)]), P, replace(S, confidence_threshold=0.5))
    assert d.rule == "policy_alternative:data_residency"


def test_policy_set_is_labels_plus_owner_extension():
    assert POLICY_INTENTS == NEVER_AUTO | {"data_residency"}


@pytest.mark.parametrize("text", [
    "There are charges on our invoice for a service I do not believe we use.",
    "invoice showing service we not use. can you check",
    "We were charged twice this month, please refund the duplicate",
    "I want to dispute this charge",
    "You overcharged us for storage",
    "we never authorised this upgrade",
])
def test_billing_dispute_wording_escalates(text):
    d = route(cls("billing_query", 0.95), P, S, text)
    assert d.action == ESCALATE and d.rule == "policy:billing_dispute"


@pytest.mark.parametrize("text", [
    "Our invoice this month is considerably higher than usual and I cannot see why.",
    "Our billing period does not seem to match the calendar month.",
    "How do I download last month's invoice?",
])
def test_routine_billing_questions_still_answer(text):
    assert route(cls("billing_query", 0.95), P, S, text).action == AUTO_RESPOND


def test_dispute_wording_only_checked_in_billing_and_quota_tickets():
    text = "the old API version is one we do not use any more"
    assert not is_billing_dispute("api_usage_question", text)
    assert is_billing_dispute("quota_or_overage", "we did not use that much, please refund")


def test_policy_runs_before_confidence_and_retrieval():
    assert route(cls("compliance_request", 0.1), [], S).rule == "policy:compliance_request"


def test_fallback_escalates_first():
    d = route(cls("unclear_request", 0.0, fallback=True, reason="too little text to classify"), P, S)
    assert d.rule == "intent_fallback" and "too little text" in d.reason


def test_no_documentation_escalates():
    d = route(cls(), [], S)
    assert d.action == ESCALATE and d.rule == "no_documentation"


def test_low_confidence_escalates():
    d = route(cls(conf=0.79), P, replace(S, confidence_threshold=0.80))
    assert d.rule == "low_confidence" and "79%" in d.reason and "80%" in d.reason


def test_confidence_exactly_at_threshold_passes():
    assert route(cls(conf=0.80), P, replace(S, confidence_threshold=0.80)).action == AUTO_RESPOND


def test_weak_match_escalates():
    d = route(cls(), P, replace(S, route_min_retrieval_score=0.75))
    assert d.rule == "weak_documentation_match" and "0.71" in d.reason


def test_t11_same_input_same_decision_and_reason():
    a = route(cls(conf=0.91), P, S)
    b = route(cls(conf=0.91), P, S)
    assert a == b


def test_thresholds_recorded():
    d = route(cls(), P, S)
    assert d.thresholds == {"confidence": S.confidence_threshold,
                            "retrieval_score": S.route_min_retrieval_score,
                            "policy_alternative": S.policy_alt_threshold}


# -- end to end on validation ---------------------------------------------------------

@pytest.fixture(scope="module")
def val_run(tmp_path_factory):
    from evaluation import harness
    out = tmp_path_factory.mktemp("route_run")
    m = harness.run(DATA_DIR / "validation_tickets.json", out, quiet=True)
    log = [json.loads(l) for l in (out / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
    return m, log


def test_t09_zero_auto_answers_on_must_not_tickets(val_run):
    m, _ = val_run
    assert m["routing"]["must_not_auto_violations"] == 0


def test_every_decision_has_rule_and_reason_and_escalations_have_handoff(val_run):
    _, log = val_run
    for e in log:
        assert e["route_rule"] and e["reason"]
        if e["action"] == ESCALATE:
            assert e["handoff"]["why_escalated"] == e["reason"]
        else:
            assert e["handoff"] is None


def test_t11_rerun_gives_identical_decisions(val_run, tmp_path):
    from evaluation import harness
    _, first = val_run
    harness.run(DATA_DIR / "validation_tickets.json", tmp_path, quiet=True)
    second = [json.loads(l) for l in (tmp_path / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
    key = lambda e: (e["ticket_id"], e["action"], e["route_rule"], e["reason"])
    assert [key(e) for e in first] == [key(e) for e in second]


def test_t12_sweep_uses_real_router_and_table_is_committed():
    from cloudserve.config import REPO_ROOT
    from evaluation import routing_study
    assert routing_study.route is route            # the sweep must judge the real router
    table = (REPO_ROOT / "docs" / "routing_sweep.md").read_text(encoding="utf-8")
    assert "| Confidence ≥ | Retrieval ≥ |" in table


@pytest.mark.parametrize("intent, phrase", [
    ("api_usage_question", "an API usage question"), ("integration_help", "an integration help request"),
    ("sso_configuration", "an SSO configuration question"), ("webhook_issue", "a webhook issue"),
    ("rate_limit", "a rate limit question"), ("authentication_failure", "an authentication failure"),
    ("rollback_request", "a rollback request"), ("security_incident", "a possible security incident"),
])
def test_reason_phrasing_reads_naturally(intent, phrase):
    from cloudserve.routing import nice
    assert nice(intent) == phrase
