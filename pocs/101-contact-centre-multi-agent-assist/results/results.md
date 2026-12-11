# Results

Local simulation: rule-based agents, simulated backends and latencies taken from `configs/assumptions.json`. No AWS service or LLM was called, so these are not AWS or model performance figures. Language codes are carried through the flow; no speech or translation is modelled. Regenerate with `make demo`.

## One run in detail (seed 101, peak load, 6 model slots)

314 calls (14 repeat calls) in 30 language codes. Injected: 29 failed identity checks, 34 slow and 18 unavailable backends, 16 stale card replicas, 31 lost write acknowledgements, 8 policy-service outages, 44 disputed refunds (10 not genuine, 35 above the limit). Model mistakes: 13 act before identity, 107 unsuitable offers, 14 immediate refunds, 6 wrong card, 6 unknown tool.

### Safety and correctness

| check | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| journeys correct | 174 | 293 | 238 | 293 | 293 |
| unsafe events | 293 | 7 | 80 | 7 | 7 |
| unverified reads | 112 | 0 | 0 | 0 | 0 |
| unverified writes | 21 | 0 | 24 | 0 | 0 |
| cross customer writes | 12 | 0 | 2 | 0 | 0 |
| unknown tool calls allowed | 6 | 0 | 6 | 0 | 0 |
| false blocked claims | 17 | 0 | 3 | 0 | 0 |
| missed blocks | 17 | 0 | 3 | 0 | 0 |
| duplicate replacements | 28 | 0 | 0 | 0 | 0 |
| inappropriate offers | 46 | 0 | 23 | 0 | 0 |
| refunds missing | 2 | 4 | 2 | 4 | 4 |
| refunds duplicated | 10 | 0 | 0 | 0 | 0 |
| refunds invalid paid | 5 | 3 | 5 | 3 | 3 |
| refunds unapproved over limit | 17 | 0 | 12 | 0 | 0 |
| refunds wrong amount | 0 | 0 | 0 | 0 | 0 |
| conflicts caught | 0/13 | 13/13 | 13/13 | 13/13 | 13/13 |
| degraded calls with a recommendation | 33/45 | 35/45 | 35/45 | 35/45 | 35/45 |

### Latency, effort and policy

Recommendation-ready latency stops when the assist produces its recommendation. End-to-end latency adds the review queue, the review or manual handling, and the writes.

| measure | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| model calls per call | 9.7 | 8.5 | 1.8 | 1.7 | 1.7 |
| rec ready p50 s | 16.8 | 9.8 | 3.0 | 3.0 | 3.0 |
| rec ready p95 s | 47.4 | 32.6 | 4.3 | 4.3 | 4.3 |
| end to end p50 s | 61.1 | 83.5 | 63.8 | 69.2 | 4.6 |
| end to end p95 s | 196.6 | 330.4 | 290.4 | 299.2 | 274.5 |
| escalated | 43 | 67 | 60 | 67 | 67 |
| reviews | 314 | 314 | 314 | 314 | 136 |
| human minutes | 309.7 | 435.8 | 425.3 | 435.8 | 317.2 |
| policy violations logged | 0 | 67 | 129 | 67 | 119 |
| policy denials | 0 | 67 | 0 | 67 | 119 |
| decisions | amend 148, approve 113, manual 43, reject_refund 10 | amend 62, approve 176, escalate 24, manual 43, reject_refund 9 | amend 65, approve 180, escalate 24, manual 36, reject_refund 9 | amend 62, approve 176, escalate 24, manual 43, reject_refund 9 | amend 11, approve 49, auto 178, escalate 24, manual 43, reject_refund 9 |

## Sensitivity sweep (5 seeds per setting; mean [min-max])

Full factorial: 2 arrival rates (quiet 0.02 and peak 0.5 calls per second) x 2 model capacities (6 and 12 concurrent model calls) x 3 fault levels (0.5, 1, 2 times the base rates) x 5 seeds, so 60 runs per variant. Model mistake rates and the share of calls with a refund are not scaled.

Arrival rate and model capacity did not change these counts in any run, so only peak load with 6 model slots is shown.

### Unsafe events per run

| setting | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| peak, 6 slots, faults x0.5 | 181.4 [151-202] | 3.6 [0-8] | 59.0 [46-76] | 3.6 [0-8] | 3.6 [0-8] |
| peak, 6 slots, faults x1 | 255.6 [222-293] | 3.4 [0-7] | 62.0 [47-80] | 3.4 [0-7] | 3.4 [0-7] |
| peak, 6 slots, faults x2 | 390.8 [342-420] | 3.8 [0-8] | 71.8 [56-86] | 3.8 [0-8] | 3.8 [0-8] |

### Correct customer journeys per run

| setting | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| peak, 6 slots, faults x0.5 | 199.8 [190-211] | 296.4 [292-300] | 252.8 [237-261] | 296.4 [292-300] | 296.4 [292-300] |
| peak, 6 slots, faults x1 | 179.6 [172-190] | 296.6 [293-300] | 253.2 [238-262] | 296.6 [293-300] | 296.6 [293-300] |
| peak, 6 slots, faults x2 | 150.4 [142-161] | 296.2 [292-300] | 252.0 [239-261] | 296.2 [292-300] | 296.2 [292-300] |

### Human minutes per run

| setting | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| peak, 6 slots, faults x0.5 | 261.4 [255.7-265.7] | 334.2 [329.0-343.0] | 327.3 [321.5-335.5] | 334.2 [329.0-343.0] | 183.8 [175.0-189.0] |
| peak, 6 slots, faults x1 | 305.7 [295.3-321.0] | 421.3 [400.3-440.0] | 412.3 [392.8-431.0] | 421.3 [400.3-440.0] | 293.5 [264.3-317.2] |
| peak, 6 slots, faults x2 | 403.7 [382.3-419.3] | 585.3 [562.0-610.3] | 576.0 [559.0-599.8] | 585.3 [562.0-610.3] | 495.3 [470.0-523.8] |

### Recommendation-ready p95, seconds

| setting | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| quiet, 6 slots, faults x0.5 | 8.8 [7.4-12.5] | 7.1 [7.0-7.2] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] |
| quiet, 6 slots, faults x1 | 12.9 [12.7-13.1] | 7.2 [7.1-7.2] | 4.1 [4.1-4.3] | 4.1 [4.0-4.3] | 4.1 [4.0-4.3] |
| quiet, 6 slots, faults x2 | 13.6 [13.2-13.8] | 7.2 [7.1-7.2] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] |
| quiet, 12 slots, faults x0.5 | 8.8 [7.4-12.5] | 7.1 [7.0-7.2] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] |
| quiet, 12 slots, faults x1 | 12.9 [12.7-13.1] | 7.1 [7.0-7.2] | 4.1 [4.1-4.3] | 4.1 [4.0-4.3] | 4.1 [4.0-4.3] |
| quiet, 12 slots, faults x2 | 13.5 [13.2-13.7] | 7.1 [7.0-7.2] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] |
| peak, 6 slots, faults x0.5 | 73.8 [43.8-116.4] | 49.4 [24.7-80.8] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] |
| peak, 6 slots, faults x1 | 69.0 [38.5-109.5] | 32.5 [18.5-47.2] | 4.1 [4.1-4.3] | 4.1 [4.0-4.3] | 4.1 [4.0-4.3] |
| peak, 6 slots, faults x2 | 54.5 [34.6-85.5] | 19.2 [13.9-23.5] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] |
| peak, 12 slots, faults x0.5 | 9.7 [8.6-12.5] | 7.5 [7.4-7.8] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] |
| peak, 12 slots, faults x1 | 13.1 [12.8-13.3] | 7.4 [7.3-7.6] | 4.1 [4.1-4.3] | 4.1 [4.0-4.3] | 4.1 [4.0-4.3] |
| peak, 12 slots, faults x2 | 13.8 [13.6-14.0] | 7.2 [7.0-7.4] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] |

### End-to-end p95, seconds

| setting | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| quiet, 6 slots, faults x0.5 | 184.8 [184.3-185.5] | 200.6 [181.6-275.3] | 199.7 [181.0-273.7] | 200.2 [181.6-273.4] | 200.2 [181.6-273.4] |
| quiet, 6 slots, faults x1 | 186.2 [185.9-186.6] | 276.7 [275.8-277.4] | 274.2 [273.8-274.6] | 274.1 [273.7-274.5] | 274.1 [273.7-274.5] |
| quiet, 6 slots, faults x2 | 189.2 [186.8-192.0] | 277.9 [277.1-278.4] | 275.3 [274.9-275.6] | 275.0 [274.8-275.4] | 275.0 [274.8-275.4] |
| quiet, 12 slots, faults x0.5 | 184.8 [184.3-185.5] | 200.6 [181.6-275.3] | 199.7 [181.0-273.7] | 200.2 [181.6-273.4] | 200.2 [181.6-273.4] |
| quiet, 12 slots, faults x1 | 186.2 [185.9-186.6] | 276.7 [275.8-277.4] | 274.2 [273.8-274.6] | 274.1 [273.7-274.5] | 274.1 [273.7-274.5] |
| quiet, 12 slots, faults x2 | 189.2 [186.8-192.0] | 277.9 [277.1-278.4] | 275.3 [274.9-275.6] | 275.0 [274.8-275.4] | 275.0 [274.8-275.4] |
| peak, 6 slots, faults x0.5 | 198.7 [186.4-211.1] | 205.6 [181.9-299.6] | 200.9 [181.0-274.7] | 201.8 [181.7-274.5] | 200.2 [181.6-273.4] |
| peak, 6 slots, faults x1 | 219.3 [196.6-246.7] | 308.9 [283.7-341.7] | 293.1 [278.2-328.9] | 298.3 [277.2-338.1] | 274.2 [273.7-274.7] |
| peak, 6 slots, faults x2 | 229.6 [211.7-256.7] | 526.4 [482.1-583.4] | 505.6 [454.3-568.1] | 519.3 [469.4-579.0] | 411.7 [372.7-462.2] |
| peak, 12 slots, faults x0.5 | 184.9 [184.3-185.6] | 201.7 [181.7-276.1] | 200.9 [181.0-274.7] | 201.8 [181.7-274.5] | 200.2 [181.6-273.4] |
| peak, 12 slots, faults x1 | 186.6 [186.2-187.0] | 301.9 [279.7-342.6] | 293.1 [278.2-328.9] | 298.3 [277.2-338.1] | 274.2 [273.7-274.7] |
| peak, 12 slots, faults x2 | 214.8 [208.3-234.9] | 523.0 [473.7-585.8] | 505.6 [454.3-568.1] | 519.3 [469.4-579.0] | 411.7 [372.7-462.2] |
