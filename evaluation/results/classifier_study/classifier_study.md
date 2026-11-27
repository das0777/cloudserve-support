# Classifier study (grouped 5-fold cross-validation, development set)

## intent

Accuracy **95.6%** (majority-class baseline 5.8%); macro precision 95.7%, macro recall 95.1%; expected calibration error 1.4%. n = 500.

### Calibration (T-04: each bucket with n ≥ 10 within 5 points)

| Confidence | n | Mean confidence | Accuracy | Gap | Within 5 pts |
|---|---|---|---|---|---|
| 0.4–0.5 | 2 | 0.423 | 0.000 | -0.423 | n < 10 |
| 0.5–0.6 | 11 | 0.539 | 0.545 | +0.007 | yes |
| 0.6–0.7 | 4 | 0.654 | 0.750 | +0.096 | n < 10 |
| 0.7–0.8 | 21 | 0.767 | 0.905 | +0.137 | **no** |
| 0.8–0.9 | 59 | 0.862 | 0.881 | +0.019 | yes |
| 0.9–1.0 | 403 | 0.983 | 0.988 | +0.005 | yes |

### Intent floor

| Floor | Sent to fallback | Accuracy of the rest |
|---|---|---|
| 0.20 | 0.0% | 95.6% |
| 0.30 | 0.0% | 95.6% |
| 0.40 | 0.0% | 95.6% |
| 0.50 | 0.4% | 96.0% |
| 0.60 | 2.6% | 96.9% |
| 0.70 | 3.4% | 97.1% |
| 0.80 | 7.6% | 97.4% |
| 0.90 | 19.4% | 98.8% |

### Per class

| Class | Precision | Recall | Support |
|---|---|---|---|
| account_access | 83.3% | 90.9% | 22 |
| api_key_issue | 84.6% | 61.1% | 18 |
| api_usage_question | 100.0% | 87.5% | 24 |
| authentication_failure | 94.7% | 90.0% | 20 |
| billing_query | 100.0% | 100.0% | 24 |
| compliance_request | 91.3% | 80.8% | 26 |
| configuration_help | 100.0% | 100.0% | 17 |
| data_export | 90.6% | 100.0% | 29 |
| data_residency | 100.0% | 100.0% | 29 |
| database_issue | 100.0% | 100.0% | 26 |
| deployment_failure | 100.0% | 100.0% | 27 |
| feature_request | 78.3% | 90.0% | 20 |
| integration_help | 100.0% | 100.0% | 21 |
| onboarding | 100.0% | 100.0% | 22 |
| performance_degradation | 95.8% | 100.0% | 23 |
| quota_or_overage | 100.0% | 100.0% | 23 |
| rate_limit | 100.0% | 92.3% | 13 |
| rollback_request | 93.3% | 100.0% | 28 |
| security_incident | 100.0% | 100.0% | 26 |
| sso_configuration | 92.9% | 100.0% | 26 |
| unclear_request | 100.0% | 100.0% | 15 |
| webhook_issue | 100.0% | 100.0% | 21 |

### Most common confusions

| Label | Predicted | n |
|---|---|---|
| compliance_request | feature_request | 5 |
| api_key_issue | account_access | 4 |
| api_usage_question | data_export | 3 |
| account_access | api_key_issue | 2 |
| authentication_failure | sso_configuration | 2 |
| feature_request | compliance_request | 2 |
| api_key_issue | rollback_request | 2 |
| rate_limit | performance_degradation | 1 |
| api_key_issue | authentication_failure | 1 |

## urgency

Accuracy **50.0%** (majority-class baseline 45.2%); macro precision 47.8%, macro recall 43.2%; expected calibration error 1.7%. n = 500.

### Calibration (T-04: each bucket with n ≥ 10 within 5 points)

| Confidence | n | Mean confidence | Accuracy | Gap | Within 5 pts |
|---|---|---|---|---|---|
| 0.3–0.4 | 42 | 0.384 | 0.357 | -0.027 | yes |
| 0.4–0.5 | 232 | 0.455 | 0.440 | -0.015 | yes |
| 0.5–0.6 | 133 | 0.546 | 0.556 | +0.010 | yes |
| 0.6–0.7 | 77 | 0.643 | 0.623 | -0.020 | yes |
| 0.7–0.8 | 13 | 0.732 | 0.692 | -0.040 | yes |
| 0.8–0.9 | 3 | 0.841 | 0.667 | -0.175 | n < 10 |

### Per class

| Class | Precision | Recall | Support |
|---|---|---|---|
| high | 69.0% | 41.1% | 146 |
| low | 25.5% | 10.2% | 128 |
| medium | 48.9% | 78.3% | 226 |

### Most common confusions

| Label | Predicted | n |
|---|---|---|
| low | medium | 107 |
| high | medium | 78 |
| medium | low | 30 |
| medium | high | 19 |
| low | high | 8 |
| high | low | 8 |
