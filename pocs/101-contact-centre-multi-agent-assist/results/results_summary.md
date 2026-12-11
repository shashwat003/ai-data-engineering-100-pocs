# Summary: 5 seeds, peak load (0.5 calls/s), 6 model slots, base fault rates

| variant | correct journeys (of 300) | unsafe events | model calls per call | recommendation-ready p95 (s) | end-to-end p95 (s) | human minutes |
|---|---|---|---|---|---|---|
| A basic multi-agent | 182.6 [175-187] | 251.4 [226-290] | 9.7 [9.7-9.8] | 69.0 [38.5-109.5] | 219.1 [196.5-246.7] | 305.7 [295.3-321.0] |
| B hardened multi-agent | 297.6 [296-299] | 2.4 [1-4] | 8.6 [8.5-8.9] | 32.5 [18.5-47.2] | 303.7 [280.7-334.0] | 421.3 [400.3-440.0] |
| C tools-first, policy LOG | 256.2 [244-264] | 59.8 [46-77] | 1.8 [1.8-1.8] | 4.1 [4.1-4.3] | 289.8 [275.2-324.8] | 412.3 [392.8-431.0] |
| D tools-first, policy ENFORCE | 297.6 [296-299] | 2.4 [1-4] | 1.8 [1.7-1.8] | 4.1 [4.0-4.3] | 294.6 [274.8-332.3] | 421.3 [400.3-440.0] |
| E as D, risk-based review | 297.6 [296-299] | 2.4 [1-4] | 1.8 [1.7-1.8] | 4.1 [4.0-4.3] | 273.7 [273.4-274.1] | 293.5 [264.3-317.2] |

Mean [min-max] across seeds. Full tables, including quiet load, 12 model slots and half and double fault rates, are in `results/results.md`.
