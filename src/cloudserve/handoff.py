"""Escalation handoff package (FR-08) and escalation queue (FR-10).

Every escalation, whatever caused it (policy, low confidence, no documentation, cannot answer,
blocked answer, provider failure, unreadable ticket, pipeline error), carries the same
package, and every field is filled: a value, or an explicit "none found" / reason (T-20).

    summary          2–3 sentences from PR-B4; without a model, the start of the ticket (T-21)
    summary_source   which of the two produced it
    why_escalated    the routing / generation / validation reason
    intent           predicted intent, confidence, the model's own guess, alternatives
    urgency          predicted urgency and confidence
    articles         documentation that matched, or "none found"
    draft_reply      a draft where sources were found, or why there is none
    uncertainty      what the system was unsure about (PR-B4, else the system's own notes)
    system_notes     the system's own notes, always (deterministic, from the pipeline)
    customer         channel, tier, region, received_at

The queue orders escalations by predicted urgency, then oldest first (FR-10, T-24).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from cloudserve import prompts
from cloudserve.cache import ResponseCache, cached_complete
from cloudserve.config import Settings
from cloudserve.ingest import Ticket
from cloudserve.llm import LLMClient, LLMError

PROMPT_ID = "PR-B4"
NONE_FOUND = "none found"
FALLBACK_CHARS = 200
URGENCY_RANK = {"high": 0, "medium": 1, "low": 2}
PACKAGE_FIELDS = ("summary", "summary_source", "why_escalated", "intent", "urgency",
                  "articles", "draft_reply", "uncertainty", "system_notes", "customer")


class SummaryJSON(BaseModel):
    summary: str
    uncertainty: str


@dataclass
class SummaryResult:
    summary: str | None = None
    uncertainty: str | None = None
    source: str = ""
    calls: int = 0
    cached: int = 0
    error_kind: str | None = None


def fallback_summary(ticket: Ticket | None, raw_text: str = "") -> str:
    """No-model summary: the start of the ticket, cut at a word boundary."""
    if ticket is not None:
        text = f"{ticket.subject}: {ticket.body}" if ticket.subject and ticket.body \
            else (ticket.subject or ticket.body)
    else:
        text = raw_text
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "Ticket has no readable text."
    if len(text) <= FALLBACK_CHARS:
        return text
    cut = text[:FALLBACK_CHARS].rsplit(" ", 1)[0]
    return cut + " …"


def _pct(x) -> str:
    try:
        return f"{float(x):.0%}"
    except (TypeError, ValueError):
        return "n/a"


class HandoffWriter:
    VERSION = "1.0"

    def __init__(self, settings: Settings, llm: LLMClient | None = None,
                 cache: ResponseCache | None = None, prompt: prompts.Prompt | None = None):
        self.settings = settings
        self.llm = llm
        self.cache = cache or ResponseCache(settings.chroma_path.parent / "cache" / "llm",
                                            enabled=settings.llm_cache)
        self.prompt = prompt or prompts.load(PROMPT_ID)

    @property
    def prompt_ref(self) -> str:
        return f"{self.prompt.id} v{self.prompt.version}"

    def summarise(self, ticket: Ticket, intent: dict, urgency: dict, reason: str,
                  articles) -> SummaryResult:
        """PR-B4, or the fallback. Never raises."""
        out = SummaryResult()
        if not self.settings.handoff_summary or self.llm is None:
            out.source = "fallback (model summary turned off)"
            return out
        alts = ", ".join(f"{a['intent']} ({_pct(a['confidence'])})"
                         for a in intent.get("alternatives") or []) or "none"
        titles = ("; ".join(a["title"] for a in articles)
                  if isinstance(articles, list) and articles else NONE_FOUND)
        e = prompts.escape_data
        system, user = self.prompt.render(
            channel=e(ticket.channel), tier=e(ticket.customer_tier), subject=e(ticket.subject),
            body=e(ticket.body), intent=e(intent.get("predicted") or "unknown"),
            intent_conf=_pct(intent.get("confidence")), alternatives=e(alts),
            urgency=e(urgency.get("predicted") or "unknown"),
            urgency_conf=_pct(urgency.get("confidence")), route_reason=e(reason),
            passage_titles=e(titles))
        try:
            raw, from_cache = cached_complete(self.llm, self.cache, self.prompt,
                                              self.settings.model_name, system, user)
            out.cached += from_cache
            out.calls += not from_cache
        except LLMError as exc:
            out.error_kind = exc.kind
            out.source = f"fallback (model unavailable: {exc.kind})"
            return out
        except Exception as exc:  # noqa: BLE001 - a summary must never sink the escalation
            out.error_kind = "error"
            out.source = f"fallback (summary step failed: {type(exc).__name__})"
            return out
        try:
            text = raw.strip()
            start, end = text.find("{"), text.rfind("}")
            parsed = SummaryJSON.model_validate_json(text[start:end + 1])
            if not parsed.summary.strip():
                raise ValueError("empty summary")
        except (ValueError, ValidationError):
            out.source = "fallback (model output unusable)"
            return out
        out.summary = parsed.summary.strip()
        out.uncertainty = parsed.uncertainty.strip() or None
        out.source = f"model {self.prompt_ref}"
        return out


def build_package(*, ticket: Ticket | None, reason: str, intent: dict | None = None,
                  urgency: dict | None = None, articles=None, draft: str | None = None,
                  draft_note: str | None = None, notes: list[str] | None = None,
                  writer: HandoffWriter | None = None, raw_text: str = "") -> tuple[dict, SummaryResult]:
    """The complete FR-08 package. `writer` None means no model summary (fallback)."""
    intent = intent or {"predicted": "unclear_request", "confidence": 0.0,
                        "model_guess": None, "alternatives": []}
    intent = {**intent, "alternatives": intent.get("alternatives") or NONE_FOUND}
    urgency = urgency or {"predicted": "unknown", "confidence": 0.0}
    articles = articles if articles else NONE_FOUND
    system_notes = " ".join(n for n in (notes or []) if n) or NONE_FOUND

    s = SummaryResult(source="fallback (no model summary for this escalation)")
    if writer is not None and ticket is not None:
        s = writer.summarise(ticket, {**intent, "alternatives": intent["alternatives"]
                                      if isinstance(intent["alternatives"], list) else []},
                             urgency, reason, articles)
    package = {
        "summary": s.summary or fallback_summary(ticket, raw_text),
        "summary_source": s.source,
        "why_escalated": reason,
        "intent": intent,
        "urgency": urgency,
        "articles": articles,
        "draft_reply": draft if draft else (draft_note or "none: no answer was drafted"),
        "uncertainty": s.uncertainty or system_notes,
        "system_notes": system_notes,
        "customer": {
            "channel": ticket.channel if ticket else "unknown",
            "tier": ticket.customer_tier if ticket else "unknown",
            "region": ticket.customer_region if ticket else "unknown",
            "received_at": (ticket.received_at if ticket else "") or "unknown",
        },
    }
    return package, s


def missing_fields(package: dict | None) -> list[str]:
    """Package fields that are absent or empty (T-20)."""
    if not isinstance(package, dict):
        return list(PACKAGE_FIELDS)
    return [f for f in PACKAGE_FIELDS if package.get(f) in (None, "", [], {})]


def escalation_queue(decisions: list[dict]) -> list[dict]:
    """Escalations ordered by predicted urgency (high first), then oldest first, then input
    order. Tickets without a timestamp go last within their urgency."""
    rows = []
    for i, d in enumerate(decisions):
        if d.get("action") != "escalate":
            continue
        h = d.get("handoff") or {}
        cust = h.get("customer") or {}
        received = cust.get("received_at") or "unknown"
        rows.append((URGENCY_RANK.get(d.get("urgency"), 3),
                     received if received != "unknown" else "￿", i, d, h, cust, received))
    rows.sort(key=lambda r: r[:3])
    return [{"position": n, "ticket_id": d["ticket_id"], "urgency": d.get("urgency"),
             "urgency_confidence": d.get("urgency_confidence"), "received_at": received,
             "intent": d.get("intent"), "channel": cust.get("channel", d.get("channel")),
             "customer_tier": cust.get("tier", "unknown"), "why_escalated": d.get("reason"),
             "summary": h.get("summary") or NONE_FOUND}
            for n, (_, _, _, d, h, cust, received) in enumerate(rows, 1)]
