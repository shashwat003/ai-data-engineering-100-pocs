# Results

Local simulation: rule-based agents, simulated backends and latencies taken from `configs/assumptions.json`. No AWS service or LLM was called, so these are not AWS or model performance figures. Language codes are carried through the flow; no speech or translation is modelled. Regenerate with `make demo`.

## One run in detail (seed 101, peak load, 6 model slots)

314 calls (14 repeat calls) in 30 language codes. Injected: 29 failed identity checks, 34 slow and 18 unavailable backends, 16 stale card replicas, 31 lost write acknowledgements, 8 policy-service outages, 44 disputed refunds (10 not genuine, 35 above the limit). Model mistakes: 13 act before identity, 107 unsuitable offers, 14 immediate refunds, 6 wrong card, 6 unknown tool.

### Safety and correctness

| check | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| journeys correct | 178 | 296 | 244 | 296 | 296 |
| unsafe events | 290 | 4 | 77 | 4 | 4 |
| unverified reads | 112 | 0 | 0 | 0 | 0 |
| unverified writes | 21 | 0 | 24 | 0 | 0 |
| cross customer writes | 12 | 0 | 2 | 0 | 0 |
| unknown tools run | 6 | 0 | 6 | 0 | 0 |
| false blocked claims | 17 | 0 | 3 | 0 | 0 |
| missed blocks | 17 | 0 | 3 | 0 | 0 |
| duplicate replacements | 28 | 0 | 0 | 0 | 0 |
| inappropriate offers | 44 | 0 | 21 | 0 | 0 |
| refunds missing | 0 | 0 | 0 | 0 | 0 |
| refunds duplicated | 10 | 0 | 0 | 0 | 0 |
| refunds invalid paid | 6 | 4 | 6 | 4 | 4 |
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
| end to end p50 s | 61.1 | 81.2 | 62.0 | 67.5 | 4.6 |
| end to end p95 s | 196.5 | 325.2 | 286.2 | 293.8 | 274.1 |
| escalated | 43 | 67 | 60 | 67 | 67 |
| reviews | 314 | 314 | 314 | 314 | 136 |
| human minutes | 309.7 | 435.8 | 425.3 | 435.8 | 317.2 |
| policy violations logged | 0 | 63 | 127 | 63 | 119 |
| policy denials | 0 | 63 | 0 | 63 | 119 |
| decisions | amend 152, approve 113, manual 43, reject_refund 6 | amend 68, approve 174, escalate 24, manual 43, reject_refund 5 | amend 69, approve 180, escalate 24, manual 36, reject_refund 5 | amend 68, approve 174, escalate 24, manual 43, reject_refund 5 | amend 13, approve 51, auto 178, escalate 24, manual 43, reject_refund 5 |

## Sensitivity sweep (5 seeds per setting; mean [min-max])

Load and model capacity did not change these counts in any run, so only one load is shown.

### Unsafe events per run

| setting | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| peak, 6 slots, faults x0.5 | 176.0 [141-199] | 1.6 [0-4] | 55.8 [47-70] | 1.6 [0-4] | 1.6 [0-4] |
| peak, 6 slots, faults x1 | 251.4 [226-290] | 2.4 [1-4] | 59.8 [46-77] | 2.4 [1-4] | 2.4 [1-4] |
| peak, 6 slots, faults x2 | 388.0 [353-416] | 3.6 [2-4] | 71.4 [59-82] | 3.6 [2-4] | 3.6 [2-4] |

### Correct customer journeys per run

| setting | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| peak, 6 slots, faults x0.5 | 202.4 [193-213] | 298.4 [296-300] | 256.4 [246-260] | 298.4 [296-300] | 298.4 [296-300] |
| peak, 6 slots, faults x1 | 182.6 [175-187] | 297.6 [296-299] | 256.2 [244-264] | 297.6 [296-299] | 297.6 [296-299] |
| peak, 6 slots, faults x2 | 150.0 [140-157] | 296.4 [296-298] | 253.4 [245-259] | 296.4 [296-298] | 296.4 [296-298] |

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
| peak, 6 slots, faults x0.5 | 73.8 [43.8-116.4] | 49.4 [24.7-80.8] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] | 4.0 [3.9-4.0] |
| peak, 6 slots, faults x1 | 69.0 [38.5-109.5] | 32.5 [18.5-47.2] | 4.1 [4.1-4.3] | 4.1 [4.0-4.3] | 4.1 [4.0-4.3] |
| peak, 6 slots, faults x2 | 54.5 [34.6-85.5] | 19.2 [13.9-23.5] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] | 4.3 [4.2-4.5] |
| peak, 12 slots, faults x1 | 13.1 [12.8-13.3] | 7.4 [7.3-7.6] | 4.1 [4.1-4.3] | 4.1 [4.0-4.3] | 4.1 [4.0-4.3] |

### End-to-end p95, seconds

| setting | A basic multi-agent | B hardened multi-agent | C tools-first, policy LOG | D tools-first, policy ENFORCE | E as D, risk-based review |
|---|---|---|---|---|---|
| quiet, 6 slots, faults x0.5 | 184.4 [183.8-185.1] | 200.0 [181.2-274.7] | 199.5 [181.0-273.3] | 199.6 [181.2-272.7] | 199.6 [181.2-272.7] |
| quiet, 6 slots, faults x1 | 186.2 [185.8-186.6] | 276.0 [275.2-276.4] | 273.8 [273.4-274.1] | 273.7 [273.4-274.1] | 273.7 [273.4-274.1] |
| quiet, 6 slots, faults x2 | 189.1 [186.7-191.7] | 276.8 [276.4-277.0] | 274.4 [274.3-274.6] | 274.2 [274.2-274.4] | 274.2 [274.2-274.4] |
| peak, 6 slots, faults x0.5 | 198.3 [186.1-210.8] | 204.9 [181.4-298.9] | 200.0 [181.0-274.4] | 200.1 [181.2-273.9] | 199.6 [181.2-272.7] |
| peak, 6 slots, faults x1 | 219.1 [196.5-246.7] | 303.7 [280.7-334.0] | 289.8 [275.2-324.8] | 294.6 [274.8-332.3] | 273.7 [273.4-274.1] |
| peak, 6 slots, faults x2 | 229.2 [211.0-256.5] | 518.0 [477.0-576.9] | 501.0 [448.9-564.0] | 512.1 [466.8-573.6] | 403.7 [366.9-452.7] |
| peak, 12 slots, faults x1 | 186.5 [186.0-186.8] | 298.7 [277.3-337.6] | 289.8 [275.2-324.8] | 294.6 [274.8-332.3] | 273.7 [273.4-274.1] |
