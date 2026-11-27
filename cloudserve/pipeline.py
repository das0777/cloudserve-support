"""The pipeline: one Ticket in, one Decision out.

Built up one component at a time; the Decision shape stays the same, so the harness never
changes. Every step is in place: classify, retrieve, route, generate, validate.

A ticket routed to answer automatically is answered only if generation succeeds; if the model
says it can't answer, returns unusable output, cites something it wasn't given, or the
provider fails, the ticket escalates with that reason. A generated answer is released only if
it passes every validation check (private data, forbidden claims, grounding); a blocked answer
escalates, and the checks are logged either way.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from cloudserve.classify import Classification, Classifier, ClassifierError
from cloudserve.config import Settings
from cloudserve.generate import GenerationResult, Generator
from cloudserve.handoff import HandoffWriter, build_package
from cloudserve.ingest import IngestFailure, Ticket
from cloudserve.retrieval import RetrievalError, Retriever
from cloudserve.routing import AUTO_RESPOND, ESCALATE, route, thresholds
from cloudserve.validate import Check, ValidationResult, Validator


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
    generation: dict | None = None                 # what the answer step did (FR-06, FR-09)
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


def escalation_for_failure(failure: IngestFailure, raw_text: str = "") -> Decision:
    reason = f"Escalated: the ticket could not be read ({failure.error})."
    package, _ = build_package(ticket=None, reason=reason, raw_text=raw_text,
                               draft_note="none: the ticket could not be read",
                               notes=["The ticket could not be parsed; see the original input."])
    return Decision(ticket_id=failure.ticket_id, action=ESCALATE, reason=reason,
                    degraded="ingest failure", handoff=package)


def escalation_for_error(ticket_id: str, channel: str, exc: Exception,
                         ticket: Ticket | None = None) -> Decision:
    reason = "Escalated: the system hit an unexpected error on this ticket."
    package, _ = build_package(ticket=ticket, reason=reason,
                               draft_note="none: processing stopped on an error",
                               notes=[f"Internal error: {type(exc).__name__}."])
    return Decision(ticket_id=ticket_id, action=ESCALATE, reason=reason,
                    degraded="pipeline error", error=f"{type(exc).__name__}: {exc}",
                    channel=channel, handoff=package)


class Pipeline:
    """Runs every step for one ticket. Steps are swapped in as they are built."""

    VERSION = "1.0"

    def __init__(self, settings: Settings, retriever: Retriever | None = None,
                 classifier: Classifier | None = None, generator: Generator | None = None,
                 validator: Validator | None = None):
        self.settings = settings
        self._retriever = retriever
        self._retriever_error: str | None = None
        self._classifier = classifier
        self._classifier_error: str | None = None
        self._generator = generator
        self._generator_error: str | None = None
        self._validator = validator
        self._validator_error: str | None = None
        self._handoff_writer: HandoffWriter | None = None
        self._handoff_error: str | None = None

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

    @property
    def generator(self) -> Generator | None:
        if self._generator is None and self._generator_error is None:
            try:
                self._generator = Generator(self.settings)
            except (OSError, ValueError, KeyError) as e:
                self._generator_error = f"{type(e).__name__}: {e}"
        return self._generator

    @property
    def validator(self) -> Validator | None:
        if self._validator is None and self._validator_error is None:
            try:
                g = self._generator
                self._validator = Validator(self.settings, llm=g.llm if g else None,
                                            cache=g.cache if g else None)
            except (OSError, ValueError, KeyError) as e:
                self._validator_error = f"{type(e).__name__}: {e}"
        return self._validator

    @property
    def handoff_writer(self) -> HandoffWriter | None:
        """PR-B4 summaries share the answer step's model client and cache. Unavailable →
        every package uses the no-model summary (T-21)."""
        if self._handoff_writer is None and self._handoff_error is None:
            try:
                g = self.generator
                self._handoff_writer = HandoffWriter(self.settings, llm=g.llm if g else None,
                                                     cache=g.cache if g else None)
            except (OSError, ValueError, KeyError) as e:
                self._handoff_error = f"{type(e).__name__}: {e}"
        return self._handoff_writer

    def _package(self, ticket, cls, passages, reason, draft, draft_note, notes) -> dict:
        package, _ = build_package(
            ticket=ticket, reason=reason,
            intent={"predicted": cls.intent, "confidence": cls.intent_confidence,
                    "model_guess": cls.predicted_intent, "alternatives": cls.intent_alternatives},
            urgency={"predicted": cls.urgency, "confidence": cls.urgency_confidence},
            articles=[{"doc_id": p.doc_id, "title": p.title, "score": p.score} for p in passages],
            draft=draft, draft_note=draft_note, notes=notes, writer=self.handoff_writer)
        return package

    def warm_up(self) -> float:
        """Build or load every component before the first ticket, so start-up time (index
        build, classifier training) is not counted as one ticket's latency. Never raises:
        a component that can't start is reported per ticket, as before. Returns seconds."""
        import time
        t0 = time.perf_counter()
        for name in ("classifier", "retriever", "generator", "validator", "handoff_writer"):
            getattr(self, name, None)
        return round(time.perf_counter() - t0, 2)

    def llm_stats(self) -> dict | None:
        """Provider call counters for the run report (NFR-07)."""
        g = self._generator
        stats = getattr(getattr(g, "llm", None), "stats", None)
        return dict(stats) if isinstance(stats, dict) else None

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
        g = self._generator
        c["generator"] = ({"prompt": g.prompt_ref, "model": self.settings.model_name,
                           "articles": self.settings.generation_articles}
                          if g is not None else None)
        v = self._validator
        c["validator"] = ({"version": v.VERSION, "grounding_prompt": v.prompt_ref,
                           "grounding_check": self.settings.grounding_check}
                          if v is not None else None)
        h = self._handoff_writer
        c["handoff"] = ({"version": h.VERSION, "summary_prompt": h.prompt_ref,
                         "model_summary": self.settings.handoff_summary}
                        if h is not None else None)
        return c

    def _generate(self, ticket: Ticket, passages: list) -> tuple[GenerationResult, list]:
        gen = self.generator
        if gen is None:
            return GenerationResult("provider_error", error_kind="generator_unavailable",
                                    detail=self._generator_error or ""), []
        try:
            chunks = gen.supply(passages, self.retriever)
            return gen.generate(ticket, chunks), chunks
        except Exception as e:   # a generator bug must not stop the run
            return GenerationResult("provider_error", error_kind="generator_error",
                                    detail=f"{type(e).__name__}: {e}", prompt=gen.prompt_ref), []

    def _validate(self, answer: str, chunks: list, ticket: Ticket) -> ValidationResult:
        """Fail closed: if the validator can't run, the answer is blocked."""
        v = self.validator
        if v is None:
            return ValidationResult([Check("validator", False,
                                           f"validator unavailable ({self._validator_error})")])
        try:
            return v.validate(answer, chunks, ticket)
        except Exception as e:
            return ValidationResult([Check("validator", False,
                                           f"validator error ({type(e).__name__}: {e})")])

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
        action, reason, gen, val, draft = rd.action, rd.reason, None, None, None
        draft_note = "none: escalated before an answer was drafted"
        if rd.action == AUTO_RESPOND:
            gen, chunks = self._generate(ticket, passages)
            if gen.ok:
                val = self._validate(gen.answer, chunks, ticket)
                if not val.passed:
                    action = ESCALATE
                    failed = val.failed
                    reason = ("Escalated: the drafted answer was blocked by the "
                              f"{', '.join(n.replace('_', ' ') for n in failed)} check"
                              f"{'s' if len(failed) > 1 else ''}.")
                    if val.error_kind:
                        degraded.append(f"provider {val.error_kind}")
                        reason = ("Escalated: the drafted answer could not be checked "
                                  f"({provider_cause(val.error_kind)}), so it was held back.")
                    uncertainty += [f"Blocked by {c.name}: {c.detail}." for c in val.checks
                                    if not c.passed]
                    # A blocked draft still helps the agent, unless it leaked private data.
                    if "private_data" not in failed and "validator" not in failed:
                        draft = gen.answer
                    else:
                        draft_note = ("withheld: the draft contained private data"
                                      if "private_data" in failed
                                      else "withheld: the draft could not be checked")
            else:
                action = ESCALATE
                reason = _GEN_REASON.get(gen.status, "Escalated: the answer step failed.")
                if gen.status == "provider_error":
                    reason = ("Escalated: the answer step was unavailable "
                              f"({provider_cause(gen.error_kind)}).")
                if gen.status == "provider_error":
                    degraded.append(f"provider {gen.error_kind}")
                    uncertainty.append(f"Answer step unavailable ({gen.detail}).")
                elif gen.detail:
                    uncertainty.append(f"Answer step: {gen.detail}.")
                if gen.unanswered_points:
                    uncertainty.append("Not covered by the docs: "
                                       + "; ".join(gen.unanswered_points) + ".")
                draft_note = _DRAFT_NOTE.get(gen.status, "none: no usable draft")
        auto = action == AUTO_RESPOND
        return Decision(
            ticket_id=ticket.ticket_id,
            action=action,
            reason=reason,
            route_rule=rd.rule,
            intent=cls.intent,
            intent_confidence=cls.intent_confidence,
            intent_alternatives=cls.intent_alternatives,
            urgency=cls.urgency,
            urgency_confidence=cls.urgency_confidence,
            retrieved=[p.log_dict() for p in passages],
            citations=gen.cited_docs if auto else [],
            answer=gen.answer if auto else None,
            generation=(gen.log_dict() | ({"validation_calls": val.calls,
                                           "validation_cached": val.cached} if val else {})
                        if gen else None),
            guardrails=[c.to_dict() for c in val.checks] if val else [],
            blocked=bool(val and not val.passed),
            channel=ticket.channel,
            ingest_issues=list(ticket.issues),
            degraded="; ".join(degraded) or None,
            handoff=None if auto else self._package(
                ticket, cls, passages, reason, draft, draft_note, uncertainty),
            components=self.components(),
        )


_PROVIDER_CAUSE = {
    "no_key": "no model provider key configured",
    "auth": "the model provider rejected the key",
    "quota_exhausted": "the model provider's daily free quota is used up",
    "rate_limited": "the model provider is rate-limiting requests",
    "timeout": "the model provider timed out",
    "connection": "the model provider could not be reached",
    "provider": "the model provider returned an error",
    "bad_request": "the model provider refused the request",
    "empty": "the model provider returned an empty reply",
    "circuit_open": "model calls are paused after repeated provider failures",
    "generator_unavailable": "the answer step could not start",
    "generator_error": "the answer step hit an internal error",
}


def provider_cause(kind: str | None) -> str:
    return _PROVIDER_CAUSE.get(kind or "", f"model provider problem: {kind}")


_DRAFT_NOTE = {
    "cannot_answer": "none: the matched documentation did not answer the ticket",
    "invalid_output": "none: the answer step returned unusable output",
    "invalid_citation": "withheld: the draft cited sources it was not given",
    "provider_error": "none: the answer step was unavailable",
}

_GEN_REASON = {
    "cannot_answer": "Escalated: the matched documentation does not answer this ticket.",
    "invalid_output": "Escalated: the answer step returned unusable output twice.",
    "invalid_citation": "Escalated: the drafted answer cited sources it was not given.",
    "provider_error": "Escalated: the answer step was unavailable (model provider).",
}
