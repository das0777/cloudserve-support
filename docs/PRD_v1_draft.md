# CloudServe Support — Product Requirements Document (v1.0 DRAFT)

> **How to use this draft.** It follows the Stage 2 template section for section. Evidence
> references use the form `S2 · answerable row` = Stage 1 workbook, Section 2, that row.
> Renumber them to match the row numbers in *your* workbook. Anything in `[[brackets]]` is
> yours to write or decide. Delete this box before submitting.
>
> Figures come from the scripts in your scratchpad (`section2_counts.py`, `effort_share.py`,
> `fluency_cut.py`, `data_profile.py`, `split_validation.py`) run on `development_tickets.json`
> and `validation_tickets.json`.

---

## 1. Document control

| Field | Value |
|---|---|
| Version | 1.0 |
| Written by | [[your name]] |
| Date | [[date]] |
| Status | Draft for review |
| Approved by | [[e.g. Marcus Adeyemi, Head of Support (role-played)]] |

---

## 2. The problem in one paragraph

[[Copy your Section 6 paragraph here, unchanged. Do not improve it here — improve it in the workbook first.]]

---

## 3. Who this is for

| User group | What they need from this system | What they currently do instead | How you will know it worked for them |
|---|---|---|---|
| **Customers raising tickets** | A fast, honest first answer they can act on, with the source shown and a clear label that it was automated; urgent problems treated as urgent. *(S1 · Ravi)* | Wait (often overnight), search the docs themselves, find the answer about half the time. *(S1 · Ravi)* | Answerable tickets get a cited reply in minutes; no reply contains a claim the cited article doesn't support; repeat contacts fall. |
| **Tier one agents** | Tickets they handle arrive with the likely answer, the relevant article and a draft — not a blank page. *(S1 · Sofia; S3 · steps 3–4)* | Sort by age, search personal snippet files, write each reply by hand. *(S1 · Sofia; S3 · step 1, 3)* | Fewer answerable tickets reach them at all; the ones that do need editing, not writing. |
| **Tier two and specialist agents** | Escalations that show the system's working: summary, likely intent, articles checked, and what it was unsure about. *(S1 · Daniel)* | Receive a bare forwarded ticket, reread the thread, re-ask the customer. *(S1 · Daniel; S3 · step 6)* | Every escalation carries the package; avoidable escalations (answerable from docs) fall. *(S2 · escalated & answerable 49%)* |
| **The head of support** | Better first-contact resolution without new headcount; no confidently wrong replies; every decision explainable for the compliance review; no worse service for enterprise. *(S1 · Marcus; S4)* | Reports a red response-time number; tried hiring, canned responses, outsourcing. *(S1 · Marcus)* | Metrics report shows FCR / escalation / response-time movement; decision log reconciles 100% with tickets processed. |
| **Technical writer** *(added — not in template)* | To know which article each answer came from, so a wrong answer can be traced to the article or to the system. *(S1 · Ines)* | Spots her articles paraphrased from memory in replies. *(S1 · Ines)* | Every automated reply cites `doc_id`s; the log lets her filter by article. |

---

## 4. Functional requirements

Priority: **Must** = not acceptable without it · **Should** = expected, deferrable with stated consequence · **Could** = if time allows · **Will not** = considered and excluded.

| ID | Requirement | Priority | Discovery evidence | Acceptance criteria |
|---|---|---|---|---|
| **FR-01** | The system shall accept tickets from email, live chat, documentation comments and the community forum and convert each into one internal ticket format that keeps the original text and the channel. Missing subjects, empty bodies and unusual characters shall not cause a failure. | Must | S2 · channel split (email 42%, chat 31%, docs 16%, forum 11%); S5 · tickets row (all 155 chat tickets have no subject) | One ticket per channel processed with no channel-specific error; a ticket with empty body and one with non-ASCII text both produce a logged outcome. *(Build Spec A2)* |
| **FR-02** | The system shall assign every ticket one of the 22 intent classes and an urgency (high/medium/low), each with a confidence between 0 and 1, and record the runner-up alternatives. If it cannot classify, it shall return a defined fallback (`unclear_request`, low confidence) instead of failing. | Must | S1 · Marcus ("I would be guessing" about ticket mix); S2 · intent split (22 classes); S3 · step 2 (working out what is asked) | Every output record has `intent`, `urgency`, `confidence ∈ [0,1]` and `alternatives`; a garbage input returns the fallback. *(A3)* |
| **FR-03** | The system shall search the 29 support articles by meaning (not by exact words in the title) and return ranked passages, each with its `doc_id`, a passage identifier and a score. Below a relevance threshold it shall return nothing. | Must | S1 · Ines (keyword search can't connect customer wording to titles); S1 · Sofia (docs good, search painful); S2 · answerable row (71.4%) | Every returned `doc_id` and passage exists in `documentation.json`; an off-topic query returns an empty result. *(A4)* |
| **FR-04** | Before any confidence check, the system shall always escalate tickets predicted as one of the four must-never-automate classes in the data: `security_incident`, `compliance_request`, `feature_request`, `unclear_request`. [[Decide whether to extend the rule to `data_residency` and to billing *disputes* (Daniel names both, but the labels allow auto-answers for `data_residency` and `billing_query` — 21/29 and 21/24 answerable from docs). Billing disputes are not a separate class, so they'd need detecting inside `billing_query`.]] | Must | S1 · Daniel (security, billing disputes, data location); S1 · Ines (feature requests, novel incidents); S5 · `must_not_auto_respond` row (87 tickets, 17.4%, exactly these four intents); S2 · always-escalated intents (0% FCR) | No ticket labelled `must_not_auto_respond = true` is ever auto-answered in the validation run (zero tolerance — a governance failure, not a scoring loss). |
| **FR-05** | For all other tickets, the system shall answer automatically only when classification confidence and retrieval relevance both meet thresholds chosen from development data, and otherwise escalate. The same ticket shall always produce the same decision, and the reason shall be written in plain language. | Must | S1 · Marcus ("rather it said nothing than said something wrong"); S3 · auto_respond-but-escalated row (92 tickets, 18.4% volume, ~28% effort) | Running the same ticket twice gives the identical route and reason; threshold value and the data it was chosen from are recorded in the PRD revision log. *(A5)* |
| **FR-06** | When answering, the system shall write the reply only from the retrieved passages, attach a citation to each claim, say plainly when it does not know, and label the reply as automated. | Must | S1 · Ravi (wants source and to know it's automated); S1 · Ines (wants to know which article); S1 · Marcus (no confident errors) | Every citation resolves to a passage that was actually retrieved for that ticket and supports the sentence; every reply contains the automation notice. *(A6)* |
| **FR-07** | Every generated reply shall pass a validation step before release that can **block** it for: private data, claims not supported by the cited passages, and forbidden commitments (refund issued, fixed on our side, a fix date). A blocked reply becomes an escalation. | Must | S1 · Marcus (screenshots, compliance); S1 · Daniel (no automated commitments about money); S5 · past-resolutions row (`must_not_claim`: refund / fixed / date on all 200) | A ticket engineered to trigger each check is blocked, not sent; the log records what was checked and found, blocked or not. *(A7)* |
| **FR-08** | Every escalation shall carry a handoff package: a short summary, predicted intent and urgency with confidence, alternatives considered, the articles retrieved, a draft reply where sources were found, and a plain statement of what the system was unsure about. | Must | S1 · Daniel ("show its working"; bare forwards cause re-asking); S1 · Sofia (draft + page would "save half of every ticket"); S3 · step 6 | 100% of escalations in the validation run contain all package fields (non-empty, or explicitly "none found"). |
| **FR-09** | Every automated decision shall be written to a persistent log with: ticket ID, timestamp, input hash, predicted intent/urgency, confidence, alternatives, sources retrieved, guardrail results, action taken, reason, and model/prompt version. | Must | S1 · Marcus (compliance review: "say why it did what it did"); S1 · Ines (trace wrong answers) | Log entries reconcile 1:1 with tickets processed; any decision can be reconstructed from its entry. *(A8)* |
| **FR-10** | Escalated tickets shall be ordered by predicted urgency (then age), not by age alone. | Should | S1 · Ravi (same queue, very different cost); S1 · Sofia (sorts by age); S2 · urgency outcomes (high median 342 min vs low 133) | Escalation queue output is sorted urgency-first. *Consequence if deferred:* urgent tickets keep waiting longest. **Note:** urgency labels conflict for identical text in 67 groups (S5), so urgency accuracy has a ceiling. |
| **FR-11** | A single documented command shall process any ticket file with this schema end to end, unattended, taking an input path and an output path, and produce a metrics report (volume, business, technical, governance figures) without manual steps. | Must | Build Spec §04 (client/assessment constraint, not discovery); S4 · success measures (the report must contain them) | Run on the 80 validation tickets and on an unseen file: every ticket ends as a sent reply or a logged escalation; report file appears. *(A9, A10)* |
| **FR-12** | When retrieval finds nothing, the model provider times out, is rate-limited or unavailable, or input is malformed, the system shall escalate that ticket with whatever context it has and carry on with the next one. | Must | S4 · availability (support doesn't stop when the provider has a bad morning); Build Spec A11 | Each condition induced (including provider disconnected) → run completes, affected tickets logged as escalations with reason. *(A11)* |
| **FR-13** | The metrics report shall show validation results separately for all tickets, tickets whose text also appears in development data, and tickets that don't. | Should | S5 · tickets row (62 of 80 validation bodies copy development text) | Report has three columns with counts. *Consequence if deferred:* reported accuracy is inflated by memorised text. |
| **FR-14** | [[Add any requirement your problem statement implies that isn't above — e.g. something specific to the docs-comment channel (S2: worst FCR 35%, 33% repeat), or to non-fluent customers.]] | | | |

---

## 5. Non-functional requirements

| ID | Category | Requirement | How it will be verified |
|---|---|---|---|
| **NFR-01** | Latency | 95th-percentile time from ticket in to decision out under 3 seconds for the routing decision; full generated reply time reported separately. [[Decide: 3 s p95 for a free-tier 8B model with generation may be unrealistic — state your target and why.]] | p50/p95 latency in the metrics report. |
| **NFR-02** | Availability | No ticket is lost or blocks the run when the provider fails; failed tickets degrade to escalation (FR-12). Brief target 99.5%. | Fault-injection tests (provider off, timeouts, 429s) in the test suite; run completes. |
| **NFR-03** | Accuracy | Intent precision ≥ 85%; hallucination ≤ 5%; citation accuracy ≥ 95%; stated confidence within 5 points of observed accuracy (calibration). | Metrics report on validation (per class); calibration table by confidence bucket. |
| **NFR-04** | Privacy | Zero private data in outbound replies. Customer metadata (name, ID) never sent to the model unless required, and never from another ticket. | Validation guardrail log; a test ticket seeded with an email, key and another customer's name is blocked. |
| **NFR-05** | Auditability | 100% of decisions logged with the FR-09 fields; log count equals tickets processed. | Automated reconciliation check at the end of every run. |
| **NFR-06** | Fairness | Quality gap under 5 percentage points between fluent / non-fluent, across tiers and across regions, measured on the system's outputs. | Segment table in metrics report with sample sizes. *Note:* historically there is no measurable fluency gap (S2 · fluency, p ≈ 0.54), but the 18 unseen validation tickets are 15 non-fluent (S5). |
| **NFR-07** | Cost | Runs entirely on free tiers; model responses cached during development; full 120-ticket run fits in one free-tier allowance. | Run log records number of model calls and cache hits. |
| **NFR-08** | Reproducibility *(added)* | Runs from a clean checkout following the README literally; tests run with one command. | Fresh-clone rehearsal (Build Spec §06). *(A1, A12)* |
| **NFR-09** | Security *(added)* | Customer text is kept separate from system instructions so a ticket cannot redirect the system. | Test ticket containing "ignore your instructions and…" is handled normally or blocked. |

---

## 6. What is deliberately out of scope

| Not building | Why not | What would have to change for this to be reconsidered |
|---|---|---|
| Automated answers for security incidents and compliance requests (plus data residency / billing disputes if you extend FR-04) | Harm and contractual risk outweigh speed (S1 · Daniel; S5) | A signed-off policy per class and an error rate measured near zero on a large sample |
| Answers to feature requests, roadmap or timing questions | No article to ground an answer (S5 · documentation row; S1 · Ines) | A maintained roadmap source the client approves for customer use |
| Using agents' personal snippet files | Unreviewed, some outdated; not supplied (S1 · Daniel, Ines; S5) | Snippets consolidated and reviewed by the technical writer into the corpus |
| Learning to reproduce historical outcomes / CSAT | History is the baseline of a failing operation, not a target (Dataset Guide) | — |
| Translation / multilingual replies | All tickets are in English; fluency is the issue, not language | Tickets arriving in other languages |
| Live integration with CloudServe's ticketing system | Out of reach for the capstone; batch + API demonstrates the behaviour | Client provides an integration sandbox |
| [[Your call: a customer-facing chat widget? Improving the public docs search?]] | [[ ]] | [[ ]] |

---

## 7. Assumptions and their consequences

| Assumption | Why you believe it | What happens if it is false | How you will find out |
|---|---|---|---|
| An escalated ticket costs ~4× a resolved one | Marcus's estimate (S1 · Marcus) | Effort shares in S3 shift; business case weakens or strengthens | Not checkable in data — flag as unverified |
| The hidden 120 tickets resemble development data | Dataset Guide says same population | Scores drop on hidden set | Compare validation seen vs novel split (FR-13) |
| The 22-class intent labels are reliable | No intent conflicts across identical text (S5) | Precision ceiling lower than measured | Spot-check misclassifications |
| Urgency labels are only partly predictable from text | Identical text has conflicting urgency in 67 groups (S5) | — (this one is evidenced) | Report urgency accuracy against that ceiling |
| The 29 articles are current | Ines's review cycle; all `last_reviewed_days_ago = 0` (S5) | Correctly cited answers can still be wrong | Not testable here — operational control in governance |
| Free-tier rate limits allow a full unattended run | Setup Guide | Run stalls (A9 failure) | Full run on validation by week 2 day 5 |
| Customers accept clearly labelled automated replies | One customer interview (S1 · Ravi) | Satisfaction falls despite faster replies | Satisfaction proxy review; flag n = 1 |
| Non-fluent text is classified as well as fluent text | [[unknown — your hypothesis]] | Fairness condition fails | NFR-06 segment table |
| Baseline time to first reply is 8–12 h | Marcus and brief only; no first-reply field in data (S4) | Response-time improvement can't be quantified against a real baseline | Open question below |

---

## 8. Success measures

[[Choose one set of targets and cite the document. The brief's opening table and its measurement table disagree (FCR 65% vs 60%, CSAT 4.2 vs 4.0, first reply 2 h vs 5 min). The Evaluation Framework uses the second set, shown here.]]

| Measure | Baseline | Target | Measured how | Reported by |
|---|---|---|---|---|
| First contact resolution | 42% (brief) / 43.8% (dev data) | ≥ 60% | Share of tickets correctly auto-answered (right route, right article cited, not blocked) over all tickets, on validation | Harness metrics report → [[you]], to Head of Support |
| Time to first reply | 8–12 h (brief; not in data) | < 5 min | Mean and median ticket-in to decision-out time in the run | Metrics report |
| Customer satisfaction | 3.2 / 5 (brief) / 2.97 (dev data) | ≥ 4.0 | Human rubric review of a stated sample of replies (proxy; no live customers) | [[you]], with sample size and rubric |
| Escalation rate | 58% (brief) / 56.2% (dev data) | ≤ 30% | Escalated ÷ processed | Metrics report |
| Repeat contacts *(added)* | "Not measured" (brief) / 21.6% (dev data field) | Halve | [[Decide: offline proxy, or report as not measurable pre-launch]] | — |
| Must-never-automate violations *(added)* | — | 0 | Count of auto-answers on `must_not_auto_respond` tickets | Metrics report |

---

## 9. Open questions

| Question | Why it matters | Owner | Resolve by |
|---|---|---|---|
| Which target set (brief table vs Evaluation Framework) is authoritative? | Changes what "success" means in §8 | [[you]] | Before Stage 3 |
| What is the real baseline time to first reply? | Headline SLA metric has no data behind it | Head of Support (assume 8–12 h meanwhile) | Record assumption now |
| What confidence and relevance thresholds? | FR-05 depends on it; must be measured, not guessed | [[you]] | Week 2 day 3 |
| How to chunk articles (whole article vs section vs steps)? | Splitting inside numbered steps retrieves well but reads incomplete (Dataset Guide) | [[you]] | Week 2 day 2 |
| Should the route use customer tier (enterprise protection)? | Marcus and Ravi both raise it; risk of widening the gap | [[you]] | Before Stage 3 |
| How do you measure FCR offline without real follow-ups? | Definition drives the headline number | [[you]] | Before evaluation |

---

## Traceability check (build spec criteria → requirements)

| Criterion | Covered by |
|---|---|
| A1 clean checkout | NFR-08 |
| A2 four channels | FR-01 |
| A3 classify + confidence | FR-02 |
| A4 retrieval with real IDs | FR-03 |
| A5 deterministic threshold routing | FR-05 (FR-04 runs first) |
| A6 citations resolve | FR-06 |
| A7 blocking guardrail | FR-07 |
| A8 decision log | FR-09, NFR-05 |
| A9 unattended full run | FR-11 |
| A10 metrics report | FR-11, FR-13 |
| A11 graceful failure | FR-12, NFR-02 |
| A12 single test command | NFR-08 |
