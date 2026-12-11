# ADR 0003: Deny-by-default tool gateway that fails closed

**Status:** Accepted

## Context
Rules written into prompts or agent code can be skipped by a model mistake. The gateway is the one place every tool call passes through, so it is where checks belong.

## Decision
- Only registered tools are allowed; anything else is refused.
- Each tool has a fixed set of parameters. A call with a missing, unexpected or empty parameter is refused, so card tools always name the card.
- Reads and writes need a verified identity, and a card must belong to the verified customer.
- Refund amounts must be numbers (not booleans or text), positive, finite and no more than the disputed amount.
- Refunds above the limit need a reviewer approval bound to the call, the card, the action and the exact amount.
- Offers must pass eligibility, consent, vulnerability and open-complaint checks, and come only after the card problem is resolved.
- If the policy service cannot be reached, ENFORCE mode refuses everything and the call goes to a person. LOG mode records the problem and lets the call continue.

## Consequences
- In ENFORCE mode no injected mistake in the simulation reached a customer or a bank system.
- LOG mode is useful for rolling rules out, but it gives no protection on its own (variant C).
- The rules are plain Python here. In AWS they would be Cedar policies attached to AgentCore Gateway.
