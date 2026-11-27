"""Shared test setup: offline (no real model calls), and the vector index, the trained model
and the decision log live in a temporary folder, never in storage/."""
import os

import pytest

# The suite never calls the real model provider, whatever key is in .env: a real key would make
# tests slow and spend the free-tier quota. Set at import time, before any test module calls
# load_settings(). load_dotenv(override=False) leaves an existing (empty) value alone.
# Only the explicit live test keeps the key: RUN_LIVE=1 python -m pytest -m live
if os.getenv("RUN_LIVE") != "1":
    os.environ["OPENROUTER_API_KEY"] = ""


@pytest.fixture(scope="session", autouse=True)
def _isolated_chroma(tmp_path_factory):
    path = tmp_path_factory.mktemp("storage") / "chroma"   # models go in storage/models
    overrides = {"CHROMA_PATH": str(path),   # wins over .env (load_dotenv does not override)
                 "DATABASE_URL": f"sqlite:///{path.parent / 'decisions.db'}"}
    old = {k: os.environ.get(k) for k in overrides}
    os.environ.update(overrides)
    yield path
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
