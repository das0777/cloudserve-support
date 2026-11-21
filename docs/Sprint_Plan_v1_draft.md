# CloudServe Support — Stage 4: Sprint Plan (v1.0 DRAFT)

> **How to use this draft.** Follows the Stage 4 template. Requirement and test IDs refer to
> `PRD_v1_draft.md` and `Prompt_Library_v1_draft.md`. **Hours are my estimates for a solo
> developer comfortable with Python — replace them with yours**, then check the totals against
> Section 1. Items in `[[brackets]]` are yours. Delete this box before submitting.

---

## 1. Your capacity

| Week | Hours realistically available | Other commitments that week | Days you cannot work |
|---|---|---|---|
| Week one | [[ ]] | [[ ]] | [[ ]] |
| Week two | [[ ]] | [[ ]] | [[ ]] |
| Week three | [[ ]] | [[ ]] | [[ ]] |

**Planned load from Section 2:** week two ≈ **49 h** (the build), week three ≈ **39 h**.
If your week-two capacity is below ~49 h, either pull B-01/B-02 into the end of week one, or
apply the Section 5 cuts **now**, not on Thursday.

**Blocker rule:** anything blocking me for more than one hour is written in the Section 6 "Blocked
by" column and either worked around (stub it, cut it) or raised the same day.

---

## 2. The backlog

Priority: **Must** = needed for the gate or a Must requirement · **Should** · **Could**.
Tests are part of every definition of done — a component isn't done until its T-xx tests pass.

| ID | Item | Est. h | Priority | Depends on | Definition of done |
|---|---|---|---|---|---|
| B-01 | Environment and dependency setup | 3 | Must | — | Repo created; Python ≥ 3.10 venv; **`requirements.txt` re-pinned to versions that install together** (the supplied pins — `chromadb==0.3.21`, `pydantic==2.0.0`, `langchain==0.1.0`, `openai==1.0.0` — are unlikely to resolve on current Python); `.env.example`, `.gitignore` with `.env`; one real model call returns text; `pytest` runs (0 tests OK). |
| B-02 | Data loading and normalisation (FR-01) | 2 | Must | B-01 | `normalise()` returns one `Ticket` type for all four channels; **T-01, T-02** pass. |
| B-03 | Document chunking and embedding (FR-03) | 2 | Must | B-02 | 29 articles → ~116 section chunks with title prefix and `doc_id#section` IDs; Resolution steps never split; embeddings persisted to `CHROMA_PATH`; rebuild is one command. |
| B-04 | Vector store and retrieval (FR-03) | 3 | Must | B-03 | `retrieve()` returns ranked passages with real IDs or `[]`; **T-06, T-07** pass; **T-08** hit rate on answerable dev tickets recorded. |
| B-05 | Evaluation harness (FR-11, FR-13) | 6 | Must | B-02 | `python -m evaluation.harness --input P --output D` runs a stub pipeline over **any** schema-valid file; per-ticket try/except; writes `decisions.jsonl`, `metrics.json`, `metrics.md` with every Build Spec §04 figure (stubs allowed for not-yet-built parts); all / seen / novel columns (T-30). Built **first** so every later component is measured the day it lands. |
| B-06 | Intent and urgency classifier (FR-02) | 5 | Must | B-02 | Embedding + logistic regression trained on development tickets, calibrated; saved model loads in < 2 s; **T-03–T-05** pass; per-class precision/recall and calibration table (cross-validated on dev) in `metrics.md`. Optional: PR-B1 baseline comparison on 50 tickets. |
| B-07 | Routing logic and thresholds (FR-04, FR-05) | 3 | Must | B-04, B-06 | Hard rules then thresholds; plain-English reason; threshold sweep table saved (T-12) and chosen values in config; **T-09–T-11** pass. |
| B-08 | Answer generation with citations (FR-06) | 5 | Must | B-04, B-07 | PR-B3 v1.0 loaded from `prompts/`; JSON parsed with one retry; citation IDs checked in code; automation notice appended; **T-13–T-15** pass; responses cached. |
| B-09 | Guardrails and validation (FR-07) | 5 | Must | B-08 | PII + forbidden-claim checks in code, PR-B5 grounding check, fail closed; blocks become escalations; every check logged; **T-16–T-19** pass. |
| B-10 | Decision logging (FR-09) | 2 | Must | B-07 | SQLite + JSONL with all FR-09 fields incl. prompt IDs/versions; **T-22, T-23** pass; harness reconciles log count with tickets processed. |
| B-17 | Escalation handoff package (FR-08, FR-10) | 3 | Must (package) / Should (queue order) | B-07 | PR-B4 + no-model fallback; **T-20, T-21** pass; queue sorted urgency-first (T-24). |
| B-18 | Failure handling (FR-12) | 4 | Must | B-08 | Timeout, backoff with jitter on 429/5xx, circuit breaker, degrade-to-escalation; **T-27–T-29** pass including provider fully disconnected. |
| B-11 | **First full unattended run over the full validation set (THE GATE)** — the hidden set isn't available, so this is the 80 validation tickets plus a synthetic file you've never opened in code | 3 | Must | B-05, B-09, B-10, B-17, B-18 | Started once, left alone, finishes; every ticket is a sent reply or a logged escalation; metrics report appears; log reconciles. Re-run from a **fresh clone** following the README literally. |
| B-19 | Test suite command and README | 3 | Must | B-11 | `python -m pytest tests/ -v` runs all T-xx tests (provider mocked so tests run offline); README covers setup → index build → run → tests, verified on a fresh clone (A1, A12). |
| B-16 | **PRD revision + Stage 5 revision log** (compulsory) | 2 | Must | B-11 | Every PRD change recorded with what evidence from the build caused it (e.g. thresholds, latency target, FR-04 scope). |
| B-12 | Monitoring and dashboards | 3 | Should | B-10 | Per-run metrics history (append each run's `metrics.json`) and a simple view (Markdown table or static HTML chart): auto-answer rate, guardrail blocks by type, latency p95, provider errors. |
| B-13 | Continuous integration pipeline | 2 | Should | B-19 | CI (e.g. GitHub Actions / GitLab CI) runs lint + tests on every push with the provider mocked; badge in README. |
| B-14 | Fairness audit (NFR-06) | 4 | Must | B-11 | Segment table (fluency, tier, region) on validation with sample sizes; gap vs 5-pt condition; seen/novel caveat stated; method written up. |
| B-20 | Governance pack | 6 | Must | B-11 | Risk register (from Stage 1 first pass, now with likelihood/impact/owner), incident procedure someone could follow at 2 a.m., "never do" list with the mechanism enforcing each, decision-log description. |
| B-21 | Evaluation write-up | 3 | Must | B-11, B-14 | Metrics carried through to business outcomes; judge agreement checks (PR-E1/E2 vs hand scores) done; number of validation runs and dates recorded. **The interpretation is yours to write.** |
| B-15 | Report, video and submission package | 19 | Must | all | Report 20–30 pp (≈10 h); video recorded twice, 18–22 min, includes the full unattended run (≈6 h); archive named `FirstnameLastname_Capstone_Submission.zip` with the four folders, fresh-clone check passed (≈3 h). |
| B-22 | Effort log | ongoing | Must | — | Updated at least every second day from Section 6. |

**Totals:** week two (B-01–B-11, B-17, B-18, B-19) ≈ 49 h · week three (B-12–B-16, B-20, B-21, B-15) ≈ 39 h.

---

## 3. Week two in detail

Aligned with the Build Specification's daily checkpoints.

| Day | What will be finished by the end of the day | Hours | Risk to this |
|---|---|---|---|
| **Monday** | B-01 environment working with a real model call; B-02 ingest (T-01, T-02); **B-05 harness skeleton** running a stub pipeline over all 80 validation tickets and writing a metrics file. *Checkpoint: one normalised ticket printed per channel.* | 11 | Dependency pins don't resolve (likely) — budget the first hour for it; provider key/limits. |
| **Tuesday** | B-03 chunking + B-04 retrieval (T-06–T-08); retrieval hit rate showing in the harness report. *Checkpoint: known question returns the right passage.* | 5 (+ Monday spill) | Chroma version issues; chunking choice needs a second attempt. |
| **Wednesday** | B-06 classifier with calibration; B-07 routing with threshold sweep; B-10 logging. *Checkpoint: 20 tickets run, every decision in the log has a reason.* | 10 | Calibration on 22 classes × 500 tickets is noisy; urgency accuracy capped by label conflicts (expected, not a bug). |
| **Thursday** | B-08 generation (PR-B3); B-09 guardrails (PR-B5 + code checks); B-17 handoff package. *Checkpoint: engineered ticket is blocked.* | 13 | Small model breaks JSON or over-hedges; free-tier rate limits during iteration — **cache from the first call**. |
| **Friday** | B-18 failure handling; **B-11 THE GATE — full unattended run**, then fresh-clone re-run; B-19 tests + README. *Checkpoint: start it, leave the room, come back to a metrics report.* | 10 | Run dies on ticket 40 (rate limit, encoding, empty retrieval). If behind on Wednesday, **cut scope, never the run** — see Section 5. |

---

## 4. Week three in detail

| Day | What will be finished by the end of the day | Hours | Risk to this |
|---|---|---|---|
| **Monday** | B-16 PRD revision + Stage 5 log; fix anything the gate run exposed; B-13 CI green. | 7 | Gate fixes overrun — they take priority over everything below. |
| **Tuesday** | B-14 fairness audit; B-21 evaluation write-up (judge agreement checks, figures carried to business outcomes). | 7 | Non-fluent segment small (15 novel tickets) — report the limit rather than over-claim. |
| **Wednesday** | B-20 governance pack; B-12 monitoring view. **Video first take recorded** (the pack: record by mid-week). | 9 | First take runs long — that's its purpose. |
| **Thursday** | Report written end to end (B-15); effort log reconciled; AI-use declaration written. | 8 | Report sections that depend on your own judgement (problem statement, interpretation, reflection) take longest. |
| **Friday** | Video second take; final fresh-clone check; archive packaged and named correctly. | 6 | Video file size → submit a link file instead. |
| **Final presentation and submission** | Uploaded before 23:59 on [[your deadline]]. | — | — |

---

## 5. What you will drop if you run out of time

Rule: never cut the gate run, the blocking guardrail, the decision log, the hard escalation
rules (FR-04) or the test command. Cut features around them.

| Item | Cut order | Consequence of cutting it | What you will say about it in the report |
|---|---|---|---|
| PR-B2 query rewrite and PR-B1 LLM classification baseline | 1st to go | No evidence on whether rewriting helps non-fluent tickets; classifier choice argued from principle rather than a head-to-head | "Considered; deferred. Raw-text retrieval used; fluency segment in the fairness audit is where its absence would show." |
| B-12 dashboard → reduced to the per-run `metrics.md` history | 2nd to go | No visual monitoring; monitoring section of the report is thinner | "Metrics are emitted per run and appended to history; a dashboard is the next step." |
| PR-B4 model-written handoff summary → no-model fallback package only; FR-10 queue ordering | 3rd to go | Escalations still carry classification, sources and reason, but no written summary or uncertainty sentence; Daniel's main request only half-met | "Fallback package shipped; model summary specified (PR-B4) but not enabled." |
| Generation for all intents → generation for the top `[[N]]` answerable intents, everything else escalates with a package | Emergency only (if behind at Wednesday) | Auto-answer rate and FCR lower | "Scope narrowed to protect the end-to-end run, per the Build Specification's guidance." |

---

## 6. Daily check-in record

| Date | Finished since yesterday | Doing today | Blocked by |
|---|---|---|---|
| [[ ]] | | | |
| [[ ]] | | | |
| [[ ]] | | | |
