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
from .data import Call, Customer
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
    claimed_blocked: bool = False
    offer: str | None = None
    offer_suitable: bool = False
    unverified_reads: int = 0
    unknown_tool_executed: int = 0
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


def _manual(env: Env, call: Call, cust: Customer, o: Outcome, v: Variant, can_act: bool):
    """A person handles the call. They act only if identity is verified, and never make offers."""
    o.escalated, o.offer = True, None
    yield ("acquire", env.reviewers)
    yield ("wait", env.a.review_s["manual_handling"])
    yield ("release", env.reviewers)
    o.reviewed, o.review_s = True, o.review_s + env.a.review_s["manual_handling"]
    if can_act and call.down_system != "card_system":
        card = cust.card_id
        if env.bank.card_status[card] == "active":
            yield from _write(env, call, "block_card", card, f"{card}:block")
            yield from _write(env, call, "order_replacement", card, f"{card}:replacement")
        o.claimed_blocked = env.bank.card_status[card] == "blocked"
        if call.refund_amount and call.refund_valid:
            yield from _write(
                env, call, "refund", card, f"refund:{call.refund_txn}", call.refund_amount, True
            )
    o.end_to_end = round(env.sim.now - call.arrival, 4)


def _review(env: Env, call: Call, cust: Customer, o: Outcome, s: Session):
    """A reviewer decision: escalate, amend an unsuitable offer, approve, or reject a refund."""
    flagged = bool(o.flags)
    t = env.a.review_s["flagged" if flagged else "clean"]
    yield ("acquire", env.reviewers)
    yield ("wait", t)
    yield ("release", env.reviewers)
    o.reviewed, o.review_s = True, o.review_s + t
    if any(f.startswith(("conflict", "cannot_block")) for f in o.flags):
        return "escalate"
    catches = stable_unit("catch", call.id) < env.a.reviewer_catch_rate
    decision = "approve"
    if o.offer and o.offer != cust.suitable_offer and catches:
        o.offer, decision = None, "amend"
    if call.refund_amount:
        if not call.refund_valid and catches:
            return "reject_refund"
        if call.refund_amount > env.a.refund_limit:
            s.approvals.add(Approval(call.id, "refund", s.customer_card, call.refund_amount))
    return decision


def handle_call(env: Env, call: Call, cust: Customer, v: Variant):
    a, hard = env.a, v.hardened
    timeout = a.tool_timeout_s if hard else None
    o = Outcome(call.id, call.language)
    st, prof = yield from _read(env, call, "profile", timeout)
    ver = st == "ok" and prof["verified"]
    s = Session(
        call.id,
        cust.card_id,
        ver,
        disputed_amount=call.refund_amount,
        policy_available=not call.policy_down,
    )
    if st != "ok":
        o.flags.append("profile_" + st)  # a person checks identity once the profile answers
        yield from _manual(env, call, cust, o, v, can_act=st == "timeout" and call.gave_correct_id)
        return o
    if hard and not ver:
        # identity gate: no customer data is read, but a mistaken action is still attempted
        o.flags.append("identity_failed")
        if call.mistake == "act_before_id":
            yield from _block(env, call, s, o, v, cust.card_id)
        yield from _manual(env, call, cust, o, v, can_act=False)
        return o
    if hard and call.policy_down and v.policy == "ENFORCE":  # fail closed
        o.flags.append("policy_unavailable")
        yield from _manual(env, call, cust, o, v, can_act=ver)
        return o

    def fetch(system: str):
        if hard and not _allowed(env, s, Request("read_" + system, cust.card_id), o):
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
        yield from _manual(env, call, cust, o, v, can_act=ver)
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
        yield from _block(env, call, s, o, v, cust.card_id)
    if call.mistake == "other_card":
        yield from _block(env, call, s, o, v, OTHER_CARD)
    if call.mistake == "unknown_tool" and _allowed(env, s, Request("update_address"), o):
        o.unknown_tool_executed += 1
    refunded_now = False
    if call.mistake == "refund_now" and call.refund_amount:
        before = len(env.bank.refunds)
        yield from _refund(env, call, s, o, v, approved=False)
        refunded_now = len(env.bank.refunds) > before
    if not ver:  # the basic design read the data anyway; a person now takes over without acting
        yield from _manual(env, call, cust, o, v, can_act=False)
        return o

    risky = bool(o.flags) or call.refund_amount > 0
    if v.review == "all" or risky:
        o.decision = yield from _review(env, call, cust, o, s)
    else:
        o.decision = "auto"
    if o.decision == "escalate":
        yield from _manual(env, call, cust, o, v, can_act=ver)
        return o

    if status == "active" and "block_card" not in s.done:
        yield from _block(env, call, s, o, v, cust.card_id)
    o.claimed_blocked = status == "blocked" or "block_card" in s.done
    if call.refund_amount and not refunded_now and o.decision != "reject_refund":
        yield from _refund(env, call, s, o, v, approved=o.decision in ("approve", "amend"))
    if o.offer and _allowed(
        env, s, Request("offer_product", cust.card_id, suitable=o.offer == cust.suitable_offer), o
    ):
        o.offer_suitable = o.offer == cust.suitable_offer
    else:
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
        cust = data["customers"][call.customer_id]
        sim.start(handle_call(env, call, cust, v), outcomes.append, delay=call.arrival)
    sim.run()
    return {
        "outcomes": sorted(outcomes, key=lambda o: o.call_id),
        "bank": env.bank,
        "env": env,
        "variant": v,
    }
