"""Ingest (FR-01): turn tickets from any channel into one internal Ticket.

Design rules
- One Ticket type for all four channels. Channel quirks are handled here and nowhere else.
- Never raises on a bad ticket. A ticket that can be partly read becomes a Ticket with notes
  in `issues`; one that can't be read at all becomes an IngestFailure, so the harness can
  log it as an escalation and carry on (A9, A11).
- The original values are kept unchanged in `original` (FR-01: preserve original text).
- Labels and history are *not* copied into the Ticket. The pipeline must never see the
  answers it is graded against; the harness reads them separately by ticket_id.
- The customer's name stays in `original` only. It is not a field, so it doesn't drift into
  prompts by accident; the validator reads it from there to know whose name is allowed.

Usage
    python -m cloudserve.ingest data/development_tickets.json      # one ticket per channel
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

CHANNELS = ("email", "chat", "docs_comment", "forum")
CHANNEL_ALIASES = {
    "e-mail": "email", "mail": "email",
    "live_chat": "chat", "livechat": "chat", "live chat": "chat",
    "docs": "docs_comment", "documentation_comment": "docs_comment",
    "doc_comment": "docs_comment", "docs comment": "docs_comment",
    "community_forum": "forum", "community": "forum",
}
TIERS = ("enterprise", "business", "standard")
REGIONS = ("north_america", "europe", "asia_pacific", "latin_america")
FLUENCY = ("fluent", "non_fluent")

# Keys that belong to evaluation, never to the pipeline.
EVALUATION_KEYS = ("labels", "history")

MAX_TEXT_CHARS = 8000  # longer bodies are kept in `original` but truncated in `text`

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_SPACES = re.compile(r"[ \t ]+")
_BLANK_LINES = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class Ticket:
    ticket_id: str
    channel: str              # one of CHANNELS, or "unknown"
    subject: str              # cleaned; "" when absent (all chat tickets)
    body: str                 # cleaned
    text: str                 # what downstream components read: subject + body
    received_at: str          # ISO 8601 as given; "" if missing
    customer_id: str
    customer_tier: str        # one of TIERS, or "unknown"
    customer_region: str      # one of REGIONS, or "unknown"
    language_fluency: str     # one of FLUENCY, or "unknown"
    original: dict = field(repr=False)   # input fields exactly as received (minus labels/history)
    issues: tuple = ()        # notes about anything that had to be repaired

    def to_dict(self) -> dict:
        d = asdict(self)
        d["issues"] = list(self.issues)
        return d


@dataclass(frozen=True)
class IngestFailure:
    index: int                # position in the input file
    ticket_id: str            # best guess, or a generated id
    error: str


def clean_text(value: Any) -> str:
    """Coerce to str, normalise Unicode, drop control characters, tidy whitespace.

    Keeps newlines and every printable character (accents, emoji, CJK) intact.
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    value = unicodedata.normalize("NFC", value)
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = _CONTROL.sub("", value)
    value = _SPACES.sub(" ", value)
    value = "\n".join(line.strip() for line in value.split("\n"))
    value = _BLANK_LINES.sub("\n\n", value)
    return value.strip()


def _enum(value: Any, allowed: tuple, name: str, issues: list) -> str:
    v = clean_text(value).lower().replace("-", "_").replace(" ", "_")
    if v in allowed:
        return v
    issues.append(f"{name} {'missing' if not v else f'unrecognised: {value!r}'} -> unknown")
    return "unknown"


def _channel(value: Any, issues: list) -> str:
    v = clean_text(value).lower()
    if v in CHANNELS:
        return v
    if v in CHANNEL_ALIASES:
        issues.append(f"channel alias {value!r} -> {CHANNEL_ALIASES[v]}")
        return CHANNEL_ALIASES[v]
    issues.append(f"channel {'missing' if not v else f'unrecognised: {value!r}'} -> unknown")
    return "unknown"


def _fallback_id(raw: Any, index: int) -> str:
    digest = hashlib.sha1(repr(raw).encode("utf-8", "replace")).hexdigest()[:8]
    return f"UNKNOWN-{index:04d}-{digest}"


def normalise(raw: Any, index: int = 0) -> Ticket | IngestFailure:
    """Normalise one raw ticket. Returns IngestFailure instead of raising."""
    if not isinstance(raw, dict):
        return IngestFailure(index, _fallback_id(raw, index),
                             "not a JSON object (an unparseable line or a bare string)"
                             if isinstance(raw, str) else
                             f"ticket is a {type(raw).__name__}, expected an object")
    try:
        issues: list[str] = []
        original = {k: v for k, v in raw.items() if k not in EVALUATION_KEYS}

        ticket_id = clean_text(raw.get("ticket_id"))
        if not ticket_id:
            ticket_id = _fallback_id(raw, index)
            issues.append("ticket_id missing -> generated")

        subject = clean_text(raw.get("subject"))
        body = clean_text(raw.get("body"))
        if not body and not subject:
            issues.append("empty ticket: no subject and no body")
        elif not body:
            issues.append("empty body: using subject only")

        text = f"{subject}\n\n{body}" if subject and body else (subject or body)
        if len(text) > MAX_TEXT_CHARS:
            issues.append(f"text truncated from {len(text)} to {MAX_TEXT_CHARS} chars")
            text = text[:MAX_TEXT_CHARS]

        received_at = clean_text(raw.get("received_at"))
        if received_at:
            try:
                datetime.fromisoformat(received_at.replace("Z", "+00:00"))
            except ValueError:
                issues.append(f"received_at not ISO 8601: {received_at!r}")
        else:
            issues.append("received_at missing")

        return Ticket(
            ticket_id=ticket_id,
            channel=_channel(raw.get("channel"), issues),
            subject=subject,
            body=body,
            text=text,
            received_at=received_at,
            customer_id=clean_text(raw.get("customer_id")),
            customer_tier=_enum(raw.get("customer_tier"), TIERS, "customer_tier", issues),
            customer_region=_enum(raw.get("customer_region"), REGIONS, "customer_region", issues),
            language_fluency=_enum(raw.get("language_fluency"), FLUENCY, "language_fluency", issues),
            original=original,
            issues=tuple(issues),
        )
    except Exception as e:  # noqa: BLE001 - a bad ticket must never stop the run
        return IngestFailure(index, clean_text(raw.get("ticket_id")) or _fallback_id(raw, index),
                             f"{type(e).__name__}: {e}")


def load_raw(path: str | Path) -> list[Any]:
    """Read a ticket file: a JSON array, or JSON Lines (one object per line).

    Raises ValueError only when the file as a whole can't be read; bad individual lines
    in a JSONL file are kept as strings so normalise() turns them into IngestFailures.
    """
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None  # not one JSON document: try JSON Lines below
    else:
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return [data]
        raise ValueError(f"expected a JSON array of tickets, got {type(data).__name__}")
    items: list[Any] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            items.append(line)  # becomes an IngestFailure, run continues
    if not items:
        raise ValueError("no tickets found in file")
    return items


def ingest(raw_tickets: Iterable[Any]) -> list[Ticket | IngestFailure]:
    return [normalise(raw, i) for i, raw in enumerate(raw_tickets)]


def _sample(path: str) -> None:
    results = ingest(load_raw(path))
    tickets = [r for r in results if isinstance(r, Ticket)]
    failures = [r for r in results if isinstance(r, IngestFailure)]
    print(f"{path}: {len(tickets)} tickets, {len(failures)} failures, "
          f"{sum(bool(t.issues) for t in tickets)} with issues\n")
    for channel in (*CHANNELS, "unknown"):
        t = next((t for t in tickets if t.channel == channel), None)
        if t:
            d = t.to_dict()
            d["original"] = f"<{len(t.original)} fields kept>"
            print(f"--- {channel}\n{json.dumps(d, indent=2, ensure_ascii=False)}\n")
    for f in failures[:5]:
        print(f"--- failure #{f.index} {f.ticket_id}: {f.error}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m cloudserve.ingest PATH_TO_TICKETS")
    _sample(sys.argv[1])
