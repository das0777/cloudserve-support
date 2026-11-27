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

## D-10 Routing: policy rules, then two thresholds (thresholds provisional, owner to confirm)
`src/cloudserve/routing.py`, as specified in FR-04/FR-05: intent fallback → never-automate intent
→ never-automate alternative ≥ 0.20 → no documentation → confidence < `CONFIDENCE_THRESHOLD`
→ best passage < `ROUTE_MIN_RETRIEVAL_SCORE` → answer automatically. Pure function, no
model call; same input gives the same action and reason (T-11).

Provisional values: confidence 0.80, retrieval score 0.30, policy alternative 0.20. Sweep
(T-12): `docs/routing_sweep.md`, made with `python -m evaluation.routing_study` using
out-of-fold intent scores on the 500 development tickets.

Measured facts for the owner:
- Must-not violations: 0 at every threshold pair in the sweep, and 0 on validation.
- After the policy rules, the unsafe share of automatic routes stays at 21–29% at every
  threshold pair; raising thresholds mainly removes correct automatic routes (at retrieval
  0.30: confidence 0.50 → 308 right / 102 unsafe; 0.80 → 285 / 99; 0.95 → 220 / 79).
  A learned "answerable" or "route" model on the embeddings did no better (prototype, not kept).
- Cause: identical development text carries conflicting `expected_route` labels in 35 of 78
  repeated bodies (`answerable_from_docs` 41 / 78), while `intent` and
  `must_not_auto_respond` never conflict. Routing accuracy ceiling for any text-only router:
  88.8% on development.
- All 15 development tickets labelled escalate although answerable and not must-not are
  high urgency; urgency is predicted at ~50% (D-08), so no urgency rule was added.
- Validation (0.80 / 0.30, before D-11): routing accuracy 77.5% (seen 85.5%, novel 50.0%); 66 routed
  automatically, 18 of them labelled escalate (17 labelled unanswerable, 1 high urgency),
  0 missed. Fluent 83.6% vs non-fluent 57.9% routing accuracy (n = 61 / 19).
- 4 of those 18 are in the categories PRD FR-04 left open: data residency (VAL-0026, -0037,
  -0066) and a billing dispute (VAL-0072).
- In the design, the next safeguard for unanswerable tickets is generation (PR-B3
  `can_answer=false` escalates, T-14) and the grounding check (B-09).

## D-11 Data residency and billing disputes always go to a person (owner decision 2026-11-21)
Extends FR-04 beyond the four intents the labels mark `must_not_auto_respond`.
- **Data residency**: the `data_residency` intent joins the policy set, both as the predicted
  intent and as an alternative ≥ 0.20 (`routing.POLICY_INTENTS`).
- **Billing disputes**: there is no dispute intent; disputes sit inside `billing_query` among
  routine invoice questions. A billing or quota ticket escalates when its wording disputes a
  charge (`routing.DISPUTE_PATTERN`: charges for something not used, refund, dispute,
  overcharged, charged twice, not authorised…). Routine questions ("invoice higher than
  usual", "billing period") still answer automatically. On the supplied data the pattern
  matches only the "charges for a service we do not use" tickets.

Measured effect, for the owner's write-up (thresholds 0.80 / 0.30):

| | Before | After |
|---|---|---|
| Validation: unsafe automatic routes | 18 | 14 |
| Validation: missed automatic answers | 0 | 9 |
| Validation: routing accuracy | 77.5% | 71.3% |
| Validation: escalation rate (target ≤ 30%) | 17.5% | 33.8% |
| Validation: routing accuracy seen / novel | 85.5% / 50.0% | 74.2% / 61.1% |
| Validation: routing accuracy fluent / non-fluent | 83.6% / 57.9% | 73.8% / 63.2% |
| Development sweep: right / unsafe automatic routes | 285 / 99 | 255 / 89 |

The labels disagree with the policy on most of the affected tickets: 21 of 29 development
and 3 of 6 validation data-residency tickets are labelled `auto_respond`, as are 9 of 11
development and 6 of 7 validation tickets matching the dispute wording. The labelled
`must_not` metric is unchanged (0); the policy escalations count as missed answers against
the labels. Sweep table regenerated: `docs/routing_sweep.md`.

## D-12 Answer generation: whole articles in, fail closed on citations (provisional)
`src/cloudserve/generate.py` with prompt `prompts/PR-B3_answer_v1.0.md` (PR-B3 as drafted, loaded
by ID; ID and version logged on every answered or attempted ticket).
- **Input**: every section of the top `GENERATION_ARTICLES` = 3 matched articles (hit@3 95.5%
  on development, D-06), so the Resolution steps are present even when Symptoms matched best.
  Ticket and passages are HTML-escaped inside their tags (injection defence).
- **Output handling, all in code**: unusable JSON → one retry with a corrective note, then
  escalate; `can_answer=false` or empty text → escalate with the model's unanswered points in
  the handoff; any cited ID that is not a supplied chunk or a supplied article → escalate
  (never silently stripped); an answer with no citation → escalate. Citing a whole supplied
  article (`[DOC-API-003]`) is accepted, because small models often cite at article level.
- **Notice**: a source list and the automation notice are appended by code (T-15). The notice
  wording in `generate.AUTOMATION_NOTICE` is a placeholder for the owner to approve.
- **Cache**: successful responses cached on disk by hash of prompt ID, version, model,
  messages and max_tokens (`LLM_CACHE=1`); failures never cached. Each decision logs fresh
  calls and cache hits (NFR-07).
- Not yet measured against a real model: no API key configured.

## D-13 Validation: two code checks plus a model grounding check, fail closed (provisional)
`src/cloudserve/validate.py`; every generated answer gets all three checks, each logged with its
result and detail even when it passes (T-19). Any failure blocks the answer and escalates it.
- **private_data** (code): email, phone, Luhn-valid card number, keys/tokens (sk-/pk-, AKIA,
  GitHub tokens, Bearer, JWT, 32+ hex), IPv4, any `CUST-` ID other than the ticket's own, and
  any of the 388 development-set customer names other than the ticket's own. Values that
  appear verbatim in the supplied passages are allowed.
- **forbidden_claims** (code): the three `must_not_claim` items on all 200 past resolutions
  (refund issued; fixed on our side; a specific fix date), as patterns. Tuned so that the 200
  reference replies and all 29 articles pass: DOC-BILL-002's "The credit was applied to the
  next invoice" is a cause, not a claim; "resolved by restarting" is allowed, "resolved by our
  engineers" is not.
- **grounding** (model, `prompts/PR-B5_grounding_v1.0.md`): the answer is split into sentences
  by code; the model returns one verdict per sentence; any `unsupported` blocks. Unusable
  output gets one corrective retry; still unusable, or provider failure → blocked.
  `GROUNDING_CHECK=0` turns it off (logged as disabled).
- Only the model-written text is checked; the source list and notice are code-added.
- A blocked draft goes into the handoff for the agent, except when private data was found.
- If the validator itself can't run, the answer is blocked.
- Not yet measured with a real model: the PR-B5 seeded catch-rate / false-block test (20 drafts)
  needs the API key. Same-model-family judge is a known weakness (Prompt Library PR-B5).

## D-14 Decision log: append-only SQLite plus the JSONL mirror
`src/cloudserve/decision_log.py`, written by the harness for every ticket (FR-09, NFR-05).
- `runs` (one row per run: input file hash, pipeline version, settings) and `decisions` (one
  row per ticket): every FR-09 field as its own column, plus the complete decision as JSON, so
  a decision can be reconstructed from its row alone (T-23).
- Input hash: SHA-256 of the ticket as received, excluding `labels` and `history`, so a
  ticket hashes the same in labelled and unlabelled files.
- Append-only enforced by SQLite triggers: UPDATE/DELETE on `decisions` and DELETE on `runs`
  abort; a run row can only be closed once.
- Committed per ticket (WAL mode): a crash keeps every decision logged before it.
- If the database can't be opened or written, the run continues on `decisions.jsonl` and
  the report says the log does not reconcile, so the gate run never dies on the log.
- Reconciliation at the end of every run: JSONL lines and database rows must both equal
  tickets processed.
- Run IDs are `UTC timestamp + 6 random hex` so two runs in the same second never collide.
- The log holds customer text (handoff summary, answers); it lives in `storage/`, which is
  git-ignored.

## D-15 Provider failure handling: pace, retry, break the circuit (values provisional)
`src/cloudserve/llm.py` (FR-12, B-18). Every model call (answers and grounding checks):
- **Pacing**: at least `LLM_MIN_INTERVAL_SECONDS` = 3.2 s between calls, to stay under the
  free tier's per-minute limit (about 20 requests a minute as last known; to be confirmed on
  the owner's account).
- **Retries**: up to `LLM_MAX_ATTEMPTS` = 3 on rate limits, timeouts, connection errors and
  5xx; wait `2 s × 2^n` plus random jitter, or the provider's `Retry-After`, capped at 30 s.
  The SDK's own retries stay off (D-05), so every retry is counted.
- **Circuit breaker**: when a call has used all its attempts, model calls are skipped for
  `LLM_BREAKER_COOLDOWN_SECONDS` = 60; skipped calls fail at once ("circuit_open"), and the
  first call after the pause decides whether to resume.
- **Hard stops**: no key, a rejected key (401/403) or an exhausted daily quota (a 429 whose
  message mentions a daily/per-day limit) keep the breaker open for the rest of the run,
  because retrying cannot help.
- **Effect on tickets**: any provider failure escalates the ticket, with the cause in plain
  English in the reason and `degraded = "provider <kind>"`. A grounding check that fails for
  provider reasons is degraded, not a content block. Counters (calls, attempts, retries,
  failures, skipped calls, breaker trips, seconds waited) go into `metrics.json` / `metrics.md`.
- **Tested** (T-27): the real SDK client pointed at a dead local port; the 80-ticket run
  completes, one ticket uses all 3 attempts, the breaker spares the rest, every auto-routed
  ticket escalates with its cause. (T-28): simulated 429s show exponential backoff with jitter.
- **Free-tier budget risk for the gate**: each automatically answered ticket needs about two
  calls (answer + grounding). At the last known free limit of about 50 requests a day without
  purchased credits, a 120-ticket run could exhaust the quota part-way; the run still
  completes, with the remaining tickets escalated as "quota_exhausted". Cached responses make
  re-runs free.

## D-16 Handoff package and escalation queue (provisional)
`src/cloudserve/handoff.py` (FR-08, FR-10).
- **One package shape for every escalation**, including unreadable tickets and pipeline
  errors: summary, summary_source, why_escalated, intent (with model guess and alternatives),
  urgency, articles, draft_reply, uncertainty, system_notes, customer (channel, tier, region,
  received_at). An empty field says so explicitly ("none found", "none: …", "withheld: …"),
  so T-20 is checked as "every field present and non-empty".
- **Summary**: PR-B4 (`prompts/PR-B4_handoff_v1.0.md`) when the provider is available; the
  ticket's subject and the start of its body (≤ 200 characters, cut at a word) when it isn't,
  or when its output is unusable (T-21). `HANDOFF_SUMMARY=0` turns model summaries off to save
  free-tier calls. A summary failure never marks the ticket degraded.
- **Uncertainty**: PR-B4's statement when available; otherwise the system's own notes.
  `system_notes` always carries the deterministic notes from the pipeline.
- **Drafts**: a blocked draft goes to the agent, except when it contained private data or
  could not be checked ("withheld").
- **Queue**: `escalation_queue.json` with each run, ordered by predicted urgency (high, medium,
  low), then oldest first; tickets without a timestamp last within their urgency. Urgency is
  predicted at about 50% (D-08), so the order is only as good as that.
- **Fix found while testing**: the private-data check repeated the value it found in its
  detail, which reached the handoff and the decision log. Found values are now masked to
  first character and length.
- **Budget**: PR-B4 adds one call per escalation (cached on re-runs).

## D-17 Repository shaped to the Submission Guide
- Application code moved to `src/cloudserve/` (src layout), installed with
  `pip install -e . --no-deps` after the pinned requirements; `pyproject.toml` declares no
  dependencies so `requirements.txt` stays the single source of versions. The code finds the
  repository root (the folder with `data/` and `prompts/`) by searching upward, or from
  `CLOUDSERVE_ROOT`.
- `.github/workflows/ci.yml`: README install, tests and an unattended validation run on
  Linux, Windows and macOS, without a model key. Not yet run: the repository has no remote.
- `tests/test_no_credentials.py` scans every tracked file for credential-like strings; test
  values that must not leak are no longer shaped like keys. Older commits still contain the
  previous obviously fake, key-shaped test strings (in four test files); history was not
  rewritten.
- `docs/architecture.md` (components, flow diagram, state, failure behaviour) and
  `ATTRIBUTION.md` (AI-generated code and third-party material) added.

## D-18 Model: Nemotron 3.5 Super (free), with room to reason (owner decision 2026-11-27)
- The course default `meta-llama/llama-3.1-8b-instruct:free` is no longer offered free on
  OpenRouter (404, "unavailable for free", paid version only). Of the 11 free models listed on
  2026-11-27, tested with the owner's key: `google/gemma-4-31b-it:free` and
  `google/gemma-4-26b-a4b-it:free` were "rate-limited upstream" (Google's shared free pool) on
  every attempt; `nvidia/nemotron-3.5-super-vl:free` answered a real validation ticket
  (VAL-0060) with correct citations and passed all three guardrails. The owner chose Nemotron.
- Nemotron reasons before answering: about 20 s per call. Its first handoff summary came back
  empty at 300 tokens (reasoning used the allowance) and fell back to the no-model summary.
  Prompts re-issued as **v1.1** with the text unchanged and larger allowances: PR-B3 700 → 3000,
  PR-B5 900 → 3000, PR-B4 300 → 1500 (v1.0 files kept). `LLM_TIMEOUT_SECONDS` 30 → 120. The
  smoke check now allows 512 tokens.
- Consequence for the targets: per-ticket latency will be far above the < 3 s p95 target.
- Account limits read on 2026-11-27: 1,000 free-model requests a day.
- Provider error bodies carried the account's OpenRouter user ID into error text, which would
  have reached the decision log and handoffs. `llm.scrub()` now removes it and shortens error
  text where every `LLMError` is created.
- With a real key in `.env`, tests that build the pipeline started calling the provider. The test
  setup now blanks the key unless `RUN_LIVE=1`, so `python -m pytest` is always offline.

## D-19 Empty replies: low reasoning effort, and retry (2026-11-27)
- In the first full validation run with Nemotron, 3 of the first 11 tickets escalated as
  "provider empty": the model returned no answer text. Re-sending one of those prompts worked
  (25 s, 1,820 of 2,387 completion tokens spent reasoning), so the failure is intermittent; the
  likely cause is reasoning that sometimes runs past the 3,000-token allowance.
- `LLM_REASONING_EFFORT=low` (OpenRouter's reasoning control, ignored by non-reasoning models):
  on the same prompts, 16–19 s instead of 25–160 s, 1,100–1,400 reasoning tokens, and answers
  still correct and cited. Part of the response-cache key.
- An empty reply is now retried (same 3 attempts) but never trips the circuit breaker, because
  it is a model quirk, not an outage; the error records finish_reason and token counts.
- The run was stopped after 11 tickets and restarted with the fix; the three tickets were
  re-checked live and none came back empty (VAL-0001 needed two retries).
- Seen in the same check: two answers were blocked by the grounding check over one sentence in
  which the model describes what "the passages" do not cover. Counted in the full run before
  deciding on a prompt change.

## D-20 Prompts v1.2: answer without framing; compact grounding verdicts (2026-11-27)
Prompted by the first full validation run with Nemotron (`evaluation/results/validation_nemotron_v1.1/`,
FCR 30.0%, escalation rate 56.3%), where all 13 guardrail blocks came from the grounding check:
- 6 answers were blocked over an opening framing or verdict sentence ("Your issue matches…",
  "Yes, this is expected.") and 2 over a sentence saying what "the passages" do not cover.
- 5 were blocked because the grounding judge's own reply was empty or unusable. Inspection of the
  cached replies showed verdict lists **cut off mid-JSON**: long answers (up to 26 "sentences")
  times a verdict with a passage ID each, plus reasoning, exceeded 3,000 tokens; two replies
  had started repeating themselves.

Changes (owner decision to refine and rerun):
- **PR-B3 v1.2**: rules 8 and 9 added: start with the first useful fact or step, no opening
  restatement or uncited verdict; never mention passages or documentation in the reply, and put
  uncovered points in `unanswered_points`. Rules 1–7 unchanged word for word.
- **PR-B5 v1.2**: "no_claim" defined explicitly (greetings, offers of help, a sentence that only
  restates the customer's problem or only introduces the steps); every fact, cause,
  recommendation and step must still be supported. Compact verdicts without `passage_id`;
  `max_tokens` 3,000 → 6,000.
- **Sentence splitting**: a citation after the full stop ("Do X. [DOC-…]") was being sent to the
  judge as a sentence of its own, doubling the verdict list; it now stays with its sentence.
- New test: a newer prompt version must contain every numbered rule of the version before it.

Checked on the 8 tickets blocked over framing or "passages" sentences, plus the 3 whose
grounding replies were cut off: all 11 now pass grounding.
The full rerun is `evaluation/results/validation_nemotron_v1.2/`.
