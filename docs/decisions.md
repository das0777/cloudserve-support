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

## D-08 Classifier: embeddings + calibrated logistic regression (provisional, owner to confirm)
Measured with `python -m evaluation.classifier_study` (grouped 5-fold cross-validation on the
development set; identical bodies kept in one fold, because only 215 of the 500 bodies are
distinct and ungrouped CV reports 99.8% for intent by testing on memorised text).

| Head | Setting | Accuracy | Majority baseline | Calibration error |
|---|---|---|---|---|
| Intent (22) | C = 4, isotonic | 95.6% | 5.8% | 1.4% |
| Urgency (3) | C = 1, isotonic | 50.0% | 45.2% | 1.7% |

Isotonic beat sigmoid (sigmoid calibration error ~30% for intent) and no calibration (8–51%
depending on C). Validation: intent 100% (80/80, novel 18/18), urgency 46.3%.

Facts for the owner, not interpretations:
- Urgency: 67 of the 78 repeated development bodies carry conflicting urgency labels, and
  urgency barely varies by tier, channel or region. The ceiling on urgency from text is low.
- T-04 strictly read (every confidence bucket within 5 points) is not met: the intent bucket
  0.7–0.8 (n = 21) is right 90.5% of the time against a stated 76.7%, i.e. under-confident.
  **Owner decision 2026-11-21: accepted.** Under-confidence is the safe direction (it can only
  cause extra escalations, never a wrong automatic answer), so T-04 is tested as: overall
  calibration error ≤ 5 points, and no bucket (n ≥ 10) over-confident by more than 5 points.
- Isotonic calibration gives 1.0 / 0.0 on clear-cut tickets, so the alternatives often all
  show 0.0. The FR-04 alternative rule (≥ 0.20) still works; it simply rarely fires.

## D-09 Intent floor 0.30 (provisional, owner to confirm)
`INTENT_FLOOR`: below it the intent becomes `unclear_request` and routing escalates. In
cross-validation no development ticket scores below 0.40, so at 0.30 the floor only catches
text with no usable content. Floors of 0.60 / 0.80 / 0.90 would send 2.6% / 7.6% / 19.4% of
tickets to fallback. The FR-05 confidence threshold for answering automatically is a separate
setting (B-07).
