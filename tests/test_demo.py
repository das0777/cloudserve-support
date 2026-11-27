"""The video demo must keep working: the engineered guardrail case is always blocked, and the
escalation case escalates (offline; no model needed for either)."""
from evaluation import demo


def test_guardrail_demo_is_blocked_by_the_real_validator(capsys):
    demo.run_guardrail()
    out = capsys.readouterr().out
    assert "ACTION:   ESCALATE" in out and "forbidden_claims" in out and "BLOCK" in out


def test_escalation_demo_escalates_on_policy(capsys):
    demo.run_real(demo.ESCALATION_TICKET, "ESCALATION")
    out = capsys.readouterr().out
    assert "ACTION:   ESCALATE" in out and "security incident" in out
