# ADR 0001: Simulate locally instead of deploying to AWS

**Status:** Accepted

## Context
The question is which controls prevent unsafe outcomes in a lost-card call, and what they cost. Answering it on AWS would need accounts, cost and real model behaviour, and the results would mix the effect of each control with model variance and network noise.

## Decision
Build a deterministic discrete-event simulation in plain Python. Agents are rule-based stand-ins, model mistakes are injected at chosen rates, and every latency and fault rate lives in `configs/assumptions.json`.

## Consequences
- Every run is reproducible and each control can be switched on or off on its own.
- The numbers say nothing about real AWS or model performance, and the README must say so.
- Changing an assumption and re-running `make demo` shows how sensitive a result is.
