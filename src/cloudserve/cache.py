"""On-disk cache of model responses (NFR-07, FR-12).

Keyed by a hash of everything that determines the response: prompt ID and version, model,
the rendered system and user messages, and max_tokens. Re-running the evaluation therefore
costs no extra free-tier calls, and a changed prompt or model never reuses an old answer.
Only successful provider responses are stored; failures are always retried on the next run.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


class ResponseCache:
    def __init__(self, directory: Path, enabled: bool = True):
        self.directory = directory
        self.enabled = enabled
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(**parts) -> str:
        blob = json.dumps(parts, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path:
        return self.directory / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict | None:
        if not self.enabled:
            return None
        path = self._path(key)
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.misses += 1
            return None
        self.hits += 1
        return value

    def put(self, key: str, value: dict) -> None:
        if not self.enabled:
            return
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass   # a cache that can't be written must never stop the run


def cached_complete(llm, cache: ResponseCache, prompt, model_name: str, system: str,
                    user: str) -> tuple[str, bool]:
    """One model call through the cache. Returns (text, served_from_cache). Raises LLMError
    from the client on failure; failures are not cached."""
    key = ResponseCache.key(prompt=prompt.id, version=prompt.version, model=model_name,
                            system=system, user=user, max_tokens=prompt.max_tokens,
                            request=getattr(llm, "cache_tag", ""))
    hit = cache.get(key)
    if hit is not None:
        return hit["text"], True
    resp = llm.complete(system, user, max_tokens=prompt.max_tokens)
    cache.put(key, {"text": resp.text, "model": resp.model})
    return resp.text, False
