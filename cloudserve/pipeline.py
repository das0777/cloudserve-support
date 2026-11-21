"""The pipeline: one Ticket in, one Decision out.

Built up one component at a time; the Decision shape stays the same, so the harness never
changes. Done so far: classify, retrieve, route. Still stubbed: generate, validate. A ticket
routed to answer automatically therefore has no answer text yet (nothing is sent anywhere;
this is an offline run), and FCR stays 0 until generation adds citations.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from cloudserve.classify import Classification, Classifier, ClassifierError
from cloudserve.config import Settings
from cloudserve.ingest import IngestFailure, Ticket
from cloudserve.retrieval import RetrievalError, Retriever

from cloudserve.routing import AUTO_RESPOND, ESCALATE, route, thresholds


@dataclass
class Decision:
    ticket_id: str
    action: str                                   # AUTO_RESPOND or ESCALATE
    reason: str                                   # plain English, for a support manager
    route_rule: str | None = None                 # which routing rule decided (FR-04/FR-05)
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

    VERSION = "0.4-route"

    def __init__(self, settings: Settings, retriever: Retriever | None = None,
                 classifier: Classifier | None = None):
        self.settings = settings
        self._retriever = retriever
        self._retriever_error: str | None = None
        self._classifier = classifier
        self._classifier_error: str | None = None

    # Components are built once on first use. If one can't be built, every ticket escalates
    # with that reason instead of the run failing (FR-12).
    @property
    def retriever(self) -> Retriever | None:
        if self._retriever is None and self._retriever_error is None:
            try:
                r = Retriever(self.settings)
                r.build()
                self._retriever = r
            except (RetrievalError, ValueError, OSError) as e:
                self._retriever_error = str(e)
        return self._retriever

    @property
    def classifier(self) -> Classifier | None:
        if self._classifier is None and self._classifier_error is None:
            try:
                self._classifier = Classifier(self.settings).load_or_train()
            except (ClassifierError, ValueError, OSError) as e:
                self._classifier_error = str(e)
        return self._classifier

    def components(self) -> dict:
        c = {"pipeline": self.VERSION}
        r, k = self._retriever, self._classifier
        if r is not None:
            c["retriever"] = {"version": r.VERSION, "strategy": r.strategy,
                              "index": r.collection_name, "top_k": self.settings.retrieval_top_k,
                              "min_score": r.min_score}
        if k is not None:
            c["classifier"] = {"version": k.VERSION, "model": k.model_id, "floor": k.floor}
        c["router"] = {"thresholds": thresholds(self.settings)}
        c["generator"] = "stub"
        return c

    def _classify(self, ticket: Ticket, degraded: list, uncertainty: list) -> Classification:
        clf = self.classifier
        error = self._classifier_error
        if clf is not None:
            try:
                return clf.classify(ticket.text)
            except ClassifierError as e:
                error = str(e)
            except Exception as e:          # a model bug must not stop the run
                error = f"{type(e).__name__}: {e}"
        degraded.append("classifier unavailable")
        uncertainty.append(f"Classifier unavailable ({error}); intent unknown.")
        return Classification("unclear_request", 0.0, fallback=True,
                              fallback_reason="classifier unavailable")

    def _retrieve(self, ticket: Ticket, degraded: list, uncertainty: list) -> list:
        retriever = self.retriever
        if retriever is None:
            degraded.append("retrieval unavailable")
            uncertainty.append(f"Documentation search unavailable: {self._retriever_error}")
            return []
        try:
            passages = retriever.retrieve(ticket.text)
        except RetrievalError as e:
            degraded.append("retrieval unavailable")
            uncertainty.append(f"Documentation search failed: {e}")
            return []
        if not passages:
            uncertainty.append("No documentation article matched this ticket.")
        return passages

    def process(self, ticket: Ticket) -> Decision:
        degraded, uncertainty = [], []
        cls = self._classify(ticket, degraded, uncertainty)
        if cls.fallback and cls.fallback_reason != "classifier unavailable":
            uncertainty.append(f"Intent unclear: {cls.fallback_reason}.")
        passages = self._retrieve(ticket, degraded, uncertainty)
        rd = route(cls, passages, self.settings, ticket.text)
        auto = rd.action == AUTO_RESPOND
        reason = rd.reason + (" (Answer generation not built yet; no reply drafted.)" if auto else "")
        return Decision(
            ticket_id=ticket.ticket_id,
            action=rd.action,
            reason=reason,
            route_rule=rd.rule,
            intent=cls.intent,
            intent_confidence=cls.intent_confidence,
            intent_alternatives=cls.intent_alternatives,
            urgency=cls.urgency,
            urgency_confidence=cls.urgency_confidence,
            retrieved=[p.log_dict() for p in passages],
            channel=ticket.channel,
            ingest_issues=list(ticket.issues),
            degraded="; ".join(degraded) or None,
            handoff=None if auto else {
                "summary": ticket.text[:200],
                "why_escalated": rd.reason,
                "intent": {"predicted": cls.intent, "confidence": cls.intent_confidence,
                           "model_guess": cls.predicted_intent,
                           "alternatives": cls.intent_alternatives},
                "urgency": {"predicted": cls.urgency, "confidence": cls.urgency_confidence},
                "articles": [{"doc_id": p.doc_id, "title": p.title, "score": p.score}
                             for p in passages] or "none found",
                "uncertainty": " ".join(uncertainty) or "none"},
            components=self.components(),
        )
