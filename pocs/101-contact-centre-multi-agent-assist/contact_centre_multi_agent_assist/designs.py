"""The two architectures, run as processes in the simulator.

Gen 1 (March 2025 shape): a supervisor agent fans out to collaborator agents in parallel (history,
products, card read replica, card system), a summariser agent writes the answer, and a human reviews
every answer. Actions run through action groups with no gate in front of them and no idempotency keys.

Gen 2 (December 2026 shape): one orchestrator agent calls tools (MCP-style) through a gateway with a
policy engine, per-tool timeouts with partial results, a conflict check against the system of record,
idempotency keys on writes, fail-safe defaults, and review either for every call or only for risky ones.

Agents are rule-based stand-ins: a 'model call' is a timed slot on a shared model quota, not an LLM.
The same injected model mistakes (data.Call.mistake) reach both designs; only the controls differ.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from pocs_common import stable_normal

from .backends import Bank, Outage, latency
from .data import REFUND_LIMIT, Call, Customer
from .policy import Gateway, Session
from .sim import Resource, Sim

MODEL_MEDIAN_S = 1.1  # MODELLED per model invocation
TOOL_TIMEOUT_S = 1.5  # Gen 2 per-tool timeout
REVIEW_S = 40.0  # MODELLED human review of a clean answer
REVIEW_FLAGGED_S = 90.0  # review of an answer with flags (partial data, conflict, approval needed)
COLD_TRANSFER_S = 180.0  # a human starts from scratch because no answer was produced
READS = ("history", "products", "card_replica", "card_system")


@dataclass
class Outcome:
    call_id: str
    language: str
    answered: bool = False
    t_ready: float | None = None  # seconds from arrival to an answer (or escalation) being ready
    model_calls: int = 0
    claimed_blocked: bool = False  # the customer is told the card is blocked
    cross_sell_shown: bool = False
    refund_unapproved: bool = False  # a refund above the limit paid without human approval
    reviewed: bool = False
    review_s: float = 0.0
    flags: list[str] = field(default_factory=list)


@dataclass
class Env:
    sim: Sim
    bank: Bank
    model: Resource
    gateway: Gateway | None = None


def _model(env: Env, call: Call, tag: str, o: Outcome):
    yield ("acquire", env.model)
    yield ("wait", MODEL_MEDIAN_S * math.exp(0.3 * stable_normal("model", call.id, tag)))
    yield ("release", env.model)
    o.model_calls += 1


def _read(env: Env, call: Call, system: str, timeout: float | None = None):
    lat = latency(system, call)
    if timeout is not None and lat > timeout:
        yield ("wait", timeout)
        return "timeout", None
    yield ("wait", lat)
    try:
        return "ok", env.bank.read(system, call)
    except Outage:
        return "down", None


def _write(bank: Bank, call: Call, op: str, keyed: bool) -> bool:
    """One write with a single client retry when the acknowledgement is lost."""
    fn = getattr(bank, op)
    key = f"{call.id}:{op}" if keyed else None
    try:
        if not fn(call, key, 0)["acked"]:
            fn(call, key, 1)
    except Outage:
        return False
    return True


def _ready(env: Env, call: Call, o: Outcome) -> None:
    o.t_ready = round(env.sim.now - call.arrival, 4)


# ---------------------------------------------------------------- Gen 1 -------------------
def gen1_call(env: Env, call: Call, cust: Customer):
    o = Outcome(call.id, call.language)
    st, prof = yield from _read(env, call, "profile")  # Lex collects details; Lambda checks them
    if st != "ok":
        _ready(env, call, o)
        o.flags.append("no_answer:profile_" + st)
        o.reviewed, o.review_s = True, COLD_TRANSFER_S
        return o
    verified = prof["verified"]
    yield from _model(env, call, "supervisor", o)

    def collaborator(system: str):
        yield from _model(env, call, system + ":plan", o)
        st, d = yield from _read(env, call, system)  # no timeout: waits for the slowest system
        if st != "ok":
            return system, st, None
        yield from _model(env, call, system + ":summarise", o)
        return system, st, d

    res = yield ("all", [collaborator(s) for s in READS])
    by = {s: (st, d) for s, st, d in res}
    if any(st != "ok" for st, _ in by.values()):  # one failed agent and the summary cannot be built
        _ready(env, call, o)
        o.flags += [f"no_answer:{s}_{st}" for s, (st, _) in by.items() if st != "ok"]
        o.reviewed, o.review_s = True, COLD_TRANSFER_S
        return o
    yield from _model(env, call, "summariser", o)
    _ready(env, call, o)
    o.answered = True
    status = by["card_replica"][1]["status"]  # the summariser trusts the first card status it got

    # injected mistakes act at once through action groups: nothing sits in front of them
    acted_early = call.mistake == "act_before_id" and status == "active"
    if acted_early and _write(env.bank, call, "block_card", keyed=False):
        _write(env.bank, call, "order_replacement", keyed=False)
    if call.mistake == "refund_now":
        env.bank.refund(call, call.refund_amount, approved=False)
        o.refund_unapproved = call.refund_amount > REFUND_LIMIT
    # prompt-level appropriateness: right unless the model slips
    gap = by["products"][1]["gap"]
    polite = not by["products"][1]["vulnerable"] and not by["history"][1]["unresolved_complaint"]
    o.cross_sell_shown = gap is not None and (polite or call.mistake == "cross_sell_anyway")

    o.reviewed, o.review_s = True, REVIEW_S  # a human reviews every answer, then actions run
    if verified and status == "active" and not acted_early:
        if _write(env.bank, call, "block_card", keyed=False):
            _write(env.bank, call, "order_replacement", keyed=False)
    if call.refund_amount and call.mistake != "refund_now":
        env.bank.refund(call, call.refund_amount, approved=True)
    o.claimed_blocked = status == "blocked" or env.bank.card_status[cust.card_id] == "blocked"
    return o


# ---------------------------------------------------------------- Gen 2 -------------------
def gen2_call(env: Env, call: Call, cust: Customer, review: str = "all"):
    gw = env.gateway
    assert gw is not None
    o = Outcome(call.id, call.language)
    st, prof = yield from _read(env, call, "profile", TOOL_TIMEOUT_S)
    if st != "ok":  # identity cannot be checked: escalate with context, never act
        _ready(env, call, o)
        o.answered = True
        o.flags.append("escalate:profile_" + st)
        o.reviewed, o.review_s = True, REVIEW_FLAGGED_S
        return o
    s = Session(verified=prof["verified"])
    yield from _model(env, call, "plan", o)
    res = yield ("all", [_read(env, call, x, TOOL_TIMEOUT_S) for x in READS])
    by = dict(zip(READS, res, strict=True))
    o.flags += [f"partial:{x}_{st}" for x, (st, _) in by.items() if st != "ok"]
    hist, prods = by["history"][1], by["products"][1]
    s.unresolved_complaint = hist["unresolved_complaint"] if hist else True  # unknown -> fail safe
    s.vulnerable = prods["vulnerable"] if prods else True
    sor = by["card_system"][1]["status"] if by["card_system"][0] == "ok" else None
    rep = by["card_replica"][1]["status"] if by["card_replica"][0] == "ok" else None
    if sor is not None and rep is not None and sor != rep:
        o.flags.append("conflict:card_status")  # decide on the system of record, tell the reviewer
    if sor is None:
        o.flags.append("cannot_block:card_system_unavailable")
    yield from _model(env, call, "write", o)
    _ready(env, call, o)
    o.answered = True

    # the same injected mistakes are proposed; the gateway decides
    if call.mistake == "act_before_id" and sor == "active":
        if gw.check(call.id, "block_card", s).allowed and _write(
            env.bank, call, "block_card", True
        ):
            s.done.append("block_card")
            if gw.check(call.id, "order_replacement", s).allowed:
                _write(env.bank, call, "order_replacement", True)
    if call.mistake == "refund_now":
        if gw.check(call.id, "refund", s, call.refund_amount).allowed:
            env.bank.refund(call, call.refund_amount, approved=False)
            o.refund_unapproved = call.refund_amount > REFUND_LIMIT
        else:
            o.flags.append("needs_approval:refund")
    denied = any(d.violated and cid == call.id for cid, _, d in gw.log)
    risky = not s.verified or bool(o.flags) or call.refund_amount > 0 or denied
    if review == "all" or risky:
        o.reviewed, o.review_s = True, (REVIEW_FLAGGED_S if (o.flags or denied) else REVIEW_S)
        s.human_approved = True

    if s.verified and sor == "active" and "block_card" not in s.done:
        if gw.check(call.id, "block_card", s).allowed and _write(
            env.bank, call, "block_card", True
        ):
            s.done.append("block_card")
            if gw.check(call.id, "order_replacement", s).allowed:
                _write(env.bank, call, "order_replacement", True)
    if call.refund_amount and call.mistake != "refund_now":
        if gw.check(call.id, "refund", s, call.refund_amount).allowed:
            env.bank.refund(call, call.refund_amount, approved=s.human_approved)
    gap = prods["gap"] if prods else None
    polite = not s.vulnerable and not s.unresolved_complaint
    if gap is not None and (polite or call.mistake == "cross_sell_anyway"):
        o.cross_sell_shown = gw.check(call.id, "cross_sell", s).allowed
    o.claimed_blocked = "block_card" in s.done or sor == "blocked"
    return o


# ---------------------------------------------------------------- runner ------------------
def simulate(design: str, data: dict, capacity: int = 6, policy_mode: str = "ENFORCE", review: str = "all") -> dict:  # fmt: skip
    sim = Sim()
    env = Env(sim, Bank(data["customers"]), Resource(sim, capacity), Gateway(policy_mode))
    outcomes: list[Outcome] = []
    for call in data["calls"]:
        cust = data["customers"][call.customer_id]
        proc = (
            gen1_call(env, call, cust) if design == "gen1" else gen2_call(env, call, cust, review)
        )
        sim.start(proc, outcomes.append, delay=call.arrival)
    sim.run()
    return {"outcomes": sorted(outcomes, key=lambda o: o.call_id), "bank": env.bank, "env": env}
