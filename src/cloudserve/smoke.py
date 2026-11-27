"""Environment check: python -m cloudserve.smoke

Confirms the data files are present, the embedding model loads, and one real call to the
model provider returns text. Exits non-zero if anything fails.
"""
from __future__ import annotations

import json
import sys
import time

from cloudserve.config import DATA_DIR, load_settings
from cloudserve.llm import LLMClient, LLMError

DATA_FILES = ["development_tickets.json", "validation_tickets.json",
              "documentation.json", "ground_truth_responses.json"]


def check_data() -> bool:
    ok = True
    for name in DATA_FILES:
        path = DATA_DIR / name
        try:
            n = len(json.loads(path.read_text(encoding="utf-8")))
            print(f"  [ok]   {name}: {n} records")
        except (OSError, ValueError) as e:
            print(f"  [FAIL] {name}: {e}")
            ok = False
    return ok


def check_embeddings() -> bool:
    try:
        from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
        t = time.time()
        vec = DefaultEmbeddingFunction()(["my deployment keeps dying"])[0]
        print(f"  [ok]   embeddings: all-MiniLM-L6-v2, {len(vec)} dims ({time.time() - t:.1f}s)")
        return True
    except Exception as e:  # noqa: BLE001 - report any failure as a failed check
        print(f"  [FAIL] embeddings: {type(e).__name__}: {e}")
        return False


def check_llm() -> bool:
    settings = load_settings()
    try:
        t = time.time()
        r = LLMClient(settings).complete(
            system="You are a terse assistant.",
            user="Reply with exactly the words: environment ready",
            max_tokens=512,   # room for reasoning models to think before replying
        )
        print(f"  [ok]   model: {r.model} replied {r.text!r} ({time.time() - t:.1f}s)")
        return True
    except LLMError as e:
        print(f"  [FAIL] model ({settings.model_name}): {e}")
        return False


def main() -> int:
    print("Data files");  data = check_data()
    print("Embeddings");  emb = check_embeddings()
    print("Model provider");  llm = check_llm()
    ok = data and emb and llm
    print("\nEnvironment ready." if ok else "\nEnvironment NOT ready - fix the [FAIL] lines above.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
