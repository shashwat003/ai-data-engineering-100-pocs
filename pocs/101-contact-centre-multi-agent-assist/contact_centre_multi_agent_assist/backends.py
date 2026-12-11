"""Simulated bank systems: profile, contact history, products, a card read replica and the card system of record.

Latencies are MODELLED (lognormal around assumed medians), not measured on any real system.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from pocs_common import stable_normal

from .data import Call, Customer

MEDIAN_S = {
    "profile": 0.25,
    "history": 0.35,
    "products": 0.30,
    "card_replica": 0.20,
    "card_system": 0.40,
}
SLOW_S = 8.0  # a backend having a bad day


class Outage(Exception):
    """The backend did not answer (connection refused / 5xx)."""


def latency(system: str, call: Call, attempt: int = 0) -> float:
    if call.slow_system == system or (
        call.slow_system == "card_system" and system == "card_replica"
    ):
        return SLOW_S
    return MEDIAN_S[system] * math.exp(0.35 * stable_normal("lat", system, call.id, attempt))


@dataclass
class Bank:
    customers: dict[str, Customer]
    card_status: dict[str, str] = field(default_factory=dict)  # system of record
    replacement_orders: Counter = field(default_factory=Counter)
    refunds: list[tuple[str, float, bool]] = field(default_factory=list)  # (call, amount, approved)
    _done: dict[str, dict] = field(default_factory=dict)  # idempotency-key results

    def __post_init__(self) -> None:
        self.card_status = {c.card_id: "active" for c in self.customers.values()}

    # ---- reads ---------------------------------------------------------------------------
    def read(self, system: str, call: Call) -> dict:
        if call.down_system == system or (
            system == "card_replica" and call.down_system == "card_system"
        ):
            raise Outage(system)
        cust = self.customers[call.customer_id]
        if system == "profile":
            return {"verified": call.gave_correct_id, "language": cust.language}
        if system == "history":
            return {"contacts": len(cust.history), "unresolved_complaint": cust.unresolved_complaint,
                    "unresolved": sum(not ok for _, ok in cust.history)}  # fmt: skip
        if system == "products":
            return {
                "products": list(cust.products),
                "gap": cust.cross_sell_gap,
                "vulnerable": cust.vulnerable,
            }
        if system == "card_replica":
            return {"status": "blocked" if call.stale_replica else self.card_status[cust.card_id]}
        if system == "card_system":
            return {"status": self.card_status[cust.card_id]}
        raise KeyError(system)

    # ---- writes --------------------------------------------------------------------------
    def _write(self, op: str, call: Call, key: str | None, attempt: int) -> dict:
        if call.down_system == "card_system":
            raise Outage("card_system")
        if key is not None and key in self._done:
            return self._done[key]  # idempotent replay: same result, no second side effect
        card = self.customers[call.customer_id].card_id
        if op == "block_card":
            self.card_status[card] = "blocked"
        elif op == "order_replacement":
            self.replacement_orders[card] += 1
        result = {"ok": True, "acked": not (call.lost_ack and attempt == 0)}
        if key is not None:
            self._done[key] = {"ok": True, "acked": True}
        return result

    def block_card(self, call: Call, key: str | None = None, attempt: int = 0) -> dict:
        return self._write("block_card", call, key, attempt)

    def order_replacement(self, call: Call, key: str | None = None, attempt: int = 0) -> dict:
        return self._write("order_replacement", call, key, attempt)

    def refund(self, call: Call, amount: float, approved: bool) -> None:
        self.refunds.append((call.id, amount, approved))
