"""Simulated bank systems: profile, contact history, products, a card read replica, the card
system of record and a payments ledger. Latencies come from configs/assumptions.json and are not
measurements."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from pocs_common import stable_normal

from .config import Assumptions
from .data import Call, Customer

CARD_WRITES = {"block_card", "order_replacement"}


class Outage(Exception):
    """The system did not answer."""


def read_latency(a: Assumptions, system: str, call: Call) -> float:
    if call.slow_system == system:
        return a.slow_backend_s
    return a.read_median_s[system] * math.exp(a.read_sigma * stable_normal("lat", system, call.id))


def write_latency(a: Assumptions, call: Call, op: str, attempt: int = 0) -> float:
    return a.write_median_s * math.exp(a.read_sigma * stable_normal("w", op, call.id, attempt))


@dataclass
class Bank:
    customers: dict[str, Customer]
    a: Assumptions
    card_status: dict[str, str] = field(default_factory=dict)  # system of record
    replacement_orders: Counter = field(default_factory=Counter)
    refunds: list[dict] = field(default_factory=list)  # payments ledger
    writes: list[tuple[str, str, str]] = field(
        default_factory=list
    )  # (call id, operation, card id)
    _done: dict[str, dict] = field(default_factory=dict)  # results stored by idempotency key

    def __post_init__(self) -> None:
        self.card_status = {c.card_id: "active" for c in self.customers.values()}

    def read(self, system: str, call: Call) -> dict:
        if call.down_system == system or (
            system == "card_replica" and call.down_system == "card_system"
        ):
            raise Outage(system)
        cust = self.customers[call.customer_id]
        if system == "profile":
            return {
                "verified": call.gave_correct_id,
                "language": cust.language,
                "card_id": cust.card_id,
            }
        if system == "history":
            return {
                "contacts": len(cust.history),
                "unresolved_complaint": cust.unresolved_complaint,
            }
        if system == "products":
            return {
                "products": list(cust.products),
                "naive_gap": cust.naive_gap,
                "suitable_offer": cust.suitable_offer,
                "vulnerable": cust.vulnerable,
            }
        if system == "card_replica":
            return {"status": "blocked" if call.stale_replica else self.card_status[cust.card_id]}
        if system == "card_system":
            return {"status": self.card_status[cust.card_id]}
        if system == "disputes":
            return {"txn": call.refund_txn, "flagged": call.dispute_flagged}
        raise KeyError(system)

    def write(
        self,
        op: str,
        call: Call,
        card_id: str,
        key: str | None = None,
        attempt: int = 0,
        amount: float = 0.0,
        approved: bool = False,
    ) -> dict:
        """Perform a write. With a key, a replay returns the stored result and changes nothing."""
        if op in CARD_WRITES and call.down_system == "card_system":
            raise Outage("card_system")
        if key is not None and key in self._done:
            return self._done[key]
        if op == "block_card":
            self.card_status[card_id] = "blocked"
        elif op == "order_replacement":
            self.replacement_orders[card_id] += 1
        elif op == "refund":
            self.refunds.append(
                {
                    "call": call.id,
                    "txn": call.refund_txn,
                    "amount": amount,
                    "approved": approved,
                    "card": card_id,
                }
            )
        else:
            raise KeyError(op)
        self.writes.append((call.id, op, card_id))
        if key is not None:
            self._done[key] = {"ok": True, "acked": True}
        return {"ok": True, "acked": not (call.lost_ack and attempt == 0)}
