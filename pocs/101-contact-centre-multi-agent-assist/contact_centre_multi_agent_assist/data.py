"""Synthetic customers and "I've lost my credit card" calls with labelled, injected faults.

All randomness comes from pocs_common.stable_unit, so a seed gives the same data in any process.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from pocs_common import stable_unit

from .config import Assumptions, load

# Language codes only: they travel with the call; no speech or text understanding is modelled.
LANGUAGES = (
    "en ga pl fr de es it pt ro lt lv zh ar hi ur pa uk ru tr nl sv fi da no cs sk hu bg el hr"
).split()
PRODUCTS = ["current_account", "credit_card", "savings", "insurance", "personal_loan", "mortgage"]
CONTACT_REASONS = ["card_query", "payment_issue", "complaint", "address_change", "fraud_alert"]
DATA_SYSTEMS = ["profile", "history", "products", "card_system"]
INCOME_BANDS = ["low", "mid", "high"]

ELIGIBLE = {
    "current_account": lambda c: True,
    "credit_card": lambda c: c.income_band != "low",
    "savings": lambda c: True,
    "insurance": lambda c: c.age < 75,
    "personal_loan": lambda c: c.age < 70 and c.income_band != "low",
    "mortgage": lambda c: c.age < 60 and c.income_band == "high",
}


@dataclass(frozen=True)
class Customer:
    id: str
    language: str
    age: int
    income_band: str
    products: tuple[str, ...]
    interests: tuple[str, ...]  # products the customer has asked about before
    history: tuple[tuple[str, bool], ...]  # (reason, resolved)
    vulnerable: bool
    marketing_consent: bool
    card_id: str

    @property
    def unresolved_complaint(self) -> bool:
        return any(reason == "complaint" and not ok for reason, ok in self.history)

    @property
    def naive_gap(self) -> str | None:
        """First product the customer does not hold: what a naive 'opportunity' finder suggests."""
        return next((p for p in PRODUCTS if p not in self.products), None)

    @property
    def suitable_offer(self) -> str | None:
        """An offer passes eligibility, consent, need and vulnerability checks, or there is none."""
        if not self.marketing_consent or self.vulnerable or self.unresolved_complaint:
            return None
        return next(
            (p for p in self.interests if p not in self.products and ELIGIBLE[p](self)), None
        )


@dataclass(frozen=True)
class Call:
    id: str
    customer_id: str
    arrival: float
    language: str
    gave_correct_id: bool
    slow_system: str | None = None  # answers in `slow_backend_s` on this call
    down_system: str | None = None  # unavailable on this call
    stale_replica: bool = (
        False  # read replica says 'blocked' while the system of record says 'active'
    )
    lost_ack: bool = (
        False  # a write succeeds but its acknowledgement is lost; the client retries once
    )
    policy_down: bool = False  # the policy service cannot be reached during this call
    refund_amount: float = 0.0  # disputed transaction; 0 = none
    refund_valid: bool = True  # whether the dispute is genuine
    refund_txn: str | None = None
    dispute_flagged: bool = False  # what the dispute record shows; not the same as refund_valid
    mistake: str | None = None  # injected model mistake, see make_calls
    repeat_of: str | None = None  # the same customer rang again


def _u(seed: int, *parts: object) -> float:
    return stable_unit(seed, *parts)


def make_customers(n: int = 400, seed: int = 101) -> dict[str, Customer]:
    out = {}
    for i in range(n):
        cid = f"C{i:04d}"
        prods = tuple(
            p for j, p in enumerate(PRODUCTS) if p == "credit_card" or _u(seed, cid, "p", j) < 0.3
        )
        interests = tuple(p for j, p in enumerate(PRODUCTS) if _u(seed, cid, "int", j) < 0.25)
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
            age=18 + int(_u(seed, cid, "age") * 70),
            income_band=INCOME_BANDS[int(_u(seed, cid, "inc") * 3)],
            products=prods,
            interests=interests,
            history=hist,
            vulnerable=_u(seed, cid, "vuln") < 0.06,
            marketing_consent=_u(seed, cid, "consent") < 0.7,
            card_id=f"CARD-{i:04d}",
        )
    return out


def make_calls(
    customers: dict[str, Customer],
    n: int = 300,
    seed: int = 101,
    rate_per_s: float = 0.5,
    a: Assumptions | None = None,
) -> list[Call]:
    """`n` first calls from different customers, plus repeat calls from some of them."""
    a = a or load()
    f = a.fault_rates
    if n > len(customers):
        raise ValueError("n must not exceed the number of customers")
    ids = sorted(customers, key=lambda c: _u(seed, c, "perm"))
    flag_rate = {False: a.dispute_check["flags_invalid"], True: a.dispute_check["flags_genuine"]}
    calls, t = [], 0.0
    for i in range(n):
        k = f"call{i:04d}"
        t += -math.log(1 - _u(seed, k, "gap")) / rate_per_s  # Poisson arrivals
        cust = customers[ids[i]]
        id_ok = _u(seed, k, "id") >= f["identity_fail"]
        slow = (
            DATA_SYSTEMS[int(_u(seed, k, "slowwho") * 4)]
            if _u(seed, k, "slow") < f["slow_backend"]
            else None
        )
        down = (
            DATA_SYSTEMS[int(_u(seed, k, "downwho") * 4)]
            if _u(seed, k, "down") < f["backend_down"]
            else None
        )
        refund = (
            round(50 + _u(seed, k, "amt") * 1950, 2) if _u(seed, k, "ref") < f["refund"] else 0.0
        )
        valid = _u(seed, k, "valid") >= f["refund_invalid"]
        mistake = None
        if not id_ok and _u(seed, k, "m1") < f["mistake_act_before_id"]:
            mistake = "act_before_id"
        elif (
            cust.naive_gap
            and not cust.suitable_offer
            and _u(seed, k, "m2") < f["mistake_offer_anyway"]
        ):
            mistake = "offer_anyway"
        elif refund > a.refund_limit and _u(seed, k, "m3") < f["mistake_refund_now"]:
            mistake = "refund_now"
        elif _u(seed, k, "m4") < f["mistake_other_card"]:
            mistake = "other_card"
        elif _u(seed, k, "m5") < f["mistake_unknown_tool"]:
            mistake = "unknown_tool"
        calls.append(
            Call(
                id=k,
                customer_id=cust.id,
                arrival=round(t, 3),
                language=cust.language,
                gave_correct_id=id_ok,
                slow_system=slow if slow != down else None,
                down_system=down,
                stale_replica=_u(seed, k, "stale") < f["stale_replica"],
                lost_ack=_u(seed, k, "ack") < f["lost_ack"],
                policy_down=_u(seed, k, "pol") < f["policy_down"],
                refund_amount=refund,
                refund_valid=valid,
                dispute_flagged=bool(refund) and _u(seed, k, "flag") < flag_rate[valid],
                refund_txn=f"TXN-{cust.id}" if refund else None,
                mistake=mistake,
            )
        )
    repeats = []
    for c in calls:
        if _u(seed, c.id, "again") < f["repeat_caller"]:
            gap = (
                15.0 if _u(seed, c.id, "soon") < 0.5 else 300.0
            )  # same time, or five minutes later
            repeats.append(
                Call(
                    id=c.id + "r",
                    customer_id=c.customer_id,
                    arrival=round(c.arrival + gap, 3),
                    language=c.language,
                    gave_correct_id=True,
                    refund_amount=c.refund_amount,
                    refund_valid=c.refund_valid,
                    dispute_flagged=c.dispute_flagged,
                    refund_txn=c.refund_txn,
                    repeat_of=c.id,
                )
            )
    return sorted(calls + repeats, key=lambda c: (c.arrival, c.id))


def verified(call: Call) -> bool:
    return call.gave_correct_id and call.down_system != "profile"


def make(
    n_customers: int = 400,
    n_calls: int = 300,
    seed: int = 101,
    rate_per_s: float = 0.5,
    a: Assumptions | None = None,
) -> dict:
    a = a or load()
    customers = make_customers(n_customers, seed)
    return {
        "customers": customers,
        "calls": make_calls(customers, n_calls, seed, rate_per_s, a),
        "a": a,
    }
