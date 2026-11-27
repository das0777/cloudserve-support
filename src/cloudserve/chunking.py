"""Split the documentation into retrievable chunks (B-03, FR-03).

Every article has the same four `##` sections: Symptoms, Common causes, Resolution, Notes.
Two strategies are available so the choice can be measured rather than guessed
(PRD open question "how to chunk"):

- "section" (default): one chunk per `##` section. The numbered Resolution steps stay
  together in one chunk, so an answer never gets half a procedure.
- "article": one chunk per article.

Every chunk text starts with the article title (and section name), so a short section such
as Notes still retrieves in context. chunk_id is `doc_id#section-slug` (or `doc_id` for
whole articles), so every ID maps back to a real article.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from cloudserve.config import DATA_DIR

DOCS_PATH = DATA_DIR / "documentation.json"
STRATEGIES = ("section", "article")
_SECTION = re.compile(r"^##\s+(.+?)\s*$", re.M)


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    chunk_id: str
    title: str
    section: str          # section name, or "" for a whole article
    text: str             # what is embedded and shown to the model

    def to_dict(self) -> dict:
        return asdict(self)


def load_articles(path: Path = DOCS_PATH) -> list[dict]:
    articles = json.loads(Path(path).read_text(encoding="utf-8"))
    for a in articles:
        for key in ("doc_id", "title", "content"):
            if not a.get(key):
                raise ValueError(f"article missing {key!r}: {a.get('doc_id', '?')}")
    return articles


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _body(content: str) -> str:
    """Article content without the leading '# Title' line."""
    return re.sub(r"\A#\s+[^\n]*\n", "", content.strip()).strip()


def split_sections(content: str) -> list[tuple[str, str]]:
    """[(section name, section body)] in document order. Text before the first `##`
    (the 'Applies to' line) is not a section and is returned separately by callers."""
    matches = list(_SECTION.finditer(content))
    out = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
        body = content[m.end():end].strip()
        if body:
            out.append((m.group(1), body))
    return out


def chunk_article(article: dict, strategy: str = "section") -> list[Chunk]:
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown chunking strategy {strategy!r}; use one of {STRATEGIES}")
    doc_id, title = article["doc_id"], article["title"].strip()
    applies = article.get("applies_to")
    header = f"{title}" + (f" (applies to: {applies})" if applies else "")
    if strategy == "article":
        return [Chunk(doc_id, doc_id, title, "", f"{header}\n\n{_body(article['content'])}")]
    sections = split_sections(article["content"])
    if not sections:   # no `##` headings: fall back to the whole article rather than drop it
        return chunk_article(article, "article")
    return [Chunk(doc_id, f"{doc_id}#{slug(name)}", title, name, f"{header} — {name}\n\n{body}")
            for name, body in sections]


def chunk_corpus(articles: list[dict], strategy: str = "section") -> list[Chunk]:
    chunks = [c for a in articles for c in chunk_article(a, strategy)]
    ids = [c.chunk_id for c in chunks]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate chunk_id in corpus")
    return chunks


def corpus_fingerprint(chunks: list[Chunk], embedding_model: str) -> str:
    """Changes whenever the docs, the chunking or the embedding model change, so a stale
    index is never reused."""
    h = hashlib.sha256(embedding_model.encode())
    for c in chunks:
        h.update(f"\x00{c.chunk_id}\x00{c.text}".encode())
    return h.hexdigest()[:12]
