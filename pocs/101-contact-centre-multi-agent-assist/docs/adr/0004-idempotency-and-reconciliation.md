# ADR 0004: Idempotency keys scoped to the card and the refund transaction

**Status:** Accepted

## Context
A write can succeed while its acknowledgement is lost, and the client then retries. A customer can also ring twice, sometimes while the first call is still in progress. Keys tied to a single call do not protect against either case across calls.

## Decision
Use `<card>:block` and `<card>:replacement` for card writes and `refund:<transaction>` for refunds. A replay with a known key returns the stored result and changes nothing. Scoring reconciles every disputed transaction against the ledger: missing, duplicated, not genuine, unapproved above the limit, or wrong amount.

## Consequences
- Retries, repeat callers and simultaneous calls give one block, one replacement card and at most one refund per transaction.
- A genuinely new replacement for the same card would need a new key, which this simulation does not model.
