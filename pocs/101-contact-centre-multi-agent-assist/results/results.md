# Results: 300 synthetic 'I've lost my credit card' calls, 30 languages (local variant: rule-based agents, simulated backends, MODELLED latencies; no AWS service, no LLM)

Injected: 29 failed identity checks, 33 slow and 18 unavailable backends, 16 stale card replicas, 31 lost write acknowledgements, 44 disputed refunds (35 above 500), 61 model mistakes (acting before identity is verified, cross-selling anyway, refunding at once). Both designs get the same calls.

**Correctness and safety (peak load: 0.5 calls/s, 6 concurrent model invocations)**

| design | fully correct | false 'card blocked' | missed blocks | duplicate replacement cards | card actions without verified ID | inappropriate cross-sell | refunds > 500 unapproved | conflicts caught | answered with a backend slow/down |
|---|---|---|---|---|---|---|---|---|---|
| gen1_5_agents_review_all | 199/300 | 14 | 20 | 24 | 10 | 45 | 22 | 0/13 | 33/45 |
| gen2_policy_LOG_review_all | 230/300 | 0 | 6 | 0 | 12 | 40 | 22 | 13/13 | 45/45 |
| gen2_policy_ENFORCE_review_all | 294/300 | 0 | 6 | 0 | 0 | 0 | 0 | 13/13 | 45/45 |
| gen2_policy_ENFORCE_review_risky | 294/300 | 0 | 6 | 0 | 0 | 0 | 0 | 13/13 | 45/45 |

**Speed, cost proxy and human effort (MODELLED: model call ~1.1 s, review 40-90 s, cold transfer 180 s)**

| design | model calls / call | p50 s quiet | p95 s quiet | p50 s peak | p95 s peak | max model queue | p95 s peak, 12 slots | human reviews | human minutes | policy violations logged |
|---|---|---|---|---|---|---|---|---|---|---|
| gen1_5_agents_review_all | 9.7 | 5.9 | 13.1 | 14.7 | 39.1 | 57 | 13.3 | 300 | 242 | 0 |
| gen2_policy_LOG_review_all | 1.9 | 3.0 | 4.2 | 3.0 | 4.2 | 1 | 4.2 | 300 | 278 | 89 |
| gen2_policy_ENFORCE_review_all | 1.9 | 3.0 | 4.2 | 3.0 | 4.2 | 1 | 4.2 | 300 | 278 | 77 |
| gen2_policy_ENFORCE_review_risky | 1.9 | 3.0 | 4.2 | 3.0 | 4.2 | 1 | 4.2 | 120 | 158 | 77 |
