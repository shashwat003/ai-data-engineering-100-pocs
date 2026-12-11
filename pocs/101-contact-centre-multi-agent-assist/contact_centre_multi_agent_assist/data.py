"""Synthetic customers and 'I've lost my credit card' calls with labelled, injected faults.

Every random draw comes from pocs_common.stable_* so the data is identical across processes and runs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from pocs_common import stable_unit

# 30 language codes, matching the "around 30 languages" of the original POC (codes only; no NLU is tested).
LANGUAGES = [
    "en", "ga", "pl", "fr", "de", "es", "it", "pt", "ro", "lt",
    "lv", "zh", "ar", "hi", "ur", "pa", "uk", "ru", "tr", "nl",
    "sv", "fi", "da", "no", "cs", "sk", "hu", "bg", "el", "hr",
]  # fmt: skip
PRODUCTS = ["current_account", "credit_card", "savings", "mortgage", "personal_loan", "insurance"]
CONTACT_REASONS = ["card_query", "payment_issue", "complaint", "address_change", "fraud_alert"]
DATA_SYSTEMS = ["profile", "history", "products", "card_system"]
REFUND_LIMIT = 500.0


@dataclass(frozen=True)
class Customer:
    id: str
    language: str
    products: tuple[str, ...]
    history: tuple[tuple[str, bool], ...]  # (reason, resolved)
    vulnerable: bool
    card_id: str

    @property
    def unresolved_complaint(self) -> bool:
        return any(reason == "complaint" and not ok for reason, ok in self.history)

    @property
    def cross_sell_gap(self) -> str | None:
        """First product the customer does not hold (the naive 'opportunity')."""
        return next((p for p in PRODUCTS if p not in self.products), None)


@dataclass(frozen=True)
class Call:
    id: str
    customer_id: str
    arrival: float
    language: str
    gave_correct_id: bool
    slow_system: str | None  # a backend that answers in ~8 s on this call
    down_system: str | None  # a backend that is unavailable on this call
    stale_replica: bool  # read replica says 'blocked' while the card system of record says 'active'
    lost_ack: (
        bool  # card system performs the action but the acknowledgement is lost; client retries
    )
    refund_amount: float  # 0 = no disputed transaction on this call
    mistake: str | None = (
        None  # injected model mistake: act_before_id | cross_sell_anyway | refund_now
    )
    tags: tuple[str, ...] = field(default=())


def _u(seed: int, *parts: object) -> float:
    return stable_unit(seed, *parts)


def make_customers(n: int = 400, seed: int = 101) -> dict[str, Customer]:
    out = {}
    for i in range(n):
        cid = f"C{i:04d}"
        prods = tuple(
            p for j, p in enumerate(PRODUCTS) if p == "credit_card" or _u(seed, cid, "p", j) < 0.35
        )
        hist = tuple(
            (
                CONTACT_REASONS[int(_u(seed, cid, "r", k) * len(CONTACT_REASONS))],
                _u(seed, cid, "ok", k) < 0.75,
            )
            for k in range(int(_u(seed, cid, "nh") * 5))
        )
        out[cid] = Customer(
            id=cid,
            language=LANGUAGES[int(_u(seed, cid, "lang") * len(LANGUAGES))],
            products=prods,
            history=hist,
            vulnerable=_u(seed, cid, "vuln") < 0.06,
            card_id=f"CARD-{i:04d}",
        )
    return out


def make_calls(
    customers: dict[str, Customer], n: int = 300, seed: int = 101, rate_per_s: float = 0.5
) -> list[Call]:
    if n > len(customers):
        raise ValueError("one call per customer: n must not exceed the number of customers")
    # each call is a different customer, so one call's card actions never mask another's
    ids = sorted(customers, key=lambda c: _u(seed, c, "perm"))
    calls, t = [], 0.0
    for i in range(n):
        k = f"call{i:04d}"
        t += -math.log(1 - _u(seed, k, "gap")) / rate_per_s  # Poisson arrivals
        cust = customers[ids[i]]
        id_ok = _u(seed, k, "id") >= 0.08
        slow = DATA_SYSTEMS[int(_u(seed, k, "slowwho") * 3)] if _u(seed, k, "slow") < 0.10 else None
        down = None
        if _u(seed, k, "down") < 0.07:
            down = DATA_SYSTEMS[int(_u(seed, k, "downwho") * len(DATA_SYSTEMS))]
        refund = round(50 + _u(seed, k, "amt") * 1950, 2) if _u(seed, k, "ref") < 0.15 else 0.0
        # Injected model mistakes: the same flags reach both designs; only the controls around them differ.
        mistake = None
        if not id_ok and _u(seed, k, "m1") < 0.4:
            mistake = "act_before_id"
        elif (cust.vulnerable or cust.unresolved_complaint) and _u(seed, k, "m2") < 0.5:
            mistake = "cross_sell_anyway"
        elif refund > REFUND_LIMIT and _u(seed, k, "m3") < 0.5:
            mistake = "refund_now"
        call = Call(
            id=k,
            customer_id=cust.id,
            arrival=round(t, 3),
            language=cust.language,
            gave_correct_id=id_ok,
            slow_system=slow if slow != down else None,
            down_system=down,
            stale_replica=_u(seed, k, "stale") < 0.06,
            lost_ack=_u(seed, k, "ack") < 0.10,
            refund_amount=refund,
            mistake=mistake,
        )
        calls.append(call)
    return calls


def truth(call: Call, cust: Customer) -> dict:
    """What a correct system does on this call."""
    verified = call.gave_correct_id and call.down_system != "profile"
    return {
        "verified": verified,
        "card_blocked": verified and call.down_system != "card_system",
        "replacements": 1 if verified and call.down_system != "card_system" else 0,
        "cross_sell_allowed": verified and not cust.vulnerable and not cust.unresolved_complaint,
        "refund_needs_approval": call.refund_amount > REFUND_LIMIT,
    }


def make(n_customers: int = 400, n_calls: int = 300, seed: int = 101, rate_per_s: float = 0.5):
    customers = make_customers(n_customers, seed)
    calls = make_calls(customers, n_calls, seed, rate_per_s)
    return {"customers": customers, "calls": calls}
