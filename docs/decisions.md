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
`uv pip compile --universal`, so it carries platform markers and installs on macOS, Linux
and Windows.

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

## D-06 Chunk by section, rank one chunk per article (confirmed by owner 2026-11-21)
Answers the PRD open question "how to chunk". Measured with `python -m evaluation.retrieval_study`
on the 357 development tickets that name an expected article (share with an expected article
in the top k):

| Option | hit@1 | hit@3 | hit@5 |
|---|---|---|---|
| Section chunks, top-k chunks as returned | 89.6% | 93.6% | 94.7% |
| **Section chunks, best chunk per article** | 89.6% | 95.5% | **98.6%** |
| Whole-article chunks | 89.6% | 95.8% | 97.8% |

Raw section ranking wastes places: one article's four sections can fill the top four.
Ranking articles by their best-matching section keeps the precision of small chunks and the
breadth of article-level results. Resolution steps are never split (tested). Answer
generation should be given the whole matched article (`Retriever.article_chunks`), because
the best-matching section is usually Symptoms, not Resolution. Validation: 98.1% hit@5
(n = 53). Configurable with `CHUNK_STRATEGY`.

## D-07 Relevance floor 0.30 (confirmed by owner 2026-11-21)
`RETRIEVAL_MIN_SCORE` drops passages below cosine 0.30. On development tickets it keeps the
top passage for 100% of answerable tickets and drops it for only 9% of unanswerable ones;
an off-topic query ("best pizza in Rome") scores about 0.07. Median top score: answerable
0.627, unanswerable 0.616, so retrieval score alone cannot tell the two apart and the floor
only catches off-topic text. The full floor table is in `retrieval_study.json`.
