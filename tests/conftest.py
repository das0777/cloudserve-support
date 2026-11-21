"""Shared test setup: the vector index, the trained model and the decision log live in a
temporary folder, never in storage/."""
import os

import pytest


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
