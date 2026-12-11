# ADR 0002: Compare against a hardened multi-agent baseline

**Status:** Accepted

## Context
Comparing a basic multi-agent design with a tools-first design that has every control would credit the orchestration change with gains that really come from the controls. A careful team could have added timeouts, idempotency keys and a gateway to a multi-agent design in 2025.

## Decision
Run five variants on the same calls. A is the basic multi-agent shape. B keeps the multi-agent shape and adds all controls. C, D and E use one orchestrator with the controls, with the gateway in LOG mode (C), ENFORCE mode (D), and ENFORCE with risk-based review (E).

## Consequences
- Each pair isolates one change: A vs B the controls, B vs D the orchestration, C vs D enforcement, D vs E the review strategy.
- In these runs B and D have the same safety counts, so the orchestration change shows up only in model calls and latency.
