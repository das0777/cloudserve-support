"""Vector index over the documentation and similarity search (B-04, FR-03).

    python -m cloudserve.retrieval build            # (re)build the index
    python -m cloudserve.retrieval query "my webhooks stopped arriving"

The index lives in CHROMA_PATH and is keyed by a fingerprint of the docs, the chunking
strategy and the embedding model: if any of them change, the next run rebuilds it, so a
stale index is never used. Building takes a few seconds (29 articles).

Scores are cosine similarity in [-1, 1] (higher is closer). Passages scoring below
RETRIEVAL_MIN_SCORE are dropped, so an off-topic ticket gets [] and the router escalates.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import asdict, dataclass

from cloudserve.chunking import (Chunk, chunk_corpus, corpus_fingerprint, load_articles)
from cloudserve.config import Settings, load_settings


@dataclass(frozen=True)
class Passage:
    doc_id: str
    chunk_id: str
    title: str
    section: str
    text: str
    score: float

    def to_dict(self) -> dict:
        return asdict(self)

    def log_dict(self) -> dict:
        """What the decision log keeps (the text is recoverable from chunk_id)."""
        return {"doc_id": self.doc_id, "chunk_id": self.chunk_id, "score": self.score}


class RetrievalError(RuntimeError):
    """The index could not be built or queried. The pipeline escalates on this."""


class Retriever:
    VERSION = "1.0"

    def __init__(self, settings: Settings, strategy: str | None = None,
                 min_score: float | None = None, articles: list[dict] | None = None):
        self.settings = settings
        self.strategy = strategy or settings.chunk_strategy
        self.min_score = settings.retrieval_min_score if min_score is None else min_score
        self.chunks: list[Chunk] = chunk_corpus(articles or load_articles(), self.strategy)
        self.by_id = {c.chunk_id: c for c in self.chunks}
        self.fingerprint = corpus_fingerprint(self.chunks, settings.embedding_model)
        self._collection = None

    # -- index -------------------------------------------------------------------------
    @property
    def collection_name(self) -> str:
        return f"docs_{self.strategy}_{self.fingerprint}"

    def _client(self):
        import chromadb
        self.settings.chroma_path.mkdir(parents=True, exist_ok=True)
        return chromadb.PersistentClient(
            path=str(self.settings.chroma_path),
            settings=chromadb.Settings(anonymized_telemetry=False))

    def _embedder(self):
        from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
        if self.settings.embedding_model != "all-MiniLM-L6-v2":
            raise RetrievalError(f"only all-MiniLM-L6-v2 is supported (decision D-03), "
                                 f"got {self.settings.embedding_model!r}")
        return DefaultEmbeddingFunction()

    def build(self, force: bool = False):
        """Open the index for the current corpus, building it if needed. Returns the
        collection. Old collections for this strategy are deleted."""
        try:
            client = self._client()
            existing = {c.name if hasattr(c, "name") else c for c in client.list_collections()}
            prefix = f"docs_{self.strategy}_"
            for name in existing:
                if name.startswith(prefix) and (force or name != self.collection_name):
                    client.delete_collection(name)
            col = client.get_or_create_collection(
                self.collection_name, embedding_function=self._embedder(),
                metadata={"hnsw:space": "cosine"})
            if col.count() != len(self.chunks):
                if col.count():
                    client.delete_collection(self.collection_name)
                    col = client.get_or_create_collection(
                        self.collection_name, embedding_function=self._embedder(),
                        metadata={"hnsw:space": "cosine"})
                col.add(ids=[c.chunk_id for c in self.chunks],
                        documents=[c.text for c in self.chunks],
                        metadatas=[{"doc_id": c.doc_id, "title": c.title, "section": c.section}
                                   for c in self.chunks])
        except RetrievalError:
            raise
        except Exception as e:   # chroma / onnx failures all surface the same way
            raise RetrievalError(f"index build failed: {type(e).__name__}: {e}") from e
        self._collection = col
        return col

    # -- search ------------------------------------------------------------------------
    def search(self, text: str, k: int | None = None, per_doc: bool = True) -> list[Passage]:
        """Top-k passages by similarity, ignoring the relevance floor (for analysis).

        per_doc=True keeps only the best-matching chunk of each article, so k results are
        k different articles. Without it, one article's four sections can fill the top
        four places (retrieval study on development tickets: hit@5 98.6% vs 94.7%).
        """
        k = k or self.settings.retrieval_top_k
        if not text or not text.strip():
            return []
        col = self._collection or self.build()
        n = len(self.chunks) if per_doc else min(k, len(self.chunks))
        try:
            res = col.query(query_texts=[text], n_results=n)
        except Exception as e:
            raise RetrievalError(f"query failed: {type(e).__name__}: {e}") from e
        out = []
        for cid, dist in zip(res["ids"][0], res["distances"][0]):
            c = self.by_id.get(cid)
            if c is None:        # never return an ID that is not in the corpus (T-06)
                continue
            out.append(Passage(c.doc_id, c.chunk_id, c.title, c.section, c.text,
                               round(1.0 - float(dist), 4)))
        # Stable order: score, then chunk_id, so ties never reorder between runs.
        out.sort(key=lambda p: (-p.score, p.chunk_id))
        if per_doc:
            seen: set[str] = set()
            out = [p for p in out if not (p.doc_id in seen or seen.add(p.doc_id))]
        return out[:k]

    def retrieve(self, text: str, k: int | None = None) -> list[Passage]:
        """Top-k articles (best chunk of each) at or above the relevance floor; may be []."""
        return [p for p in self.search(text, k) if p.score >= self.min_score]

    def article_chunks(self, doc_id: str) -> list[Chunk]:
        """All chunks of one article in document order. The best-matching chunk is often
        Symptoms; answer generation (B-08) needs the Resolution steps too."""
        return [c for c in self.chunks if c.doc_id == doc_id]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cloudserve.retrieval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="(re)build the index")
    b.add_argument("--force", action="store_true", help="rebuild even if up to date")
    q = sub.add_parser("query", help="show the top passages for a question")
    q.add_argument("text")
    q.add_argument("-k", type=int, default=None)
    for p in (b, q):
        p.add_argument("--strategy", choices=("section", "article"), default=None)
    args = ap.parse_args(argv)

    r = Retriever(load_settings(), strategy=args.strategy)
    try:
        col = r.build(force=getattr(args, "force", False))
    except RetrievalError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.cmd == "build":
        print(f"Index ready: {col.count()} chunks ({r.strategy}) in {r.settings.chroma_path} "
              f"[{r.collection_name}]")
        return 0
    hits = r.search(args.text, args.k)
    if not hits:
        print("No passages.")
    for p in hits:
        mark = "" if p.score >= r.min_score else "   (below relevance floor, dropped)"
        print(f"{p.score:.3f}  {p.chunk_id}  — {p.title}{mark}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
