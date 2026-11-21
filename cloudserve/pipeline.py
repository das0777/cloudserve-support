"""The pipeline: one Ticket in, one Decision out.

Built up one component at a time; the Decision shape stays the same, so the harness never
changes. Done so far: retrieve. Still stubbed: classify, route, generate, validate, so every
ticket escalates, now with the retrieved articles in its handoff.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from cloudserve.config import Settings
from cloudserve.ingest import IngestFailure, Ticket
from cloudserve.retrieval import RetrievalError, Retriever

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

    VERSION = "0.2-retrieval"

    def __init__(self, settings: Settings, retriever: Retriever | None = None):
        self.settings = settings
        self._retriever = retriever
        self._retriever_error: str | None = None

    @property
    def retriever(self) -> Retriever | None:
        """Built once on first use. If the index can't be built, every ticket escalates
        with that reason instead of the run failing (FR-12)."""
        if self._retriever is None and self._retriever_error is None:
            try:
                r = Retriever(self.settings)
                r.build()
                self._retriever = r
            except (RetrievalError, ValueError, OSError) as e:
                self._retriever_error = str(e)
        return self._retriever

    def components(self) -> dict:
        c = {"pipeline": self.VERSION}
        r = self._retriever
        if r is not None:
            c["retriever"] = {"version": r.VERSION, "strategy": r.strategy,
                              "index": r.collection_name, "top_k": self.settings.retrieval_top_k,
                              "min_score": r.min_score}
        return c

    def process(self, ticket: Ticket) -> Decision:
        passages, degraded, uncertainty = [], None, ["No classification yet."]
        retriever = self.retriever
        if retriever is None:
            degraded = "retrieval unavailable"
            uncertainty.append(f"Documentation search unavailable: {self._retriever_error}")
        else:
            try:
                passages = retriever.retrieve(ticket.text)
            except RetrievalError as e:
                degraded = "retrieval unavailable"
                uncertainty.append(f"Documentation search failed: {e}")
        if retriever is not None and not passages and degraded is None:
            uncertainty.append("No documentation article matched this ticket.")
        return Decision(
            ticket_id=ticket.ticket_id,
            action=ESCALATE,
            reason="Escalated: automated answering is not built yet (classification and "
                   "routing still stubbed).",
            retrieved=[p.log_dict() for p in passages],
            channel=ticket.channel,
            ingest_issues=list(ticket.issues),
            degraded=degraded,
            handoff={"summary": ticket.text[:200],
                     "articles": [{"doc_id": p.doc_id, "title": p.title, "score": p.score}
                                  for p in passages] or "none found",
                     "uncertainty": " ".join(uncertainty)},
            components=self.components(),
        )
