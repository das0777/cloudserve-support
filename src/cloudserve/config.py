"""Settings loaded from the environment (and .env if present).

Every tunable lives here so the decision log can record exactly what a run used.
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path

from dotenv import load_dotenv

def _find_repo_root() -> Path:
    """The folder holding data/ and prompts/. Searched upward from this file (src layout,
    editable install), then from the working directory; CLOUDSERVE_ROOT overrides both."""
    override = os.getenv("CLOUDSERVE_ROOT")
    if override:
        return Path(override).resolve()
    for start in (Path(__file__).resolve(), Path.cwd().resolve()):
        for folder in (start, *start.parents):
            if (folder / "data").is_dir() and (folder / "prompts").is_dir():
                return folder
    return Path.cwd().resolve()


REPO_ROOT = _find_repo_root()
DATA_DIR = REPO_ROOT / "data"


def _resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else (REPO_ROOT / p).resolve()


@dataclass(frozen=True)
class Settings:
    openrouter_api_key: str
    openrouter_base_url: str
    model_name: str
    llm_timeout_seconds: float
    embedding_model: str
    chroma_path: Path
    decisions_db: Path
    log_level: str
    confidence_threshold: float
    retrieval_top_k: int
    retrieval_min_score: float
    chunk_strategy: str
    intent_floor: float
    route_min_retrieval_score: float
    policy_alt_threshold: float
    generation_articles: int
    llm_cache: bool
    grounding_check: bool
    handoff_summary: bool
    llm_max_attempts: int
    llm_backoff_base_seconds: float
    llm_backoff_max_seconds: float
    llm_breaker_cooldown_seconds: float
    llm_min_interval_seconds: float
    llm_reasoning_effort: str

    @property
    def has_api_key(self) -> bool:
        return bool(self.openrouter_api_key) and self.openrouter_api_key != "your_key_here"

    def public_dict(self) -> dict:
        """Settings safe to write to logs and reports (no secrets)."""
        d = {k: str(v) for k, v in asdict(self).items()}
        d.pop("openrouter_api_key")
        return d


def load_settings(env_file: Path | None = None) -> Settings:
    load_dotenv(env_file or REPO_ROOT / ".env", override=False)
    db_url = os.getenv("DATABASE_URL", "sqlite:///./storage/decisions.db")
    if not db_url.startswith("sqlite:///"):
        raise ValueError(f"Only sqlite DATABASE_URL is supported, got {db_url!r}")
    return Settings(
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", ""),
        openrouter_base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        model_name=os.getenv("MODEL_NAME", "nvidia/nemotron-3.5-super-vl:free"),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "120")),
        embedding_model=os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2"),
        chroma_path=_resolve(os.getenv("CHROMA_PATH", "./storage/chroma")),
        decisions_db=_resolve(db_url.removeprefix("sqlite:///")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        confidence_threshold=float(os.getenv("CONFIDENCE_THRESHOLD", "0.80")),
        retrieval_top_k=int(os.getenv("RETRIEVAL_TOP_K", "5")),
        retrieval_min_score=float(os.getenv("RETRIEVAL_MIN_SCORE", "0.30")),
        chunk_strategy=os.getenv("CHUNK_STRATEGY", "section"),
        intent_floor=float(os.getenv("INTENT_FLOOR", "0.30")),
        route_min_retrieval_score=float(os.getenv("ROUTE_MIN_RETRIEVAL_SCORE", "0.30")),
        policy_alt_threshold=float(os.getenv("POLICY_ALT_THRESHOLD", "0.20")),
        generation_articles=int(os.getenv("GENERATION_ARTICLES", "3")),
        llm_cache=os.getenv("LLM_CACHE", "1").strip().lower() not in ("0", "false", "no", "off"),
        grounding_check=os.getenv("GROUNDING_CHECK", "1").strip().lower() not in ("0", "false", "no", "off"),
        handoff_summary=os.getenv("HANDOFF_SUMMARY", "1").strip().lower() not in ("0", "false", "no", "off"),
        llm_max_attempts=int(os.getenv("LLM_MAX_ATTEMPTS", "3")),
        llm_backoff_base_seconds=float(os.getenv("LLM_BACKOFF_BASE_SECONDS", "2")),
        llm_backoff_max_seconds=float(os.getenv("LLM_BACKOFF_MAX_SECONDS", "30")),
        llm_breaker_cooldown_seconds=float(os.getenv("LLM_BREAKER_COOLDOWN_SECONDS", "60")),
        llm_min_interval_seconds=float(os.getenv("LLM_MIN_INTERVAL_SECONDS", "3.2")),
        llm_reasoning_effort=os.getenv("LLM_REASONING_EFFORT", "low").strip().lower(),
    )
