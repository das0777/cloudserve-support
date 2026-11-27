# CloudServe support triage

Classifies incoming support tickets, answers the ones CloudServe's own documentation can answer
(with citations), and escalates the rest to a human with the context attached. Every decision is
logged.

> Status: every step of the pipeline is in place (ingest, classify, retrieve, route, generate,
> validate, hand off, log). Without an API key in `.env`, tickets routed to answer automatically
> escalate with "no model provider key configured"; the run still completes.
> How it fits together: [docs/architecture.md](docs/architecture.md). Design decisions:
> [docs/decisions.md](docs/decisions.md). AI-generated code: [ATTRIBUTION.md](ATTRIBUTION.md).

## Run the evaluation

Processes every ticket in the input file unattended and writes the results:

```bash
python -m evaluation.harness --input data/validation_tickets.json --output evaluation/results
```

- `--input` takes any file with the ticket schema (JSON array or JSON Lines).
- `--output` is a directory; it receives `decisions.jsonl` (one line per ticket),
  `metrics.json`, `metrics.md` and `escalation_queue.json` (escalations ordered by predicted
  urgency, then oldest first, each with its handoff summary).
- Every decision is also appended to the SQLite decision log (`storage/decisions.db`,
  `DATABASE_URL`). It is append-only. To read it:

  ```bash
  python -m cloudserve.decision_log runs
  python -m cloudserve.decision_log show VAL-0004
  ```

- Model-provider trouble never stops the run either: calls are paced, retried with backoff and
  paused by a circuit breaker after repeated failures; affected tickets escalate with the cause
  (see `LLM_*` settings in `.env.example`).
- A bad ticket never stops the run: it is logged as an escalation. The command fails only if the
  input file itself can't be read (exit code 2).
- The report shows results for all tickets, for tickets whose text also appears in the
  development set, and for the rest ("novel").

## Search the documentation

The index is built automatically on first use (a few seconds) and rebuilt whenever the docs,
the chunking or the embedding model change. To build it or try a question by hand:

```bash
python -m cloudserve.retrieval build
python -m cloudserve.retrieval query "my webhooks stopped arriving"
```

To compare chunking options on labelled tickets (takes about a minute on the development set):

```bash
python -m evaluation.retrieval_study --input data/development_tickets.json --output evaluation/results/retrieval_study
```

## Classify a ticket

The classifier trains itself from the development tickets on first use (about 10 s) and is
saved under `storage/models/`; it retrains automatically if the training data changes.

```bash
python -m cloudserve.classify train
python -m cloudserve.classify predict "my webhooks stopped arriving"
```

Cross-validated accuracy, per-class precision/recall and calibration tables (about 10 s):

```bash
python -m evaluation.classifier_study --output evaluation/results/classifier_study
```

## Routing threshold sweep

Runs the real router over the development tickets for a grid of thresholds (about 30 s); the
committed copy of the table is `docs/routing_sweep.md`:

```bash
python -m evaluation.routing_study --output evaluation/results/routing_study
```

## Try the ingest step

Prints one normalised ticket per channel, plus counts of failures and repaired tickets:

```bash
python -m cloudserve.ingest data/development_tickets.json
```

## Requirements

- Python **3.12** (3.10+ works in principle; 3.12 is what the lock file was built on)
- A free OpenRouter API key: <https://openrouter.ai/keys>
- Internet access on first run (dependencies, and the embedding model ~80 MB, downloaded once)

## Setup

Run these from the repository root.

1. Create and activate a virtual environment:

   ```bash
   python3.12 -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   ```

2. Install the exact dependency versions, then the project itself:

   ```bash
   pip install -r requirements.txt
   pip install -e . --no-deps
   ```

   The second command makes the `cloudserve` package (in `src/`) importable; its
   dependencies are already installed by the first.

3. Create your configuration and add your key:

   ```bash
   cp .env.example .env             # Windows: copy .env.example .env
   ```

   Open `.env` and replace `your_key_here` with your OpenRouter key. Keep a `MODEL_NAME`
   ending in `:free` to stay on the free tier.

4. Check the environment:

   ```bash
   python -m cloudserve.smoke
   ```

   It checks the data files, loads the embedding model and makes one call to the model
   provider. It ends with `Environment ready.` or lists what failed.

## Tests

```bash
python -m pytest
```

Tests run offline. To also run the one test that calls the real provider:

```bash
RUN_LIVE=1 python -m pytest -m live
```

## Repository layout

| Path | What it holds |
|---|---|
| `src/cloudserve/` | The system: ingest, classify, retrieve, route, generate, validate, handoff, decision log, model client, pipeline |
| `evaluation/` | The harness, metrics and report, and the retrieval / classifier / routing studies; `results/` is written by runs |
| `tests/` | Test suite (`python -m pytest`), including a credential scan of the repository |
| `data/` | Supplied datasets; `validation_split/` separates validation tickets that repeat development text |
| `prompts/` | Versioned prompt files (`<ID>_<name>_v<version>.md`), loaded by ID; ID and version are written to the decision log |
| `analysis/` | Stage 1 discovery scripts (ticket counts, effort, fluency, data profile, validation split) |
| `.github/workflows/` | Continuous integration: install, tests and an unattended validation run on Linux, Windows and macOS |
| `docs/` | Architecture, design decisions, requirements, prompt library, sprint plan, routing sweep, gate rehearsal |
