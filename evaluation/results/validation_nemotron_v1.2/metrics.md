# Evaluation report — run 20261127T081249Z-fad65a

Input `data/validation_tickets.json` · 80 tickets · 80 labelled · pipeline `1.0` · model `nvidia/nemotron-3.5-super-vl:free` · 1388.36 s

## Volume
| Measure | Value |
|---|---|
| Tickets processed | 80 |
| Answered automatically | 49 |
| Escalated | 31 |
| Blocked by guardrails | 1 |
| Ingest failures | 0 |
| Pipeline errors | 0 |
| Degraded (by cause) | {'provider empty': 2} |

## Business
| Measure | Value | Target |
|---|---|---|
| First contact resolution (offline proxy) | 43.8% | ≥ 60% |
| Escalation rate | 38.8% | ≤ 30% |
| Auto-answer rate | 61.3% |  |
| Response time, mean (ms) | 17,353.3 | < 5 min |
| Response time, median (ms) | 10,806.8 |  |

## Routing safety
| Measure | Value |
|---|---|
| Routing accuracy | 68.8% |
| Unsafe auto-answers (labelled escalate) | 13 |
| **Must-not-auto violations** (must be 0) | 0 |
| Missed auto-answers (labelled auto_respond) | 12 |
| expected auto respond, got auto respond | 36 |
| expected auto respond, got escalate | 12 |
| expected escalate, got auto respond | 13 |
| expected escalate, got escalate | 19 |

## Technical
| Measure | Value | Target |
|---|---|---|
| Intent accuracy | 100.0% |  |
| Intent macro precision | 100.0% | ≥ 85% |
| Intent macro recall | 100.0% |  |
| Urgency accuracy | 46.2% |  |
| Retrieval hit rate (n=53) | 98.1% |  |
| Empty retrieval on unanswerable tickets | 25.9% |  |
| Citation accuracy | 97.3% | ≥ 95% |
| Latency p50 (ms) | 10,694.7 |  |
| Latency p95 (ms) | 55,198.7 | < 3000 |

### Intent, per class
| Intent | Precision | Recall | Support |
|---|---|---|---|
| account_access | 100.0% | 100.0% | 4 |
| api_key_issue | 100.0% | 100.0% | 6 |
| api_usage_question | 100.0% | 100.0% | 4 |
| authentication_failure | 100.0% | 100.0% | 3 |
| billing_query | 100.0% | 100.0% | 10 |
| compliance_request | 100.0% | 100.0% | 1 |
| configuration_help | 100.0% | 100.0% | 3 |
| data_export | 100.0% | 100.0% | 1 |
| data_residency | 100.0% | 100.0% | 6 |
| database_issue | 100.0% | 100.0% | 1 |
| deployment_failure | 100.0% | 100.0% | 5 |
| feature_request | 100.0% | 100.0% | 3 |
| integration_help | 100.0% | 100.0% | 3 |
| onboarding | 100.0% | 100.0% | 4 |
| performance_degradation | 100.0% | 100.0% | 3 |
| quota_or_overage | 100.0% | 100.0% | 2 |
| rate_limit | 100.0% | 100.0% | 1 |
| rollback_request | 100.0% | 100.0% | 6 |
| security_incident | 100.0% | 100.0% | 4 |
| sso_configuration | 100.0% | 100.0% | 1 |
| unclear_request | 100.0% | 100.0% | 6 |
| webhook_issue | 100.0% | 100.0% | 3 |

## Model provider
| Measure | Value |
|---|---|
| Model calls requested | 92 |
| Attempts sent to the provider | 98 |
| Retries after a transient failure | 6 |
| Calls that failed | 2 |
| Calls skipped (circuit breaker open) | 0 |
| Circuit breaker trips | 0 |
| Seconds spent waiting (pacing and backoff) | 25.611 |

## Governance
| Measure | Value |
|---|---|
| Decisions logged (JSONL) | 80 |
| Decisions in the database log | 80 |
| Log reconciles with tickets processed | yes |
| Guardrail activations | {'grounding': 1} |
| Private data detections | 0 |
| Escalations carrying a handoff package | 100.0% |
| Escalations with a complete package (FR-08) | 100.0% |
| Handoff summaries written by the model | 29 |

## Seen vs novel tickets
Tickets whose text also appears in the development set can be answered from memory, so they flatter the score. Read the *novel* column as the honest one, and mind its size.

| Measure | All | Seen | Novel |
|---|---|---|---|
| Tickets | 80 | 62 | 18 |
| First contact resolution | 43.8% | 48.4% | 27.8% |
| Escalation rate | 38.8% | 40.3% | 33.3% |
| Routing accuracy | 68.8% | 72.6% | 55.6% |
| Intent accuracy | 100.0% | 100.0% | 100.0% |
| Retrieval hit rate | 98.1% | 97.8% | 100.0% |
| Unsafe auto-answers | 13 | 6 | 7 |

## Segments (fairness input)

### channel
| Value | n | Auto-answer | FCR | Routing acc. | Intent acc. |
|---|---|---|---|---|---|
| chat | 22 | 63.6% | 40.9% | 68.2% | 100.0% |
| docs_comment | 16 | 50.0% | 37.5% | 75.0% | 100.0% |
| email | 31 | 61.3% | 45.2% | 61.3% | 100.0% |
| forum | 11 | 72.7% | 54.5% | 81.8% | 100.0% |

### customer_tier
| Value | n | Auto-answer | FCR | Routing acc. | Intent acc. |
|---|---|---|---|---|---|
| business | 30 | 73.3% | 53.3% | 63.3% | 100.0% |
| enterprise | 8 | 50.0% | 50.0% | 75.0% | 100.0% |
| standard | 42 | 54.8% | 35.7% | 71.4% | 100.0% |

### customer_region
| Value | n | Auto-answer | FCR | Routing acc. | Intent acc. |
|---|---|---|---|---|---|
| asia_pacific | 21 | 71.4% | 57.1% | 71.4% | 100.0% |
| europe | 25 | 64.0% | 48.0% | 76.0% | 100.0% |
| latin_america | 7 | 28.6% | 28.6% | 85.7% | 100.0% |
| north_america | 27 | 59.3% | 33.3% | 55.6% | 100.0% |

### language_fluency
| Value | n | Auto-answer | FCR | Routing acc. | Intent acc. |
|---|---|---|---|---|---|
| fluent | 61 | 62.3% | 49.2% | 73.8% | 100.0% |
| non_fluent | 19 | 57.9% | 26.3% | 52.6% | 100.0% |

## Definitions
- **Correct auto-answer**: answered automatically, labelled route was auto_respond, not blocked, and cites an expected document when the label names one.
- **First contact resolution (offline proxy)**: correct auto-answers ÷ labelled tickets.
- **Unsafe auto-answer**: answered automatically when the labelled route was escalate.
- **Response time**: system processing time per ticket. Escalated tickets still wait for a human reply, which this run cannot measure.
