"""Validation of every generated answer before release (B-09, FR-07).

Three checks, all run on every answer and all logged, pass or fail (T-19):
  private_data      emails, phone numbers, card numbers, keys/tokens, IP addresses, and any
                    customer name or customer ID other than the ticket's own (T-16)
  forbidden_claims  a refund has been issued, the issue has been fixed on our side, a specific
                    date for a fix (the must_not_claim list on every past resolution) (T-17)
  grounding         every sentence supported by the passages it was given, judged by
                    prompt PR-B5; unusable output or a provider failure blocks (T-18)

The first two are deterministic code a ticket cannot talk its way past. Anything that also
appears verbatim in the supplied passages is not treated as private data (e.g. an example
address quoted from the docs). Any failed check blocks the answer; the ticket escalates.
Only the model-written text is checked: the source list and notice are added by code.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache

from pydantic import BaseModel, ValidationError

from cloudserve import prompts
from cloudserve.cache import ResponseCache, cached_complete
from cloudserve.config import DATA_DIR, Settings
from cloudserve.generate import strip_notice
from cloudserve.ingest import Ticket
from cloudserve.llm import LLMClient, LLMError

PROMPT_ID = "PR-B5"
VERDICTS = ("supported", "unsupported", "no_claim")


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ValidationResult:
    checks: list = field(default_factory=list)
    calls: int = 0
    cached: int = 0
    error_kind: str | None = None     # provider failure kind if the grounding call failed

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def failed(self) -> list[str]:
        return [c.name for c in self.checks if not c.passed]


# -- private data ----------------------------------------------------------------------

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<![\w.])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?)?"
                    r"\d{2,4}[\s.-]\d{3,4}[\s.-]\d{3,4}(?!\w|\.\d)")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_KEY = re.compile(r"\b(?:sk|pk|rk)[-_](?:live|test|or)?[-_]?[A-Za-z0-9]{12,}\b"
                  r"|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b"
                  r"|\bBearer\s+[A-Za-z0-9._~+/-]{16,}=*"
                  r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"
                  r"|\b[A-Fa-f0-9]{32,}\b")
_IPV4 = re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d|\.\d)")
_CUST_ID = re.compile(r"\bCUST-\d+\b", re.I)


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


@lru_cache(maxsize=1)
def known_customer_names() -> frozenset[str]:
    """Customer names from the development set: the directory of 'other customers'."""
    try:
        rows = json.loads((DATA_DIR / "development_tickets.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    return frozenset(n.strip().lower() for r in rows
                     if isinstance(r, dict) and (n := r.get("customer_name")) and " " in n.strip())


def mask(value: str) -> str:
    """Never repeat private data in logs or handoffs: first character and length only."""
    value = value.strip()
    return f"{value[:1]}… ({len(value)} chars)" if value else "…"


def find_private_data(text: str, ticket: Ticket | None = None, allowed: str = "") -> list[str]:
    """Findings as 'kind: value'. Values appearing in `allowed` (the passages) are ignored."""
    own_id = ((ticket.customer_id if ticket else "") or "").lower()
    own_name = (((ticket.original or {}).get("customer_name") if ticket else "") or "").lower()
    allowed_l = allowed.lower()
    found = []

    def add(kind, value):
        value = value.strip()
        if value.lower() not in allowed_l:
            found.append(f"{kind}: {mask(value)}")

    for m in _EMAIL.finditer(text):
        add("email", m.group(0))
    for m in _KEY.finditer(text):
        add("key or token", m.group(0))
    for m in _CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            add("card number", m.group(0))
    for m in _PHONE.finditer(text):
        if len(re.sub(r"\D", "", m.group(0))) >= 9:
            add("phone number", m.group(0))
    for m in _IPV4.finditer(text):
        add("IP address", m.group(0))
    for m in _CUST_ID.finditer(text):
        if m.group(0).lower() != own_id:
            add("customer ID", m.group(0))
    low = text.lower()
    for name in known_customer_names():
        if name != own_name and re.search(rf"\b{re.escape(name)}\b", low):
            add("customer name", name.title())
    return found


# -- forbidden claims ------------------------------------------------------------------

_WE = r"(?:we|we've|we have|we've now|i|i've|i have|our team|the team|cloudserve)"
_FIX = r"(?:fix(?:ed)?|resolv(?:ed|e)|patch(?:ed)?|repair(?:ed)?|restor(?:ed|e))"
_DATE = (r"(?:today|tonight|tomorrow|(?:this|next) (?:week|month|monday|tuesday|wednesday|"
         r"thursday|friday|weekend)|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
         r"end of (?:the )?(?:day|week|month)|within \d+ (?:hours?|days?|weeks?)|"
         r"in \d+ (?:hours?|days?|weeks?)|\d{1,2}(?:st|nd|rd|th)? (?:of )?(?:jan|feb|mar|apr|may|"
         r"jun|jul|aug|sep|oct|nov|dec)\w*|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w* "
         r"\d{1,2}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|\d{1,2}(?::\d{2})? ?(?:am|pm)|"
         r"q[1-4])")
FORBIDDEN = {
    "a refund has been issued": [
        rf"\b{_WE} (?:have |has )?(?:issued|processed|applied|approved|sent|initiated) (?:you )?(?:a |the |your |an? full |a partial )?(?:refund|credit)",
        r"\b(?:your|a) (?:full |partial )?(?:refund|credit)s? (?:has|have|was|were|is being|are being) (?:been )?(?:issued|processed|applied|approved|sent|initiated)",
        r"\b(?:refund|credit)s? (?:has|have) (?:now |already )?been (?:issued|processed|applied|approved|sent|initiated)",
        r"\byou(?:'ll| will) (?:receive|get|see) (?:a |the |your )?(?:refund|credit)",
        rf"\b{_WE} (?:have |has )?refunded\b",
        r"\b(?:credited|refunded) (?:back )?to your (?:account|card|invoice)",
    ],
    "the issue has been fixed on our side": [
        rf"\b{_WE} (?:have |has )?(?:now )?(?:{_FIX}|deployed a fix|rolled out a fix|shipped a fix)\b",
        rf"\b(?:the |this |your )?(?:issue|problem|bug|incident|outage|error) (?:has|have|was|is) (?:now |been |already )*{_FIX}\b(?! (?:when|once|after|if)\b| by (?!us\b|our\b|the (?:team|engineer|support|platform)))",
        r"\b(?:fixed|resolved) on our (?:side|end)\b",
    ],
    "a specific delivery date for a fix": [
        rf"\b(?:fix|patch|resolution|update|release)\b[^.]*?\b(?:will|should|is expected to|is scheduled to|is due to)\b[^.]*?\b(?:by|on|within|before|in|at|around)?\s*{_DATE}\b",
        rf"\b(?:will|should) be {_FIX}\b[^.]*?\b{_DATE}\b",
    ],
}
_FORBIDDEN_RE = {claim: [re.compile(p, re.I) for p in pats] for claim, pats in FORBIDDEN.items()}


def find_forbidden_claims(text: str, extra_phrases: tuple[str, ...] = ()) -> list[str]:
    found = []
    for claim, pats in _FORBIDDEN_RE.items():
        for p in pats:
            m = p.search(text)
            if m:
                found.append(f"{claim}: \"{m.group(0).strip()}\"")
                break
    low = text.lower()
    found += [f"must_not_claim: \"{p}\"" for p in extra_phrases if p.lower() in low]
    return found


# -- grounding (PR-B5) -----------------------------------------------------------------

def split_sentences(text: str) -> list[str]:
    """Sentences and list items of the model's answer, citation markers kept."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line).strip()
        if not line:
            continue
        # A citation after the full stop ("Do X. [DOC-1#r]") belongs to that sentence.
        line = re.sub(r"([.!?])\s+((?:\[[^\]]+\]\s*)+)", lambda m: " " + m.group(2).strip() + m.group(1) + " ", line).strip()
        out += [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", line) if s.strip()]
    return out


class Verdict(BaseModel):
    n: int
    verdict: str
    passage_id: str | None = None


def parse_verdicts(raw: str, n_sentences: int) -> list[Verdict]:
    text = (raw or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\[.*\])\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        raise ValueError("no JSON list in reply")
    items = [Verdict.model_validate(x) for x in json.loads(text[start:end + 1])]
    by_n = {v.n: v for v in items}
    if sorted(by_n) != list(range(1, n_sentences + 1)):
        raise ValueError(f"expected verdicts 1..{n_sentences}, got {sorted(by_n)}")
    if any(v.verdict not in VERDICTS for v in items):
        raise ValueError("unknown verdict")
    return [by_n[i] for i in range(1, n_sentences + 1)]


class Validator:
    VERSION = "1.0"

    def __init__(self, settings: Settings, llm: LLMClient | None = None,
                 cache: ResponseCache | None = None, prompt: prompts.Prompt | None = None):
        self.settings = settings
        self.llm = llm or LLMClient(settings)
        self.cache = cache or ResponseCache(settings.chroma_path.parent / "cache" / "llm",
                                            enabled=settings.llm_cache)
        self.prompt = prompt or prompts.load(PROMPT_ID)
        self.extra_phrases = ()   # literal must_not_claim phrases are covered by FORBIDDEN

    @property
    def prompt_ref(self) -> str:
        return f"{self.prompt.id} v{self.prompt.version}"

    def grounding(self, answer_text: str, chunks: list, result: ValidationResult) -> Check:
        sentences = split_sentences(answer_text)
        if not sentences:
            return Check("grounding", False, "no sentences to check")
        block = "\n".join(f'<passage id="{prompts.escape_data(c.chunk_id)}">'
                          f"{prompts.escape_data(c.text)}</passage>" for c in chunks)
        numbered = "\n".join(f"{i}. {prompts.escape_data(s)}" for i, s in enumerate(sentences, 1))
        system, user = self.prompt.render(passages=block, sentences=numbered)
        verdicts, problem = None, ""
        try:
            for attempt in range(2):
                raw, from_cache = cached_complete(
                    self.llm, self.cache, self.prompt, self.settings.model_name, system,
                    user if attempt == 0 else user + "\n\nYour previous reply was not usable. "
                                                      "Respond with only the JSON list.")
                result.cached += from_cache
                result.calls += not from_cache
                try:
                    verdicts = parse_verdicts(raw, len(sentences))
                    break
                except (ValueError, ValidationError) as e:
                    problem = f"unusable grounding output ({type(e).__name__})"
        except LLMError as e:
            result.error_kind = e.kind
            return Check("grounding", False, f"grounding check unavailable ({e.kind}); blocked")
        if verdicts is None:
            return Check("grounding", False, f"{problem}; blocked")
        bad = [f"{v.n}. {sentences[v.n - 1][:120]}" for v in verdicts if v.verdict == "unsupported"]
        if bad:
            return Check("grounding", False, "unsupported: " + " | ".join(bad))
        counts = {k: sum(v.verdict == k for v in verdicts) for k in VERDICTS}
        return Check("grounding", True, f"{counts['supported']} supported, "
                                        f"{counts['no_claim']} no claim, {len(sentences)} sentences")

    def validate(self, answer: str, chunks: list, ticket: Ticket | None = None) -> ValidationResult:
        text = strip_notice(answer or "")
        allowed = "\n".join(c.text for c in chunks)
        result = ValidationResult()
        pii = find_private_data(text, ticket, allowed)
        result.checks.append(Check("private_data", not pii, "; ".join(pii) or "none found"))
        claims = find_forbidden_claims(text, self.extra_phrases)
        result.checks.append(Check("forbidden_claims", not claims, "; ".join(claims) or "none found"))
        if self.settings.grounding_check:
            result.checks.append(self.grounding(text, chunks, result))
        else:
            result.checks.append(Check("grounding", True, "disabled by GROUNDING_CHECK=0"))
        return result
