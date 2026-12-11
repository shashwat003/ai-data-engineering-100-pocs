# ADR 0005: Report two latencies and test risk-based review

**Status:** Accepted

## Context
The time until the assist has a recommendation is not the time until the customer's card is blocked. With a person reviewing every call, the review queue and the review itself dominate the journey.

## Decision
Report recommendation-ready latency and end-to-end latency separately. End-to-end includes waiting for a reviewer, the review or manual handling, and the writes. Model reviewers as a limited pool with explicit decisions: approve, amend, reject a refund, or escalate. Reviewers only see what the systems show: the recommendation, the product eligibility result and a dispute record that is itself sometimes wrong. They never see the simulation's ground truth. Variant E reviews only risky calls: any flag, any refund, or any call the gateway had to intervene on.

## Consequences
- Orchestration changes move recommendation-ready latency; review strategy moves end-to-end latency and human time.
- Escalating conflicts and outages to a person makes the safer variants slower end to end than the basic one. The README reports this.
- Whether a bank accepts risk-based review is a policy decision, not a technical one.
