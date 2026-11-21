"""B-03 / B-04, FR-03: chunking, index and retrieval. T-06, T-07, T-08."""
import json
import re
from dataclasses import replace

import pytest

from cloudserve import chunking
from cloudserve.config import DATA_DIR, load_settings
from cloudserve.ingest import Ticket, ingest
from cloudserve.pipeline import Pipeline
from cloudserve.retrieval import RetrievalError, Retriever
from evaluation import harness

ARTICLES = chunking.load_articles()
DOC_IDS = {a["doc_id"] for a in ARTICLES}


@pytest.fixture(scope="module")
def retriever():
    r = Retriever(load_settings())
    r.build()
    return r


# -- chunking (B-03) -------------------------------------------------------------------

def test_section_chunking_gives_four_chunks_per_article():
    chunks = chunking.chunk_corpus(ARTICLES)
    assert len(chunks) == 4 * len(ARTICLES) == 116
    assert {c.section for c in chunks} == {"Symptoms", "Common causes", "Resolution", "Notes"}


def test_chunk_ids_and_title_prefix():
    for c in chunking.chunk_corpus(ARTICLES):
        assert c.chunk_id == f"{c.doc_id}#{chunking.slug(c.section)}"
        assert c.text.startswith(c.title)


def test_resolution_steps_never_split():
    step = re.compile(r"^\d+\.\s", re.M)
    for a in ARTICLES:
        chunks = chunking.chunk_article(a)
        res = next(c for c in chunks if c.section == "Resolution")
        n_steps = len(step.findall(a["content"]))
        assert n_steps >= 2, a["doc_id"]
        assert len(step.findall(res.text)) == n_steps          # every step in one chunk
        assert all(not step.search(c.text) for c in chunks if c is not res)


def test_article_strategy_and_fallback_without_headings():
    assert len(chunking.chunk_corpus(ARTICLES, "article")) == len(ARTICLES)
    flat = {"doc_id": "DOC-X", "title": "Flat", "content": "# Flat\n\nNo sections here."}
    [c] = chunking.chunk_article(flat)
    assert c.chunk_id == "DOC-X" and "No sections here." in c.text


def test_fingerprint_changes_with_content_or_model():
    a = chunking.chunk_corpus(ARTICLES)
    edited = [dict(ARTICLES[0], content=ARTICLES[0]["content"] + "\nextra")] + ARTICLES[1:]
    fp = chunking.corpus_fingerprint
    assert fp(a, "m") != fp(chunking.chunk_corpus(edited), "m")
    assert fp(a, "m") != fp(a, "other-model")
    assert fp(a, "m") == fp(chunking.chunk_corpus(ARTICLES), "m")


# -- retrieval (B-04) ------------------------------------------------------------------

def test_t06_every_returned_id_exists(retriever):
    corpus_chunks = {c.chunk_id for c in retriever.chunks}
    for t in json.loads((DATA_DIR / "validation_tickets.json").read_text())[:25]:
        for p in retriever.retrieve(f"{t['subject']}\n\n{t['body']}"):
            assert p.doc_id in DOC_IDS and p.chunk_id in corpus_chunks


def test_t07_off_topic_query_returns_nothing(retriever):
    assert retriever.retrieve("best pizza in Rome") == []
    assert retriever.retrieve("") == [] and retriever.retrieve("   ") == []


def test_known_question_finds_its_article(retriever):
    top = retriever.retrieve("our webhooks stopped arriving and signature verification fails")
    assert top[0].doc_id == "DOC-API-003"


def test_results_are_distinct_articles_ranked_and_deterministic(retriever):
    q = "deployment fails during dependency resolution"
    a, b = retriever.retrieve(q), retriever.retrieve(q)
    assert a == b
    assert len({p.doc_id for p in a}) == len(a) <= retriever.settings.retrieval_top_k
    assert [p.score for p in a] == sorted((p.score for p in a), reverse=True)


def test_article_chunks_include_resolution(retriever):
    sections = [c.section for c in retriever.article_chunks("DOC-API-003")]
    assert sections == ["Symptoms", "Common causes", "Resolution", "Notes"]


def test_rebuild_is_idempotent(retriever):
    assert retriever.build().count() == 116


# -- pipeline integration --------------------------------------------------------------

def _ticket(body):
    [t] = ingest([{"ticket_id": "T-1", "channel": "email", "subject": "", "body": body}])
    assert isinstance(t, Ticket)
    return t


def test_pipeline_logs_retrieved_articles_in_decision_and_handoff(retriever):
    d = Pipeline(retriever.settings, retriever=retriever).process(
        _ticket("webhooks are not being delivered to our endpoint"))
    assert d.retrieved and d.retrieved[0]["doc_id"] == "DOC-API-003"
    assert set(d.retrieved[0]) == {"doc_id", "chunk_id", "score"}
    assert d.handoff["articles"][0]["doc_id"] == "DOC-API-003"
    assert d.components["retriever"]["strategy"] == "section"


def test_pipeline_no_match_says_so(retriever):
    d = Pipeline(retriever.settings, retriever=retriever).process(_ticket("best pizza in Rome"))
    assert d.retrieved == [] and d.handoff["articles"] == "none found"
    assert "No documentation article matched" in d.handoff["uncertainty"]


def test_index_failure_escalates_every_ticket_instead_of_crashing(tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")                     # chroma path is a file → build fails
    p = Pipeline(replace(load_settings(), chroma_path=blocker))
    d = p.process(_ticket("webhooks are not being delivered"))
    assert d.action == "escalate" and d.degraded == "retrieval unavailable"
    assert "unavailable" in d.handoff["uncertainty"]


def test_query_failure_escalates(retriever):
    class Broken(Retriever):
        def search(self, text, k=None, per_doc=True):
            raise RetrievalError("query failed: boom")
    br = Broken(retriever.settings)
    d = Pipeline(retriever.settings, retriever=br).process(_ticket("webhooks"))
    assert d.degraded == "retrieval unavailable" and d.retrieved == []


def test_t08_hit_rate_shows_in_harness_report(tmp_path):
    m = harness.run(DATA_DIR / "validation_tickets.json", tmp_path, quiet=True)
    assert m["technical"]["retrieval_hit_rate"] >= 0.90
    assert "Retrieval hit rate" in (tmp_path / "metrics.md").read_text()
