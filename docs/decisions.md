# Design decisions

Each entry: what was decided, why, and what would change it. Referenced from the report.

## D-01 Python 3.12
Python 3.10+ is required by the brief. 3.12 is the newest version the ML stack (onnxruntime,
scikit-learn, chromadb) supports reliably; 3.13/3.14 wheels lag behind.

## D-02 Dependencies re-pinned
The pack's `requirements.txt` pins versions released across 2023 (`chromadb==0.3.21`,
`pydantic==2.0.0`, `langchain==0.1.0`, `openai==1.0.0`) that do not resolve together on a
current interpreter, which would fail the clean-checkout gate (A1). `requirements.in` lists
direct dependencies with bounds; `requirements.txt` is the exact lock produced by
`pip freeze` in a clean 3.12 venv.

## D-03 Embeddings via Chroma's ONNX all-MiniLM-L6-v2, not sentence-transformers
Same model the brief names, but run through onnxruntime. Avoids installing PyTorch
(~2 GB with CUDA wheels on Linux), which makes the clean-machine install faster and less
likely to fail. Would change if a fine-tuned or different embedding model were needed.

## D-04 No LangChain / LangGraph (for now)
The brief suggests LangGraph for multi-step routing. Here routing is a fixed sequence of
deterministic rules (hard escalation → thresholds), which plain functions express directly and
test easily; A5 requires the decision to be identical on re-runs. Would change if routing grew
loops or branching agent steps.

## D-05 OpenRouter via the OpenAI SDK, SDK retries disabled
OpenRouter's API is OpenAI-compatible. Retries are disabled in the SDK so that backoff,
circuit breaking and degrade-to-escalation (FR-12) are under our control and logged.
