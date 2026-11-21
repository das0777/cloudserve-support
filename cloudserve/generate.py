"""Answer generation from retrieved documentation (B-08, FR-06), prompt PR-B3.

The model sees the ticket (escaped, inside <ticket>) and the whole text of the top matched
articles (escaped, inside <passage id="chunk_id">). It must return JSON:
    {can_answer, answer_markdown, citations[{chunk_id, supports}], unanswered_points[]}

Code, not the model, decides what happens next:
- not valid JSON / wrong shape → ask once more; still invalid → status "invalid_output"
- can_answer false (or nothing to say) → status "cannot_answer" (T-14)
- any cited ID, in the citations list or as [id] in the text, that is neither a supplied
  chunk_id nor the doc_id of a supplied article → status "invalid_citation" (T-13; fail
  closed, never silently stripped)
- an answer with no citation at all → status "invalid_citation"
- provider failure → status "provider_error" with the error kind
Only status "answered" may be sent. The automation notice and the source list are appended
by code (T-15), never left to the model.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from pydantic import BaseModel, Field, ValidationError

from cloudserve import prompts
from cloudserve.cache import ResponseCache
from cloudserve.config import Settings
from cloudserve.ingest import Ticket
from cloudserve.llm import LLMClient, LLMError

PROMPT_ID = "PR-B3"
ANSWERED = "answered"
AUTOMATION_NOTICE = ("This reply was written automatically from CloudServe's documentation. "
                     "If it does not solve the problem, reply to this message and a member of "
                     "our support team will pick it up.")
RETRY_NOTE = ("\n\nYour previous reply could not be used because it was not valid JSON in the "
              "required shape. Respond again with only the JSON object.")
_CITE = re.compile(r"\[([A-Z]+-[A-Z]+-\d+(?:#[a-z0-9-]+)?)\]")


class Citation(BaseModel):
    chunk_id: str
    supports: str = ""


class AnswerJSON(BaseModel):
    can_answer: bool
    answer_markdown: str = ""
    citations: list[Citation] = Field(default_factory=list)
    unanswered_points: list[str] = Field(default_factory=list)


@dataclass
class GenerationResult:
    status: str                     # answered | cannot_answer | invalid_output |
                                    # invalid_citation | provider_error
    answer: str | None = None       # final reply text including notice; only when answered
    cited_chunks: list = field(default_factory=list)
    cited_docs: list = field(default_factory=list)
    unanswered_points: list = field(default_factory=list)
    detail: str = ""
    attempts: int = 0               # model responses used (cached or fresh)
    calls: int = 0                  # fresh provider calls
    cached: int = 0                 # responses served from the cache
    model: str | None = None
    prompt: str = ""
    supplied_chunks: list = field(default_factory=list)
    error_kind: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == ANSWERED

    def log_dict(self) -> dict:
        d = asdict(self)
        d.pop("answer")             # the answer is logged once, on the Decision
        return d


def extract_json(text: str) -> dict:
    """The JSON object in a model reply, tolerating ```json fences and text around it."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])


def strip_notice(text: str) -> str:
    return text.split("\n\n---\n", 1)[0]


class Generator:
    def __init__(self, settings: Settings, llm: LLMClient | None = None,
                 cache: ResponseCache | None = None, prompt: prompts.Prompt | None = None):
        self.settings = settings
        self.llm = llm or LLMClient(settings)
        self.cache = cache or ResponseCache(settings.chroma_path.parent / "cache" / "llm",
                                            enabled=settings.llm_cache)
        self.prompt = prompt or prompts.load(PROMPT_ID)

    @property
    def prompt_ref(self) -> str:
        return f"{self.prompt.id} v{self.prompt.version}"

    def supply(self, passages: list, retriever) -> list:
        """Chunks given to the model: every section of the top matched articles, so the
        Resolution steps are there even when Symptoms was the best match (D-06)."""
        chunks, seen = [], set()
        for p in passages:
            if p.doc_id in seen:
                continue
            seen.add(p.doc_id)
            chunks.extend(retriever.article_chunks(p.doc_id))
            if len(seen) >= self.settings.generation_articles:
                break
        return chunks

    def render(self, ticket: Ticket, chunks: list) -> tuple[str, str]:
        block = "\n".join(
            f'<passage id="{prompts.escape_data(c.chunk_id)}" title="{prompts.escape_data(c.title)}">'
            f"{prompts.escape_data(c.text)}</passage>" for c in chunks)
        return self.prompt.render(channel=prompts.escape_data(ticket.channel),
                                  subject=prompts.escape_data(ticket.subject),
                                  body=prompts.escape_data(ticket.body),
                                  passages=block)

    def _ask(self, system: str, user: str, result: GenerationResult) -> str:
        key = ResponseCache.key(prompt=self.prompt.id, version=self.prompt.version,
                                model=self.settings.model_name, system=system, user=user,
                                max_tokens=self.prompt.max_tokens)
        hit = self.cache.get(key)
        result.attempts += 1
        if hit is not None:
            result.cached += 1
            result.model = hit.get("model")
            return hit["text"]
        resp = self.llm.complete(system, user, max_tokens=self.prompt.max_tokens)
        result.calls += 1
        result.model = resp.model
        self.cache.put(key, {"text": resp.text, "model": resp.model})
        return resp.text

    def generate(self, ticket: Ticket, chunks: list) -> GenerationResult:
        supplied = {c.chunk_id: c for c in chunks}
        result = GenerationResult("invalid_output", prompt=self.prompt_ref,
                                  supplied_chunks=list(supplied))
        if not chunks:
            result.status, result.detail = "cannot_answer", "no passages to answer from"
            return result
        system, user = self.render(ticket, chunks)
        parsed = None
        try:
            for attempt in range(2):          # one retry on unusable output
                raw = self._ask(system, user if attempt == 0 else user + RETRY_NOTE, result)
                try:
                    parsed = AnswerJSON.model_validate(extract_json(raw))
                    break
                except (ValueError, ValidationError) as e:
                    result.detail = f"unusable model output: {type(e).__name__}"
        except LLMError as e:
            result.status, result.error_kind, result.detail = "provider_error", e.kind, str(e)
            return result
        if parsed is None:
            return result                     # invalid_output after two attempts

        result.unanswered_points = [p for p in parsed.unanswered_points if p.strip()]
        text = parsed.answer_markdown.strip()
        if not parsed.can_answer or not text:
            result.status = "cannot_answer"
            result.detail = "the model said the passages do not answer the ticket"
            return result

        doc_of = {cid: c.doc_id for cid, c in supplied.items()}
        title_of = {c.doc_id: c.title for c in chunks}
        doc_of.update({d: d for d in title_of})     # a whole-article citation is acceptable
        cited = [c.chunk_id.strip() for c in parsed.citations] + _CITE.findall(text)
        unknown = sorted({c for c in cited if c not in doc_of})
        if unknown:
            result.status = "invalid_citation"
            result.detail = f"cited passages it was not given: {', '.join(unknown)}"
            return result
        if not cited:
            result.status, result.detail = "invalid_citation", "answer has no citations"
            return result

        result.cited_chunks = list(dict.fromkeys(cited))
        result.cited_docs = list(dict.fromkeys(doc_of[c] for c in result.cited_chunks))
        titles = [f"{title_of[d]} ({d})" for d in result.cited_docs]
        result.answer = (f"{text}\n\n---\nSources: {'; '.join(titles)}\n\n{AUTOMATION_NOTICE}")
        result.status, result.detail = ANSWERED, ""
        return result
