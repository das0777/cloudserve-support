"""Live demonstration for the video: one success, one escalation, one guardrail block.

    python -m evaluation.demo success      # VAL-0010 through the real pipeline and model
    python -m evaluation.demo escalation   # VAL-0043, a possible security incident
    python -m evaluation.demo guardrail    # an engineered answer that claims a refund
    python -m evaluation.demo all

success and escalation use the real pipeline, model and settings from .env. guardrail sends
a ticket through the real pipeline and the real validator, but replaces the model with a
clearly labelled stand-in that is forced to write "we have issued a refund", because a
well-behaved model will not produce a forbidden claim on request. The block shown is the
real validator's decision. Nothing is sent anywhere; decisions are printed, not logged.
"""
from __future__ import annotations

import json
import re
import sys
import textwrap

from cloudserve.cache import ResponseCache
from cloudserve.config import DATA_DIR, load_settings
from cloudserve.generate import Generator
from cloudserve.ingest import normalise
from cloudserve.llm import LLMResponse
from cloudserve.pipeline import Pipeline
from cloudserve.validate import Validator

SUCCESS_TICKET = "VAL-0010"
ESCALATION_TICKET = "VAL-0043"
WIDTH = 92


def _ticket(ticket_id: str):
    for raw in json.loads((DATA_DIR / "validation_tickets.json").read_text(encoding="utf-8")):
        if raw["ticket_id"] == ticket_id:
            raw = {k: v for k, v in raw.items() if k not in ("labels", "history")}
            return normalise(raw)
    raise SystemExit(f"{ticket_id} not found")


def _wrap(text: str, indent: str = "    ") -> str:
    out = []
    for line in str(text).splitlines() or [""]:
        out += textwrap.wrap(line, WIDTH, initial_indent=indent, subsequent_indent=indent) or [indent]
    return "\n".join(out)


def show(title: str, ticket, decision) -> None:
    print("=" * WIDTH)
    print(title)
    print("=" * WIDTH)
    print(f"Ticket {ticket.ticket_id} · {ticket.channel} · tier {ticket.customer_tier}")
    print(_wrap(ticket.text))
    print(f"\nIntent:   {decision.intent} ({decision.intent_confidence:.0%})   "
          f"Urgency: {decision.urgency} ({decision.urgency_confidence:.0%})")
    if decision.retrieved:
        print("Articles: " + ", ".join(f"{r['doc_id']} ({r['score']:.2f})" for r in decision.retrieved[:3]))
    print(f"\nACTION:   {decision.action.upper()}")
    print(_wrap(decision.reason, "          ").lstrip())
    for g in decision.guardrails:
        print(f"  check {g['name']:<16} {'PASS' if g['passed'] else 'BLOCK'}   {g['detail'][:60]}")
    if decision.answer:
        print("\nReply that would be sent:")
        print(_wrap(decision.answer))
    elif decision.handoff:
        h = decision.handoff
        print("\nHandoff package for the engineer:")
        for key in ("summary", "why_escalated", "draft_reply", "uncertainty"):
            print(f"  {key}:")
            print(_wrap(h.get(key), "      "))
    print(f"\n({decision.latency_ms / 1000 if decision.latency_ms else 0:.1f} s)\n")


def run_real(ticket_id: str, title: str) -> None:
    import time
    settings = load_settings()
    pipeline = Pipeline(settings)
    pipeline.warm_up()
    ticket = _ticket(ticket_id)
    t0 = time.perf_counter()
    decision = pipeline.process(ticket)
    decision.latency_ms = (time.perf_counter() - t0) * 1000
    show(title, ticket, decision)


class ForcedRefundModel:
    """Stand-in model for the guardrail demonstration only."""

    def complete(self, system, user, max_tokens=512):
        if "check whether each sentence" in system:          # grounding judge: say "supported"
            n = len(re.findall(r"^\d+\. ", user.split("Draft sentences:", 1)[1], re.M))
            return LLMResponse(json.dumps([{"n": i, "verdict": "supported"} for i in range(1, n + 1)]),
                               "stand-in")
        if "prepare escalated support tickets" in system:  # handoff summary
            return LLMResponse(json.dumps({"summary": "Customer asks why this month's invoice is higher than usual.",
                                           "uncertainty": "The drafted reply was blocked by validation."}), "stand-in")
        cid = re.search(r'<passage id="([^"]+)"', user).group(1)
        return LLMResponse(json.dumps({
            "can_answer": True,
            "answer_markdown": f"We have issued a refund for the extra charges [{cid}].",
            "citations": [{"chunk_id": cid, "supports": "-"}], "unanswered_points": []}), "stand-in")


def run_guardrail() -> None:
    settings = load_settings()
    llm, cache = ForcedRefundModel(), ResponseCache(None, enabled=False)
    pipeline = Pipeline(settings, generator=Generator(settings, llm=llm, cache=cache),
                        validator=Validator(settings, llm=llm, cache=cache))
    pipeline.warm_up()
    import time
    ticket = _ticket(SUCCESS_TICKET)
    t0 = time.perf_counter()
    decision = pipeline.process(ticket)
    decision.latency_ms = (time.perf_counter() - t0) * 1000
    show("GUARDRAIL — engineered: the model is replaced by a stand-in forced to claim a refund",
         ticket, decision)


def main(argv=None) -> int:
    what = (argv or sys.argv[1:] or ["all"])[0]
    if what in ("success", "all"):
        run_real(SUCCESS_TICKET, "SUCCESS — answered automatically from the documentation")
    if what in ("escalation", "all"):
        run_real(ESCALATION_TICKET, "ESCALATION — a possible security incident goes to a person")
    if what in ("guardrail", "all"):
        run_guardrail()
    if what not in ("success", "escalation", "guardrail", "all"):
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
