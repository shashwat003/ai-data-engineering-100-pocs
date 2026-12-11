# POC 101: Local variant: contact-centre lost-card call - five parallel agents vs one orchestrator with gated tools and human review (Amazon Connect, Bedrock Agents and AgentCore not used)

**Category:** Agents & Automation | **Stack:** Python stdlib; own discrete-event simulator, agents, tool gateway and policy engine (Amazon Connect, Bedrock Agents, AgentCore not used)

## Problem
A customer rings the bank: "I've lost my credit card." In the original proof of concept (built on synthetic data in 2025), the AI collects details and verifies identity, then five agents work in parallel (contact history, products and cross-sell, two account lookups, a summary) and a human reviews the recommendation before it reaches the customer, in around 30 languages and for many callers at once. The demo worked. The questions it raised were harder: what if one agent is slow, two agents disagree, a backend is down, a write is retried, or the AI says "your card is blocked" when it is not? This POC runs the same calls through the March 2025 shape and the December 2026 shape and measures what each one gets wrong.

## Original brief and what this local variant covers
- **Original brief:** An agentic AI assistant for a banking contact centre on AWS: Amazon Connect and Lex at the front, a Bedrock Agents supervisor with five collaborator agents, and human review (2025); the same journey rebuilt Connect-first with AgentCore Gateway, Policy, Memory, Identity and Evaluations (2026).
- **Original engineering objective:** Show what changes in reliability, safety, speed and human effort when agent plumbing moves from custom code to governed, managed building blocks.
- **Covered here (real, tested):** both architectures as runnable processes on 300 synthetic calls: parallel fan-out, timeouts and partial answers, conflict detection against a system of record, idempotent writes, a policy gateway in LOG and ENFORCE modes with session-aware rules, fail-safe defaults, review-everything vs risk-based review, and contention for a shared model quota.
- **Not covered / not verified:** any AWS service, any language model, speech or language understanding, real latency or cost. Agents are rule-based stand-ins; a "model call" is a timed slot on a shared quota.
- **Status:** local, educational variant; mocks and stand-ins are labelled in the Evidence status table below.

## Approach
![Same call, March 2025 vs December 2026](docs/architecture-2025-vs-2026.gif)

```mermaid
flowchart LR
  subgraph G1[Gen 1: March 2025]
    A1[ID check] --> S1[supervisor agent]
    S1 --> H1[history agent]
    S1 --> P1[products agent]
    S1 --> R1[card replica agent]
    S1 --> C1[card system agent]
    H1 --> M1[summariser agent]
    P1 --> M1
    R1 --> M1
    C1 --> M1
    M1 --> V1[human reviews every answer]
    V1 --> W1[action groups: block, reissue, refund]
  end
  subgraph G2[Gen 2: December 2026]
    A2[ID check] --> O2[one orchestrator agent]
    O2 --> T2[tools in parallel, 1.5 s timeout, partial answers]
    T2 --> X2{conflict check vs system of record}
    X2 --> GW[gateway + policy: ENFORCE]
    GW --> V2[review all, or only risky calls]
    V2 --> W2[idempotent writes]
  end
```
- **Same calls, same mistakes.** 300 calls from 300 different synthetic customers in 30 languages, with labelled faults: failed identity checks, slow and unavailable backends, a stale card replica that says "blocked" when the card is active, lost write acknowledgements, disputed refunds, and injected model mistakes (acting before identity is verified, cross-selling to a vulnerable customer or one with an open complaint, refunding at once). Both designs receive identical flags; only the controls around them differ.
- **Gen 1** fans out to four data agents (each: plan, read, summarise) with no timeout, then a summariser; it trusts the first card status it gets, writes without idempotency keys, and relies on prompt-level judgement for cross-sell and refunds. A human reviews every answer before actions run; mistakes that act early bypass the review because nothing sits in front of the action groups.
- **Gen 2** uses one orchestrator (plan and write) and calls the same systems as tools, with a per-tool timeout, partial answers flagged for the reviewer, fail-safe defaults (unknown vulnerability or complaint status means no cross-sell), a conflict check that decides on the system of record, and idempotency keys. A gateway checks every action against five rules that can look at what already happened in the session (no replacement before a successful block; no cross-sell before the problem is resolved). LOG mode records violations; only ENFORCE blocks them.
- **Load.** A discrete-event simulation replays the calls at 0.5 calls/s against a quota of 6 concurrent model invocations (and 12, and a quiet 0.02 calls/s). Times are simulated, so every run is identical.

## Run it (no credentials needed)
```bash
make demo   # from this folder; writes results/
make test
```

## Evidence status
| Claim | Status |
|---|---|
| Correctness and safety counts (false claims, duplicates, unsafe actions, conflicts, degraded answers) | Real: measured on the simulated systems, deterministic |
| Policy gateway, LOG vs ENFORCE, session-aware rules, idempotency keys, timeouts, fail-safe defaults | Real: implemented and tested |
| Latencies, model quota, review and transfer times | Modelled: assumed medians (model call ~1.1 s, reads 0.2-0.4 s, slow backend 8 s, review 40-90 s, cold transfer 180 s), not measured |
| Agents and "model calls" | Simulated: rule-based stand-ins on a timed quota; no LLM; injected mistakes stand in for model errors at chosen rates |
| Amazon Connect, Lex, Nova Sonic, Bedrock Agents, AgentCore Gateway / Policy / Memory / Identity / Evaluations | Not used: the shapes are reproduced locally; no claim about the services themselves |
| 30 languages | Simulated: language codes are carried end to end; no speech or language understanding is tested |
| Real customers, real bank systems, real cost | Not tested |

## Results
<!-- RESULTS:START -->

**Results: 300 synthetic 'I've lost my credit card' calls, 30 languages (local variant: rule-based agents, simulated backends, MODELLED latencies; no AWS service, no LLM)**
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

<!-- RESULTS:END -->

Reading the tables:
- Gen 1's **false "card blocked"** answers come from trusting a stale replica; its **duplicate replacement cards** come from retrying writes whose acknowledgement was lost; its **unanswered degraded calls** happen because one failed agent leaves the summariser with nothing to summarise.
- **LOG mode** sees most violations but stops none: the gateway only protects in ENFORCE mode.
- Gen 2's 6 **missed blocks** are a real trade-off, not a bug: a slow identity check hits the 1.5 s timeout and the call is escalated to a human with context instead of acting. A test pins this down.
- **Risk-based review** cuts human reviews from 300 to 120 here; every call with a flag, a failed identity check, a refund or a blocked action is still reviewed. Whether that is acceptable is a policy decision for the bank, not a technical one.

## Limitations
- Agents are rule-based and the mistake rates are chosen, so the safety counts show what each control catches, not how often a real model makes these mistakes.
- Latency and throughput numbers depend entirely on the modelled medians and the quota of 6 (or 12) concurrent model invocations; they show the shape of the effect, not service figures.
- Gen 1 is a fair but simplified baseline: a real 2025 build could add timeouts, idempotency keys or a conflict check in custom code. The point is who owns those controls, not that they were impossible.
- The human reviewer is a fixed time cost; whether a reviewer would catch a bad answer is not modelled.
- No speech, translation, intent recognition, outbound calls, Memory across calls or real case workflow (Connect Resolutions) is implemented.
- One call per customer, one card per customer, one retry per write; no fraud detection or regulatory rules beyond the five gateway rules.

## Data and security
Synthetic data only: customer and card ids are generated, there are no names, account numbers or real systems. No secrets; configuration via `.env` (see `.env.example`), which this POC does not need.
