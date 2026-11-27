"""B-02 / FR-01: ingest. T-01 (all channels, one format) and T-02 (bad input never raises)."""
import json
from dataclasses import fields

import pytest

from cloudserve.config import DATA_DIR
from cloudserve.ingest import (CHANNELS, IngestFailure, Ticket, clean_text, ingest, load_raw,
                               normalise)

DEV = DATA_DIR / "development_tickets.json"
VAL = DATA_DIR / "validation_tickets.json"


def _good(**overrides):
    t = {
        "ticket_id": "T-1", "channel": "email", "subject": "Login fails",
        "body": "I cannot sign in.", "received_at": "2026-03-14T09:22:00Z",
        "customer_id": "CUST-1", "customer_name": "Priya Sharma", "customer_tier": "business",
        "customer_region": "europe", "language_fluency": "fluent",
        "labels": {"intent": "authentication_failure"}, "history": {"csat_rating": 4},
    }
    t.update(overrides)
    return t


# ---- T-01: one ticket per channel -> one representation -------------------------------

@pytest.mark.parametrize("channel", CHANNELS)
def test_t01_each_channel_normalises_to_same_shape(channel):
    raw = next(t for t in load_raw(DEV) if t["channel"] == channel)
    ticket = normalise(raw)
    assert isinstance(ticket, Ticket)
    assert ticket.channel == channel
    assert ticket.text  # something for downstream to read
    assert ticket.issues == ()
    assert {f.name for f in fields(ticket)} == {f.name for f in fields(Ticket)}


@pytest.mark.parametrize("path", [DEV, VAL])
def test_t01_every_supplied_ticket_ingests_cleanly(path):
    results = ingest(load_raw(path))
    assert all(isinstance(r, Ticket) for r in results)
    assert sum(bool(r.issues) for r in results) == 0
    assert len({r.ticket_id for r in results}) == len(results)


def test_chat_ticket_without_subject_uses_body_only():
    t = normalise(_good(channel="chat", subject=""))
    assert t.text == "I cannot sign in." and t.issues == ()


def test_email_text_joins_subject_and_body():
    assert normalise(_good()).text == "Login fails\n\nI cannot sign in."


def test_original_text_preserved_exactly():
    raw = _good(body="  Messy\r\n\r\n\r\n body\x07  ")
    t = normalise(raw)
    assert t.original["body"] == "  Messy\r\n\r\n\r\n body\x07  "
    assert t.body == "Messy\n\nbody"


def test_labels_and_history_never_reach_the_pipeline():
    t = normalise(_good())
    blob = json.dumps(t.to_dict())
    assert "labels" not in t.original and "history" not in t.original
    assert "authentication_failure" not in blob and "csat_rating" not in blob


def test_customer_name_kept_only_in_original():
    t = normalise(_good())
    assert not hasattr(t, "customer_name")
    assert t.original["customer_name"] == "Priya Sharma"


# ---- T-02: missing fields, odd characters, empty bodies never raise --------------------

def test_t02_empty_body():
    t = normalise(_good(body=""))
    assert isinstance(t, Ticket) and t.text == "Login fails"
    assert any("empty body" in i for i in t.issues)


def test_t02_completely_empty_ticket():
    t = normalise({})
    assert isinstance(t, Ticket)
    assert t.text == "" and t.ticket_id.startswith("UNKNOWN-")
    assert any("empty ticket" in i for i in t.issues)


def test_t02_none_and_non_string_fields():
    t = normalise(_good(subject=None, body=12345, customer_id=None))
    assert t.body == "12345" and t.subject == "" and t.customer_id == ""


def test_t02_unicode_kept_control_chars_removed():
    t = normalise(_good(body="Café déploiement 🚀 失败\x00\x1b ok"))
    assert t.body == "Café déploiement 🚀 失败 ok"


def test_t02_unknown_and_alias_channels():
    assert normalise(_good(channel="Live Chat")).channel == "chat"
    t = normalise(_good(channel="carrier pigeon"))
    assert t.channel == "unknown" and any("channel" in i for i in t.issues)


def test_t02_bad_enums_become_unknown():
    t = normalise(_good(customer_tier="platinum", customer_region=None, language_fluency="Fluent"))
    assert (t.customer_tier, t.customer_region, t.language_fluency) == ("unknown", "unknown", "fluent")


def test_t02_bad_date_is_noted_not_fatal():
    t = normalise(_good(received_at="yesterday"))
    assert isinstance(t, Ticket) and any("received_at" in i for i in t.issues)


def test_t02_very_long_body_truncated_in_text_only():
    t = normalise(_good(body="x" * 20000))
    assert len(t.text) == 8000 and len(t.body) == 20000


@pytest.mark.parametrize("raw", [None, "just a string", 42, ["a", "list"]])
def test_t02_non_object_becomes_failure_not_exception(raw):
    r = normalise(raw, index=7)
    assert isinstance(r, IngestFailure) and r.index == 7


def test_same_input_same_fallback_id():
    assert normalise({}, 3).ticket_id == normalise({}, 3).ticket_id


# ---- load_raw: file formats ------------------------------------------------------------

def test_load_jsonl_with_a_broken_line(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text(json.dumps(_good()) + "\n{not json\n" + json.dumps(_good(ticket_id="T-2")) + "\n")
    results = ingest(load_raw(p))
    assert [type(r).__name__ for r in results] == ["Ticket", "IngestFailure", "Ticket"]


def test_load_single_pretty_printed_object(tmp_path):
    p = tmp_path / "one.json"
    p.write_text(json.dumps(_good(), indent=2))
    assert len(load_raw(p)) == 1


def test_load_utf8_bom(tmp_path):
    p = tmp_path / "bom.json"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps([_good()]).encode())
    assert len(load_raw(p)) == 1


def test_load_rejects_non_ticket_json(tmp_path):
    p = tmp_path / "n.json"
    p.write_text("42", encoding="utf-8")
    with pytest.raises(ValueError):
        load_raw(p)


def test_clean_text_collapses_spaces_and_blank_lines():
    assert clean_text("a   b\t\tc\n\n\n\nd") == "a b c\n\nd"
