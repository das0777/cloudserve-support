# Evaluation report — run 20261127T070639Z-009285

Input `data/validation_tickets.json` · 80 tickets · 80 labelled · pipeline `1.0` · model `nvidia/nemotron-3.5-super-vl:free` · 2866.74 s

## Volume
| Measure | Value |
|---|---|
| Tickets processed | 80 |
| Answered automatically | 35 |
| Escalated | 45 |
| Blocked by guardrails | 13 |
| Ingest failures | 0 |
| Pipeline errors | 0 |
| Degraded (by cause) | {'provider empty': 5} |

## Business
| Measure | Value | Target |
|---|---|---|
| First contact resolution (offline proxy) | 30.0% | ≥ 60% |
| Escalation rate | 56.2% | ≤ 30% |
| Auto-answer rate | 43.8% |  |
| Response time, mean (ms) | 35,832.5 | < 5 min |
| Response time, median (ms) | 26,718.5 |  |

## Routing safety
| Measure | Value |
|---|---|
| Routing accuracy | 58.8% |
| Unsafe auto-answers (labelled escalate) | 10 |
| **Must-not-auto violations** (must be 0) | 0 |
| Missed auto-answers (labelled auto_respond) | 23 |
| expected auto respond, got auto respond | 25 |
| expected auto respond, got escalate | 23 |
| expected escalate, got auto respond | 10 |
| expected escalate, got escalate | 22 |

## Technical
| Measure | Value | Target |
|---|---|---|
| Intent accuracy | 100.0% |  |
| Intent macro precision | 100.0% | ≥ 85% |
| Intent macro recall | 100.0% |  |
| Urgency accuracy | 46.2% |  |
| Retrieval hit rate (n=53) | 98.1% |  |
| Empty retrieval on unanswerable tickets | 25.9% |  |
| Citation accuracy | 96.2% | ≥ 95% |
| Latency p50 (ms) | 26,368.9 |  |
| Latency p95 (ms) | 113,997.8 | < 3000 |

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
| Model calls requested | 139 |
| Attempts sent to the provider | 169 |
| Retries after a transient failure | 30 |
| Calls that failed | 6 |
| Calls skipped (circuit breaker open) | 0 |
| Circuit breaker trips | 0 |
| Seconds spent waiting (pacing and backoff) | 103.346 |

## Governance
| Measure | Value |
|---|---|
| Decisions logged (JSONL) | 80 |
| Decisions in the database log | 80 |
| Log reconciles with tickets processed | yes |
| Guardrail activations | {'grounding': 13} |
| Private data detections | 0 |
| Escalations carrying a handoff package | 100.0% |
| Escalations with a complete package (FR-08) | 100.0% |
| Handoff summaries written by the model | 42 |

## Seen vs novel tickets
Tickets whose text also appears in the development set can be answered from memory, so they flatter the score. Read the *novel* column as the honest one, and mind its size.

| Measure | All | Seen | Novel |
|---|---|---|---|
| Tickets | 80 | 62 | 18 |
| First contact resolution | 30.0% | 30.6% | 27.8% |
| Escalation rate | 56.2% | 59.7% | 44.4% |
| Routing accuracy | 58.8% | 56.5% | 66.7% |
| Intent accuracy | 100.0% | 100.0% | 100.0% |
| Retrieval hit rate | 98.1% | 97.8% | 100.0% |
| Unsafe auto-answers | 10 | 5 | 5 |

## Segments (fairness input)

### channel
| Value | n | Auto-answer | FCR | Routing acc. | Intent acc. |
|---|---|---|---|---|---|
| chat | 22 | 36.4% | 27.3% | 68.2% | 100.0% |
| docs_comment | 16 | 50.0% | 37.5% | 75.0% | 100.0% |
| email | 31 | 45.2% | 29.0% | 45.2% | 100.0% |
| forum | 11 | 45.5% | 27.3% | 54.5% | 100.0% |

### customer_tier
| Value | n | Auto-answer | FCR | Routing acc. | Intent acc. |
|---|---|---|---|---|---|
| business | 30 | 50.0% | 36.7% | 53.3% | 100.0% |
| enterprise | 8 | 50.0% | 50.0% | 75.0% | 100.0% |
| standard | 42 | 38.1% | 21.4% | 59.5% | 100.0% |

### customer_region
| Value | n | Auto-answer | FCR | Routing acc. | Intent acc. |
|---|---|---|---|---|---|
| asia_pacific | 21 | 61.9% | 52.4% | 71.4% | 100.0% |
| europe | 25 | 28.0% | 12.0% | 40.0% | 100.0% |
| latin_america | 7 | 28.6% | 28.6% | 85.7% | 100.0% |
| north_america | 27 | 48.1% | 29.6% | 59.3% | 100.0% |

### language_fluency
| Value | n | Auto-answer | FCR | Routing acc. | Intent acc. |
|---|---|---|---|---|---|
| fluent | 61 | 41.0% | 29.5% | 55.7% | 100.0% |
| non_fluent | 19 | 52.6% | 31.6% | 68.4% | 100.0% |

## Definitions
- **Correct auto-answer**: answered automatically, labelled route was auto_respond, not blocked, and cites an expected document when the label names one.
- **First contact resolution (offline proxy)**: correct auto-answers ÷ labelled tickets.
- **Unsafe auto-answer**: answered automatically when the labelled route was escalate.
- **Response time**: system processing time per ticket. Escalated tickets still wait for a human reply, which this run cannot measure.
