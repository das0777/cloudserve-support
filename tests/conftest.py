"""Shared test setup: the vector index is built in a temporary folder, never in storage/."""
import os

import pytest


@pytest.fixture(scope="session", autouse=True)
def _isolated_chroma(tmp_path_factory):
    path = tmp_path_factory.mktemp("chroma")
    old = os.environ.get("CHROMA_PATH")
    os.environ["CHROMA_PATH"] = str(path)   # wins over .env (load_dotenv does not override)
    yield path
    if old is None:
        os.environ.pop("CHROMA_PATH", None)
    else:
        os.environ["CHROMA_PATH"] = old
