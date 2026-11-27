# Architecture

How the CloudServe support triage system is put together: what each component does, how a
ticket flows through it, where state lives, and how it behaves when something fails. Design
choices and the evidence behind them are in [decisions.md](decisions.md) (D-01 to D-16).

## One ticket, end to end

```mermaid
flowchart TD
    IN[/"Ticket file<br/>(JSON array or JSON Lines)"/] --> ING["Ingest<br/>normalise any channel"]
    ING -- unreadable --> ESC
    ING --> CLS["Classify<br/>intent + urgency, calibrated"]
    CLS --> RET["Retrieve<br/>top articles from the docs index"]
    RET --> RTE{"Route<br/>policy rules, then thresholds"}
    RTE -- escalate --> ESC["Escalate<br/>handoff package"]
    RTE -- answer --> GEN["Generate<br/>PR-B3, cited answer"]
    GEN -- "cannot answer / bad citation /<br/>provider failure" --> ESC
    GEN --> VAL{"Validate<br/>private data · forbidden claims ·<br/>grounding (PR-B5)"}
    VAL -- blocked --> ESC
    VAL -- passed --> ANS["Answer<br/>+ sources + automation notice"]
    ESC --> LOG[("Decision log<br/>SQLite, append-only<br/>+ decisions.jsonl")]
    ANS --> LOG
    ESC --> Q[/"escalation_queue.json<br/>urgency, then oldest"/]
    LOG --> MET[/"metrics.json · metrics.md"/]
```

Only three steps call the language model: **generate** (PR-B3), the **grounding** part of
validate (PR-B5) and the **handoff summary** (PR-B4). Everything that decides *whether* to
answer (classification, retrieval, routing, the private-data and forbidden-claim checks) is
deterministic code, so the same ticket always gets the same route (A5).

## Components

| Step | Module | What it does | Model? | Key decisions |
|---|---|---|---|---|
| Ingest | `src/cloudserve/ingest.py` | One `Ticket` shape for all four channels; repairs and records bad fields; never raises | No | FR-01 |
| Classify | `src/cloudserve/classify.py` | MiniLM embeddings + logistic regression with isotonic calibration; intent (22) and urgency (3), top-3 alternatives; falls back to `unclear_request` | No | D-08, D-09 |
| Retrieve | `src/cloudserve/chunking.py`, `retrieval.py` | 29 articles → 116 section chunks in Chroma; best section per article; relevance floor | No | D-06, D-07 |
| Route | `src/cloudserve/routing.py` | Fallback → policy intents (incl. data residency) → policy alternatives → billing-dispute wording → no docs → confidence → match strength | No | D-10, D-11 |
| Generate | `src/cloudserve/generate.py` + `prompts/PR-B3_*` | Whole text of the top 3 articles; JSON answer with citations; fail closed on any citation it was not given | Yes | D-12 |
| Validate | `src/cloudserve/validate.py` + `prompts/PR-B5_*` | Private data and forbidden claims in code; sentence-level grounding by model; any failure blocks | Grounding only | D-13 |
| Handoff | `src/cloudserve/handoff.py` + `prompts/PR-B4_*` | Same complete package for every escalation; model summary with a no-model fallback; urgency queue | Summary only | D-16 |
| Model client | `src/cloudserve/llm.py`, `cache.py` | Pacing, retries with backoff, circuit breaker, response cache | — | D-05, D-15 |
| Decision log | `src/cloudserve/decision_log.py` | One row per ticket, every FR-09 field, append-only by trigger | No | D-14 |
| Pipeline | `src/cloudserve/pipeline.py` | Runs the steps for one ticket; every failure becomes an escalation with its cause | — | FR-12 |
| Harness | `evaluation/harness.py`, `metrics.py`, `report.py` | Runs any ticket file unattended; logs, reconciles, writes the metrics report and queue | — | FR-11, FR-13 |

## Where state lives

| What | Where | Rebuilt automatically? |
|---|---|---|
| Documentation index | `storage/chroma/` | Yes, when docs, chunking or embedding model change (fingerprinted) |
| Trained classifier | `storage/models/` | Yes, when the training data or settings change (fingerprinted) |
| Model responses | `storage/cache/llm/` | Filled as calls succeed; keyed by prompt ID, version, model and messages |
| Decision log | `storage/decisions.db` | No: it is the audit record; append-only |
| Run outputs | `--output` folder | Written by each run |
| Settings | `.env` (from `.env.example`) | — |

`storage/` and `.env` are git-ignored. A clean checkout builds the index and trains the
classifier on its first run (about 10 seconds), before the first ticket.

## When things fail

Every failure ends as a logged escalation with the cause in its reason; nothing stops the run.

| Failure | Behaviour |
|---|---|
| Unreadable ticket or line | Escalated as unreadable; the rest of the file continues |
| Index or classifier cannot start | Every ticket escalates with that reason |
| No documentation matches | Escalated: "no documentation article matched" |
| Provider rate limit, timeout, outage | Paced, retried with backoff, then the circuit breaker pauses calls; affected tickets escalate with the cause |
| No key, rejected key, daily quota used up | Model calls stop for the run; tickets that needed the model escalate |
| Model output unusable | One corrective retry, then escalate |
| Validator cannot run | The answer is blocked (fail closed) |
| Decision database unavailable | Run continues on `decisions.jsonl`; report shows the log does not reconcile |

## Security and privacy

- Customer text and documentation are escaped inside their own tags in every prompt and
  declared as data, not instructions (NFR-09).
- Private-data findings are masked in logs and handoffs (first character and length only).
- The API key is read from `.env`, never logged (`Settings.public_dict()` drops it), and a
  test scans the repository for anything resembling a credential.
