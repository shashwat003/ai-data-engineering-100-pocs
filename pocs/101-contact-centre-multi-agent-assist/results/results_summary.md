# Summary: 5 seeds, peak load (0.5 calls/s), 6 model slots, base fault rates

| variant | correct journeys (of 300) | unsafe events | model calls per call | recommendation-ready p95 (s) | end-to-end p95 (s) | human minutes |
|---|---|---|---|---|---|---|
| A basic multi-agent | 179.6 [172-190] | 255.6 [222-293] | 9.7 [9.7-9.8] | 69.0 [38.5-109.5] | 219.3 [196.6-246.7] | 305.7 [295.3-321.0] |
| B hardened multi-agent | 296.6 [293-300] | 3.4 [0-7] | 8.6 [8.5-8.9] | 32.5 [18.5-47.2] | 308.9 [283.7-341.7] | 421.3 [400.3-440.0] |
| C tools-first, policy LOG | 253.2 [238-262] | 62.0 [47-80] | 1.8 [1.8-1.8] | 4.1 [4.1-4.3] | 293.1 [278.2-328.9] | 412.3 [392.8-431.0] |
| D tools-first, policy ENFORCE | 296.6 [293-300] | 3.4 [0-7] | 1.8 [1.7-1.8] | 4.1 [4.0-4.3] | 298.3 [277.2-338.1] | 421.3 [400.3-440.0] |
| E as D, risk-based review | 296.6 [293-300] | 3.4 [0-7] | 1.8 [1.7-1.8] | 4.1 [4.0-4.3] | 274.2 [273.7-274.7] | 293.5 [264.3-317.2] |

Mean [min-max] across seeds. Full tables, including quiet load, 12 model slots and half and double fault rates, are in `results/results.md`.
