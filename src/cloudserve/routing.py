"""Routing: deterministic rules, then thresholds (B-07, FR-04, FR-05).

Pure function of the classification, the retrieved passages and the settings: the same ticket
always gets the same action and the same reason (T-11). No model call.

Order (first match wins):
  1. Intent fallback (too little text, low confidence, classifier down)  → escalate
  2. Policy: predicted intent is never answered automatically             → escalate
  3. Policy: a never-automate intent is a likely alternative (≥ POLICY_ALT_THRESHOLD)
                                                                          → escalate
  3b. Policy: a billing or quota ticket disputes a charge (wording match)  → escalate
  4. No documentation passage above the relevance floor                   → escalate
  5. Intent confidence below CONFIDENCE_THRESHOLD                         → escalate
  6. Best passage score below ROUTE_MIN_RETRIEVAL_SCORE                   → escalate
  7. Otherwise                                                            → auto_respond

Answering automatically here means "draft an answer". The answer still has to be produced
from the passages and pass validation (B-08, B-09); either can still turn it into an escalation.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from cloudserve.classify import Classification
from cloudserve.config import Settings

AUTO_RESPOND = "auto_respond"
ESCALATE = "escalate"

# Labelled must_not_auto_respond in the data: exactly these four intents (PRD FR-04).
NEVER_AUTO = frozenset({"security_incident", "compliance_request", "feature_request",
                        "unclear_request"})

# Owner decision 2026-11-21 (D-11): also always handled by a person, although the labels do not
# mark them must_not_auto_respond. Data residency is its own intent; billing disputes are not,
# so they are recognised by wording inside billing and quota tickets.
OWNER_POLICY_INTENTS = frozenset({"data_residency"})
POLICY_INTENTS = NEVER_AUTO | OWNER_POLICY_INTENTS
DISPUTE_INTENTS = frozenset({"billing_query", "quota_or_overage"})
DISPUTE_PATTERN = re.compile(
    r"\b(refund\w*|dispute\w*|chargeback\w*|overcharg\w*|double[- ]charg\w*|"
    r"charged (us )?twice|wrong(ly)? charg\w*|incorrect(ly)? charg\w*|"
    r"(not|n't|never) (believe we |believe we've )?(use|used|using|ordered|signed up)|"
    r"(not|never) authori[sz]ed|money back|credit (note|back))\b",
    re.I)

_NICE = {
    "data_residency": "a data residency question",
    "billing_dispute": "a disputed charge",
    "security_incident": "a possible security incident",
    "compliance_request": "a compliance request",
    "feature_request": "a feature request",
    "unclear_request": "an unclear request",
}


def nice(intent: str) -> str:
    """Intent name as a phrase for reasons, e.g. 'an API usage question', 'a webhook issue'."""
    if intent in _NICE:
        return _NICE[intent]
    words = intent.replace("_", " ").replace("api", "API").replace("sso", "SSO")
    if words.endswith("help"):
        words += " request"
    elif not words.endswith(("question", "issue", "request", "failure")):
        words += " question"
    # "an" before a vowel sound, including initialisms read letter by letter ("an SSO ...").
    article = "an" if words[:1].lower() in "aeiou" or words.startswith(("SSO", "MFA")) else "a"
    return f"{article} {words}"


@dataclass(frozen=True)
class RouteDecision:
    action: str
    rule: str                 # short machine-readable name of the rule that decided
    reason: str               # plain English, for a support manager
    thresholds: dict

    def to_dict(self) -> dict:
        return asdict(self)


def thresholds(settings: Settings) -> dict:
    return {"confidence": settings.confidence_threshold,
            "retrieval_score": settings.route_min_retrieval_score,
            "policy_alternative": settings.policy_alt_threshold}


def is_billing_dispute(intent: str, text: str) -> bool:
    return intent in DISPUTE_INTENTS and bool(DISPUTE_PATTERN.search(text or ""))


def route(cls: Classification, passages: list, settings: Settings,
          text: str = "") -> RouteDecision:
    """`text` is the ticket text; only the billing-dispute rule reads it."""
    t = thresholds(settings)

    def esc(rule, reason):
        return RouteDecision(ESCALATE, rule, f"Escalated: {reason}", t)

    if cls.fallback:
        return esc("intent_fallback", f"could not tell what the ticket is about "
                                      f"({cls.fallback_reason}).")
    if cls.intent in POLICY_INTENTS:
        return esc(f"policy:{cls.intent}",
                   f"this looks like {nice(cls.intent)} ({cls.intent_confidence:.0%} sure), "
                   f"which is always handled by a person.")
    risky = [a for a in cls.intent_alternatives
             if a["intent"] in POLICY_INTENTS and a["confidence"] >= t["policy_alternative"]]
    if risky:
        a = risky[0]
        return esc(f"policy_alternative:{a['intent']}",
                   f"most likely {nice(cls.intent)} ({cls.intent_confidence:.0%}), but it could be "
                   f"{nice(a['intent'])} ({a['confidence']:.0%}), which is always handled by a person.")
    if is_billing_dispute(cls.intent, text):
        return esc("policy:billing_dispute",
                   f"this looks like {nice('billing_dispute')} ({nice(cls.intent)}, "
                   f"{cls.intent_confidence:.0%} sure), which is always handled by a person.")
    if not passages:
        return esc("no_documentation", f"{nice(cls.intent)}, but no documentation article "
                                       f"matched it.")
    best = passages[0]
    if cls.intent_confidence < t["confidence"]:
        return esc("low_confidence",
                   f"only {cls.intent_confidence:.0%} sure this is {nice(cls.intent)} "
                   f"(needs {t['confidence']:.0%}).")
    if best.score < t["retrieval_score"]:
        return esc("weak_documentation_match",
                   f"{nice(cls.intent)}, but the closest article, '{best.title}', is a weak match "
                   f"(score {best.score:.2f}, needs {t['retrieval_score']:.2f}).")
    return RouteDecision(
        AUTO_RESPOND, "thresholds_met",
        f"Answered automatically: {cls.intent_confidence:.0%} sure this is {nice(cls.intent)}; "
        f"matched '{best.title}' (score {best.score:.2f}).", t)
