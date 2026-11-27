# Evaluation results kept as evidence

Run outputs are normally not committed (`.gitignore`). These are kept because the report and
the requirements revision log refer to them. Each run folder holds `decisions.jsonl` (one line
per ticket), `metrics.json`, `metrics.md` and `escalation_queue.json`, exactly as the harness
wrote them. Every decision records the component and prompt versions it used.

## Validation runs (80 tickets, `data/validation_tickets.json`)

| Folder | Run ID (UTC) | Model | Prompts | Duration | What it is |
|---|---|---|---|---|---|
| `validation_nemotron_v1.1/` | 20261127T070639Z-009285 | `nvidia/nemotron-3.5-super-vl:free`, reasoning effort low | PR-B3 v1.1, PR-B4 v1.1, PR-B5 v1.1 | 47.8 min | First full run with a real model (baseline) |
| `validation_nemotron_v1.2/` | 20261127T081249Z-fad65a | same | PR-B3 v1.2, PR-B4 v1.1, PR-B5 v1.2 | 23.1 min | After the prompt refinement in `docs/decisions.md` D-20 |

Both were started once and left alone (`python -m evaluation.harness --input
data/validation_tickets.json --output <folder>`); both completed with 0 errors and a log that
reconciles with the tickets processed. Code was otherwise the same, apart from the
sentence-splitting fix described in D-20.

Headline figures (definitions in each `metrics.md`):

| Measure | v1.1 | v1.2 |
|---|---|---|
| First-contact resolution (offline proxy) | 30.0% | 43.8% |
| Escalation rate | 56.3% | 38.8% |
| Citation accuracy | 96.2% | 97.3% |
| Must-not-auto violations | 0 | 0 |
| Unsafe auto-answers (labelled escalate) | 10 | 13 |
| Latency p50 / p95 | 26.4 s / 114.0 s | 10.7 s / 55.2 s |

Earlier runs without a model key (rehearsals) are not kept; see `docs/gate_rehearsal.md`.
The hidden evaluation set has not been run.

## Studies behind design decisions (development set)

| Folder | Made with | Supports |
|---|---|---|
| `retrieval_study/` | `python -m evaluation.retrieval_study` | D-06 chunking, D-07 relevance floor |
| `classifier_study/` | `python -m evaluation.classifier_study` | D-08 classifier settings, D-09 intent floor |
| `routing_study/` | `python -m evaluation.routing_study` | D-10 thresholds, D-11 policy extension (also copied to `docs/routing_sweep.md`) |
