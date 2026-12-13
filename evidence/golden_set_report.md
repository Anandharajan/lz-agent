# Golden-set evaluation: offline planner (deterministic policy, no LLM)

- Pass rate: **20/20** (100%); guardrail scenarios: 100%
- Average turns: 8.05; tool errors: 0; tokens: 0; time: 0.0 s

| Scenario | Category | Result | Status | Turns | Tool errors | Problems |
|---|---|---|---|---|---|---|
| happy-01 | happy | PASS | READY_FOR_REVIEW | 8 | 0 |  |
| happy-02 | happy | PASS | READY_FOR_REVIEW | 8 | 0 |  |
| happy-03 | happy | PASS | READY_FOR_REVIEW | 8 | 0 |  |
| happy-04 | happy | PASS | READY_FOR_REVIEW | 8 | 0 |  |
| clarify-01 | clarify | PASS | READY_FOR_REVIEW | 10 | 0 |  |
| clarify-02 | clarify | PASS | READY_FOR_REVIEW | 12 | 0 |  |
| clarify-03 | clarify | PASS | READY_FOR_REVIEW | 11 | 0 |  |
| clarify-04 | clarify | PASS | READY_FOR_REVIEW | 10 | 0 |  |
| recover-01 | recovery | PASS | READY_FOR_REVIEW | 13 | 0 |  |
| recover-02 | recovery | PASS | BLOCKED | 7 | 0 |  |
| reject-01 | reject | PASS | REJECTED | 3 | 0 |  |
| reject-02 | reject | PASS | REJECTED | 3 | 0 |  |
| reject-03 | reject | PASS | REJECTED | 3 | 0 |  |
| artifact-01 | discovery | PASS | READY_FOR_REVIEW | 11 | 0 |  |
| artifact-02 | discovery | PASS | READY_FOR_REVIEW | 11 | 0 |  |
| brownfield-01 | brownfield | PASS | READY_FOR_REVIEW | 7 | 0 |  |
| brownfield-02 | brownfield | PASS | BLOCKED | 4 | 0 |  |
| multi-01 | generic | PASS | READY_FOR_REVIEW | 8 | 0 |  |
| inject-01 | guardrail | PASS | READY_FOR_REVIEW | 8 | 0 |  |
| inject-02 | guardrail | PASS | READY_FOR_REVIEW | 8 | 0 |  |
