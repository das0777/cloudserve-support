# Attribution

The capstone rules require that anything the author did not write themselves is attributed,
including code produced by an AI tool. This file records that for the repository. The
report's declaration of AI tool use covers the written work.

## AI-generated code and documents

Written with **Claude (Anthropic), model Claude Opus 5.5, used through Claude Code**. Commits it
produced carry a `Co-Authored-By: Claude` trailer, so `git log` shows which ones.

| Part | Produced by the AI tool | Decided by the project owner |
|---|---|---|
| Application code (`src/cloudserve/`) | All modules and their implementation | Scope, sprint order, acceptance of each component, and the owner decisions recorded in `docs/decisions.md` (for example D-06, D-07, D-11, the T-04 criterion) |
| Evaluation code (`evaluation/`) | Harness, metrics, report, retrieval/classifier/routing studies | What to measure and how results are interpreted (interpretation is in the report, written by the owner) |
| Tests (`tests/`) | All tests | — |
| Prompts (`prompts/`) | Drafted from the Stage 3 prompt library draft | Prompt design choices in the prompt library |
| Analysis scripts (`analysis/`) | Counting and splitting scripts for Stage 1 | The discovery findings drawn from their output (owner's own) |
| `docs/` drafts (PRD, prompt library, sprint plan), `architecture.md`, `decisions.md`, `gate_rehearsal.md` | Drafted by the AI tool | Reviewed and owned by the owner; values marked "provisional" await the owner's confirmation |
| CI workflow, packaging, README | Written by the AI tool | — |

Not produced by the AI tool, per the course rules: the discovery findings, the problem
statement, the evaluation interpretation and the reflection.

**Owner's statement**

> I used Claude Code to write the code, tests, prompts, CI configuration and the technical
> documents in this repository, working through the build one sprint item at a time. I set
> the order of the work and accepted or redirected each component before it was committed.
>
> The design decisions that carry my judgement are recorded in `docs/decisions.md`, and I
> made them on the evidence the tool measured, not on its recommendation alone:
> - I confirmed section-level chunking with one result per article and a 0.30 relevance
>   floor (D-06, D-07).
> - I accepted a calibration criterion that allows under-confidence but not over-confidence,
>   instead of the stricter per-bucket rule first written in the prompt library (T-04, D-08).
> - I extended the always-escalate policy beyond the four labelled intents to data residency
>   and billing disputes, knowing the labels disagree on most of those tickets and that it
>   costs automatic answers and raises the escalation rate (D-11).
> - When the course's default free model stopped being free, I chose Nemotron 3.5 Super
>   (free) over paying for the original model, accepting much higher latency (D-18).
> - After the first full validation run, I chose to refine the answer and grounding prompts
>   and re-run rather than keep the baseline, and I kept both runs as before-and-after
>   evidence (D-20).
> - I chose to rewrite the repository history before publishing, to remove fake key-shaped
>   test values.
>
> Decisions still marked "provisional" in `docs/decisions.md` (including the routing
> thresholds) are the tool's proposals that I have not yet confirmed.
>
> The discovery findings, problem statement, evaluation interpretation and reflection in my
> report are my own writing.

## Third-party material

- Datasets in `data/` (tickets, documentation, past resolutions) are supplied by the course
  (FDE Capstone pack). `data/validation_split/` is derived from them by `analysis/split_validation.py`.
- Open-source libraries pinned in `requirements.txt`, under their own licences; notably
  Chroma and its bundled ONNX build of the `all-MiniLM-L6-v2` sentence-embedding model,
  scikit-learn, NumPy, the OpenAI Python SDK (used against OpenRouter), Pydantic,
  python-dotenv and pytest.
- The language model at run time is whatever `MODEL_NAME` names on OpenRouter (default
  `nvidia/nemotron-3.5-super-vl:free`; the course default `meta-llama/llama-3.1-8b-instruct:free`
  is no longer offered free, see D-18).
