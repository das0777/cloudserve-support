# CloudServe support triage

Classifies incoming support tickets, answers the ones CloudServe's own documentation can answer
(with citations), and escalates the rest to a human with the context attached. Every decision is
logged.

> Status: **environment (B-01) and ingest (B-02) done**. Pipeline components are added through
> week two; see `docs/Sprint_Plan_v1_draft.md`.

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

2. Install the exact dependency versions:

   ```bash
   pip install -r requirements.txt
   ```

3. Create your configuration and add your key:

   ```bash
   cp .env.example .env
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
| `cloudserve/` | The system: config, model client, and (from week two) ingest, classify, retrieve, route, generate, validate |
| `evaluation/` | The evaluation harness |
| `tests/` | Test suite |
| `data/` | Supplied datasets; `validation_split/` separates validation tickets that repeat development text |
| `prompts/` | Versioned prompt files referenced by ID in the decision log |
| `analysis/` | Stage 1 discovery scripts (ticket counts, effort, fluency, data profile, validation split) |
| `docs/` | Requirements, prompt library, sprint plan, design decisions |
