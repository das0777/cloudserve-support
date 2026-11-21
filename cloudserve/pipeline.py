"""The pipeline: one Ticket in, one Decision out.

Week-two day one: a stub. Every ticket escalates with a fallback handoff, so the harness,
metrics and log can be built and tested before the real components exist. Each component
(classify, retrieve, route, generate, validate) replaces one stub step as it lands; the
Decision shape stays the same, so the harness never changes.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from cloudserve.config import Settings
from cloudserve.ingest import IngestFailure, Ticket

AUTO_RESPOND = "auto_respond"
ESCALATE = "escalate"


@dataclass
class Decision:
    ticket_id: str
    action: str                                   # AUTO_RESPOND or ESCALATE
    reason: str                                   # plain English, for a support manager
    intent: str = "unclear_request"
    intent_confidence: float = 0.0
    intent_alternatives: list = field(default_factory=list)   # [{"intent", "confidence"}]
    urgency: str = "medium"
    urgency_confidence: float = 0.0
    retrieved: list = field(default_factory=list)  # [{"doc_id", "chunk_id", "score"}]
    citations: list = field(default_factory=list)  # doc_ids the answer cites
    answer: str | None = None
    guardrails: list = field(default_factory=list) # [{"name", "passed", "detail"}]
    blocked: bool = False                          # a guardrail stopped a generated answer
    handoff: dict | None = None                    # escalation package (FR-08)
    degraded: str | None = None                    # e.g. "provider timeout", "ingest failure"
    error: str | None = None                       # unexpected exception text, if any
    channel: str = "unknown"
    ingest_issues: list = field(default_factory=list)
    components: dict = field(default_factory=dict) # which version of each step ran
    latency_ms: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def escalation_for_failure(failure: IngestFailure) -> Decision:
    return Decision(
        ticket_id=failure.ticket_id,
        action=ESCALATE,
        reason=f"Escalated: the ticket could not be read ({failure.error}).",
        degraded="ingest failure",
        handoff={"summary": "Unreadable ticket; see original input.",
                 "uncertainty": "Ticket could not be parsed."},
    )


def escalation_for_error(ticket_id: str, channel: str, exc: Exception) -> Decision:
    return Decision(
        ticket_id=ticket_id,
        action=ESCALATE,
        reason="Escalated: the system hit an unexpected error on this ticket.",
        degraded="pipeline error",
        error=f"{type(exc).__name__}: {exc}",
        channel=channel,
    )


class Pipeline:
    """Runs every step for one ticket. Steps are swapped in as they are built."""

    VERSION = "0.1-stub"

    def __init__(self, settings: Settings):
        self.settings = settings

    def process(self, ticket: Ticket) -> Decision:
        return Decision(
            ticket_id=ticket.ticket_id,
            action=ESCALATE,
            reason="Escalated: automated answering is not built yet (stub pipeline).",
            channel=ticket.channel,
            ingest_issues=list(ticket.issues),
            handoff={"summary": ticket.text[:200], "uncertainty": "No classification yet."},
            components={"pipeline": self.VERSION},
        )
