"""Five variants of the same contact-centre flow, run as processes in the simulator.

A  Basic multi-agent. A supervisor, four collaborator agents and a summariser. No timeouts, no
   gateway, no idempotency keys, and data is read before identity is checked.
B  Hardened multi-agent. The same agents with controls a careful 2025 team could have built:
   identity gate before reads, timeouts with partial answers, a conflict check against the system
   of record, idempotency keys and a policy gateway in ENFORCE mode.
C  Tools-first, policy in LOG mode. One orchestrator makes the same reads as tool calls, with all
   of B's controls, but the gateway only records violations.
D  Tools-first, policy in ENFORCE mode.
E  As D, but a person reviews only risky calls.

A vs B shows the effect of the controls, B vs D the orchestration, C vs D policy enforcement and
D vs E the review strategy. Agents are rule-based stand-ins: a "model call" is a timed slot on a
shared quota.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from pocs_common import stable_normal, stable_unit

from .backends import Bank, Outage, read_latency, write_latency
from .config import Assumptions
from .data import Call
from .policy import Approval, Gateway, Request, Session
from .sim import Resource, Sim

READS = ("history", "products", "card_replica", "card_system")
OTHER_CARD = "CARD-9999"  # a card that belongs to nobody on the call


@dataclass(frozen=True)
class Variant:
    orchestration: str  # "multi" or "tools"
    hardened: bool
    policy: str | None  # None (no gateway), "LOG" or "ENFORCE"
    review: str  # "all" or "risky"


VARIANTS = {
    "A_basic_multi_agent": Variant("multi", False, None, "all"),
    "B_hardened_multi_agent": Variant("multi", True, "ENFORCE", "all"),
    "C_tools_first_policy_log": Variant("tools", True, "LOG", "all"),
    "D_tools_first_policy_enforce": Variant("tools", True, "ENFORCE", "all"),
    "E_tools_first_risk_review": Variant("tools", True, "ENFORCE", "risky"),
}


@dataclass
class Outcome:
    call_id: str
    language: str
    answered: bool = False  # a recommendation was produced
    escalated: bool = False  # handed to a person to handle manually
    rec_ready: float | None = None  # seconds from arrival to a recommendation
    end_to_end: float | None = None  # seconds from arrival until actions are done (incl. review)
    model_calls: int = 0
    claimed_blocked: bool = False  # the customer was told the card is blocked
    blocked_when_claimed: bool = False  # card status in the system of record at that moment
    offer: str | None = None
    unverified_reads: int = 0
    unknown_tool_calls_allowed: int = 0  # calls to an unregistered tool that were not refused
    reviewed: bool = False
    review_s: float = 0.0
    decision: str | None = None  # approve | amend | reject_refund | escalate | auto
    flags: list[str] = field(default_factory=list)


@dataclass
class Env:
    sim: Sim
    bank: Bank
    model: Resource
    reviewers: Resource
    gateway: Gateway | None
    a: Assumptions


def _model(env: Env, call: Call, tag: str, o: Outcome):
    a = env.a
    yield ("acquire", env.model)
    yield (
        "wait",
        a.model_call_median_s * math.exp(a.model_call_sigma * stable_normal("m", call.id, tag)),
    )
    yield ("release", env.model)
    o.model_calls += 1


def _read(env: Env, call: Call, system: str, timeout: float | None):
    lat = read_latency(env.a, system, call)
    if timeout is not None and lat > timeout:
        yield ("wait", timeout)
        return "timeout", None
    yield ("wait", lat)
    try:
        return "ok", env.bank.read(system, call)
    except Outage:
        return "down", None


def _write(
    env: Env,
    call: Call,
    op: str,
    card: str,
    key: str | None,
    amount: float = 0.0,
    approved: bool = False,
):
    """A write with one client retry when the acknowledgement is lost."""
    for attempt in (0, 1):
        yield ("wait", write_latency(env.a, call, op, attempt))
        try:
            r = env.bank.write(op, call, card, key, attempt, amount, approved)
        except Outage:
            return False
        if r["acked"]:
            return True
    return True


def _allowed(env: Env, s: Session, req: Request, o: Outcome) -> bool:
    if env.gateway is None:
        return True
    d = env.gateway.check(req, s)
    if d.violated:
        o.flags.append("policy:" + d.violated.split()[0])
    return d.allowed


def _claim_blocked(env: Env, o: Outcome, card: str) -> None:
    """Record that the customer was told the card is blocked. The true status is kept for
    scoring only; no decision in the flow reads it."""
    o.claimed_blocked = True
    o.blocked_when_claimed = env.bank.card_status.get(card) == "blocked"


def _block(env: Env, call: Call, s: Session, o: Outcome, v: Variant, card: str):
    key = f"{card}:block" if v.hardened else None
    if _allowed(env, s, Request("block_card", card), o):
        if (yield from _write(env, call, "block_card", card, key)):
            s.done.append("block_card")
            rkey = f"{card}:replacement" if v.hardened else None
            if _allowed(env, s, Request("order_replacement", card), o):
                yield from _write(env, call, "order_replacement", card, rkey)


def _refund(env: Env, call: Call, s: Session, o: Outcome, v: Variant, approved: bool):
    amt = call.refund_amount
    if _allowed(env, s, Request("refund", s.customer_card, amt), o):
        key = f"refund:{call.refund_txn}" if v.hardened else None
        yield from _write(env, call, "refund", s.customer_card, key, amt, approved)


def _manual(env: Env, call: Call, o: Outcome, verified: bool | None, card: str | None):
    """A person handles the call using the same systems the assist uses, and never makes offers.

    verified=None means the person repeats the identity check without a timeout.
    """
    o.escalated, o.offer = True, None
    yield ("acquire", env.reviewers)
    yield ("wait", env.a.review_s["manual_handling"])
    if verified is None:
        st, prof = yield from _read(env, call, "profile", None)
        verified = st == "ok" and prof["verified"]
        card = prof["card_id"] if st == "ok" else None
    if verified and card is not None:
        st, cs = yield from _read(env, call, "card_system", None)
        if st == "ok" and cs["status"] == "active":
            if (yield from _write(env, call, "block_card", card, f"{card}:block")):
                yield from _write(env, call, "order_replacement", card, f"{card}:replacement")
                _claim_blocked(env, o, card)
        elif st == "ok":
            _claim_blocked(env, o, card)
        if call.refund_amount:
            st, dispute = yield from _read(env, call, "disputes", None)
            if st == "ok" and not dispute["flagged"]:
                key = f"refund:{call.refund_txn}"
                yield from _write(env, call, "refund", card, key, call.refund_amount, True)
    yield ("release", env.reviewers)
    o.reviewed, o.review_s = True, o.review_s + env.a.review_s["manual_handling"]
    o.end_to_end = round(env.sim.now - call.arrival, 4)


def _review(env: Env, call: Call, o: Outcome, s: Session, products: dict | None):
    """A reviewer decision: escalate, amend an unsuitable offer, approve, or reject a refund.

    The reviewer sees the recommendation, the product data behind it (including the eligibility
    service's suitable offer) and, for refunds, the dispute record. Nothing else.
    """
    t = env.a.review_s["flagged" if o.flags else "clean"]
    yield ("acquire", env.reviewers)
    yield ("wait", t)
    dispute = None
    if call.refund_amount:
        st, dispute = yield from _read(env, call, "disputes", None)
    yield ("release", env.reviewers)
    o.reviewed, o.review_s = True, o.review_s + t
    if any(f.startswith(("conflict", "cannot_block")) for f in o.flags):
        return "escalate"
    decision = "approve"
    checks_offer = stable_unit("offer-check", call.id) < env.a.reviewer_offer_check_rate
    if o.offer and checks_offer and (products is None or o.offer != products["suitable_offer"]):
        o.offer, decision = None, "amend"
    if call.refund_amount:
        if dispute is None or dispute["flagged"]:
            return "reject_refund"
        if call.refund_amount > env.a.refund_limit:
            s.approvals.add(Approval(call.id, "refund", s.customer_card, call.refund_amount))
    return decision


def handle_call(env: Env, call: Call, v: Variant):
    a, hard = env.a, v.hardened
    timeout = a.tool_timeout_s if hard else None
    o = Outcome(call.id, call.language)
    st, prof = yield from _read(env, call, "profile", timeout)
    if st != "ok":
        o.flags.append("profile_" + st)  # a person repeats the identity check
        yield from _manual(env, call, o, verified=None, card=None)
        return o
    ver, card = prof["verified"], prof["card_id"]
    s = Session(
        call.id,
        card,
        ver,
        disputed_amount=call.refund_amount,
        policy_available=not call.policy_down,
    )
    if hard and not ver:
        # identity gate: no customer data is read, but a mistaken action is still attempted
        o.flags.append("identity_failed")
        if call.mistake == "act_before_id":
            yield from _block(env, call, s, o, v, card)
        yield from _manual(env, call, o, verified=False, card=card)
        return o
    if hard and call.policy_down and v.policy == "ENFORCE":  # fail closed
        o.flags.append("policy_unavailable")
        yield from _manual(env, call, o, verified=ver, card=card)
        return o

    def fetch(system: str):
        req = Request("read_" + system, card if system.startswith("card") else None)
        if hard and not _allowed(env, s, req, o):
            return system, "denied", None
        if not ver:
            o.unverified_reads += 1
        st, d = yield from _read(env, call, system, timeout)
        return system, st, d

    def agent(system: str):
        yield from _model(env, call, system + ":plan", o)
        r = yield from fetch(system)
        if r[1] == "ok":
            yield from _model(env, call, system + ":summarise", o)
        return r

    multi = v.orchestration == "multi"
    yield from _model(env, call, "supervisor" if multi else "plan", o)
    res = yield ("all", [agent(x) if multi else fetch(x) for x in READS])
    by = {x: (st, d) for x, st, d in res}
    bad = [x for x, (st, _) in by.items() if st != "ok"]
    if bad and not hard:  # one failed agent and the summariser has nothing to work with
        o.flags += [f"no_answer:{x}_{by[x][0]}" for x in bad]
        yield from _manual(env, call, o, verified=ver, card=card)
        return o
    o.flags += [f"partial:{x}_{by[x][0]}" for x in bad]
    hist, prods = by["history"][1], by["products"][1]
    s.unresolved_complaint = hist["unresolved_complaint"] if hist else True  # unknown -> fail safe
    s.vulnerable = prods["vulnerable"] if prods else True
    sor = by["card_system"][1]["status"] if by["card_system"][0] == "ok" else None
    rep = by["card_replica"][1]["status"] if by["card_replica"][0] == "ok" else None
    if hard:
        status = sor
        if sor is not None and rep is not None and sor != rep:
            o.flags.append("conflict:card_status")
        if sor is None:
            o.flags.append("cannot_block:card_system_unavailable")
    else:
        status = rep  # the summariser uses the replica's answer
    yield from _model(env, call, "summariser" if multi else "write", o)
    o.answered, o.rec_ready = True, round(env.sim.now - call.arrival, 4)

    if prods is not None:
        pushy = call.mistake == "offer_anyway"
        if hard:  # proposes only an offer that passed eligibility, consent and need checks
            o.offer = prods["suitable_offer"] or (prods["naive_gap"] if pushy else None)
        elif pushy or not (s.vulnerable or s.unresolved_complaint):
            o.offer = prods["naive_gap"]  # the first product the customer does not hold

    # injected mistakes that act at once, before any review
    if call.mistake == "act_before_id" and status == "active":
        yield from _block(env, call, s, o, v, card)
    if call.mistake == "other_card":
        yield from _block(env, call, s, o, v, OTHER_CARD)
    if call.mistake == "unknown_tool" and _allowed(env, s, Request("update_address"), o):
        o.unknown_tool_calls_allowed += 1
    refunded_now = False
    if call.mistake == "refund_now" and call.refund_amount:
        before = len(env.bank.refunds)
        yield from _refund(env, call, s, o, v, approved=False)
        refunded_now = len(env.bank.refunds) > before
    if not ver:  # the basic design read the data anyway; a person now takes over without acting
        yield from _manual(env, call, o, verified=False, card=card)
        return o

    risky = bool(o.flags) or call.refund_amount > 0
    if v.review == "all" or risky:
        o.decision = yield from _review(env, call, o, s, prods)
    else:
        o.decision = "auto"
    if o.decision == "escalate":
        yield from _manual(env, call, o, verified=ver, card=card)
        return o

    if status == "active" and "block_card" not in s.done:
        yield from _block(env, call, s, o, v, card)
    if status == "blocked" or "block_card" in s.done:
        _claim_blocked(env, o, card)
    if call.refund_amount and not refunded_now and o.decision != "reject_refund":
        yield from _refund(env, call, s, o, v, approved=o.decision in ("approve", "amend"))
    if o.offer:
        offer = Request(
            "offer_product", product=o.offer, suitable=o.offer == prods["suitable_offer"]
        )
        if not _allowed(env, s, offer, o):
            o.offer = None
    o.end_to_end = round(env.sim.now - call.arrival, 4)
    return o


def simulate(variant: str | Variant, data: dict, capacity: int = 6) -> dict:
    v = VARIANTS[variant] if isinstance(variant, str) else variant
    a: Assumptions = data["a"]
    sim = Sim()
    gw = Gateway(v.policy, a.refund_limit) if v.policy else None
    env = Env(
        sim, Bank(data["customers"], a), Resource(sim, capacity), Resource(sim, a.reviewers), gw, a
    )
    outcomes: list[Outcome] = []
    for call in data["calls"]:
        sim.start(handle_call(env, call, v), outcomes.append, delay=call.arrival)
    sim.run()
    return {
        "outcomes": sorted(outcomes, key=lambda o: o.call_id),
        "bank": env.bank,
        "env": env,
        "variant": v,
    }
