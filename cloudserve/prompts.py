"""Versioned prompt files (prompts/<ID>_<name>_v<version>.md), loaded by ID.

Each file has a small front-matter block (id, version, max_tokens, ...) and two sections
marked `=== SYSTEM ===` and `=== USER ===`. Placeholders are `{name}`; they are filled by
plain replacement, so the literal braces of the JSON example in a prompt are left alone.
The ID and version go into every decision that used the prompt (FR-09).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from pathlib import Path

from cloudserve.config import REPO_ROOT

PROMPTS_DIR = REPO_ROOT / "prompts"
_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


@dataclass(frozen=True)
class Prompt:
    id: str
    version: str
    system: str
    user: str
    meta: dict

    @property
    def max_tokens(self) -> int:
        return int(self.meta.get("max_tokens", 512))

    def placeholders(self) -> set[str]:
        return set(_PLACEHOLDER.findall(self.user)) | set(_PLACEHOLDER.findall(self.system))

    def render(self, **values: str) -> tuple[str, str]:
        missing = self.placeholders() - values.keys()
        if missing:
            raise KeyError(f"{self.id} needs {sorted(missing)}")
        fill = lambda text: _PLACEHOLDER.sub(
            lambda m: values[m.group(1)] if m.group(1) in values else m.group(0), text)
        return fill(self.system), fill(self.user)


def escape_data(text: str) -> str:
    """Make customer or document text safe to put between tags: it can't close a tag or
    open a new one (injection defence)."""
    return escape(text or "", quote=True)


def parse(text: str) -> Prompt:
    m = _FRONT.match(text)
    if not m:
        raise ValueError("prompt file has no front matter")
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    body = text[m.end():]
    if "=== SYSTEM ===" not in body or "=== USER ===" not in body:
        raise ValueError("prompt file needs === SYSTEM === and === USER === sections")
    system, user = body.split("=== USER ===", 1)
    system = system.split("=== SYSTEM ===", 1)[1]
    for key in ("id", "version"):
        if not meta.get(key):
            raise ValueError(f"prompt front matter missing {key!r}")
    return Prompt(meta["id"], meta["version"], system.strip(), user.strip(), meta)


@lru_cache(maxsize=None)
def load(prompt_id: str, version: str | None = None, directory: Path = PROMPTS_DIR) -> Prompt:
    """Latest version of a prompt by ID, or a specific version."""
    candidates = []
    for path in directory.glob(f"{prompt_id}_*.md"):
        p = parse(path.read_text(encoding="utf-8"))
        if p.id == prompt_id and (version is None or p.version == version):
            candidates.append(p)
    if not candidates:
        raise FileNotFoundError(f"no prompt {prompt_id} {version or ''} in {directory}")
    return max(candidates, key=lambda p: tuple(int(x) for x in p.version.split(".")))
