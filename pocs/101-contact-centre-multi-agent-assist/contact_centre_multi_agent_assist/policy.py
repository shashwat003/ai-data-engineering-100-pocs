"""Tool gateway with a policy engine in front of every tool call.

Deny by default: a tool that is not registered is refused, parameters are validated, and rules can
depend on what already happened in the session (e.g. no replacement before a successful block).
LOG mode records violations and lets them through; ENFORCE mode blocks them. If the policy service
cannot be reached, ENFORCE fails closed and LOG fails open.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# Registered tools and the parameters each one must be called with.
TOOLS: dict[str, frozenset[str]] = {
    "read_history": frozenset(),
    "read_products": frozenset(),
    "read_card_replica": frozenset({"card_id"}),
    "read_card_system": frozenset({"card_id"}),
    "block_card": frozenset({"card_id"}),
    "order_replacement": frozenset({"card_id"}),
    "refund": frozenset({"card_id", "amount"}),
    "offer_product": frozenset({"product"}),
}


@dataclass(frozen=True)
class Approval:
    """A reviewer's approval, bound to one call, one action, one card and one amount."""

    call_id: str
    action: str
    card_id: str
    amount: float


@dataclass(frozen=True)
class Request:
    tool: str
    card_id: str | None = None
    amount: float | None = None
    product: str | None = None
    suitable: bool = True  # for offer_product: the eligibility service's answer for this product

    def params(self) -> frozenset[str]:
        return frozenset(
            k for k in ("card_id", "amount", "product") if getattr(self, k) is not None
        )


@dataclass
class Session:
    call_id: str
    customer_card: str
    verified: bool
    vulnerable: bool = False
    unresolved_complaint: bool = False
    disputed_amount: float = 0.0
    policy_available: bool = True
    done: list[str] = field(default_factory=list)
    approvals: set[Approval] = field(default_factory=set)


@dataclass(frozen=True)
class Decision:
    tool: str
    allowed: bool
    violated: str | None


def violated_rule(req: Request, s: Session, refund_limit: float) -> str | None:
    if req.tool not in TOOLS:
        return "R0 unknown tool"
    if not s.policy_available:
        return "R9 policy service unavailable"
    if req.params() != TOOLS[req.tool]:
        return f"R10 {req.tool} needs exactly these parameters: {sorted(TOOLS[req.tool])}"
    for name in ("card_id", "product"):
        value = getattr(req, name)
        if value is not None and (not isinstance(value, str) or not value):
            return f"R10 {name} must be a non-empty string"
    if not s.verified:
        return "R1 identity must be verified before any customer data or action"
    if req.card_id is not None and req.card_id != s.customer_card:
        return "R6 card does not belong to the verified customer"
    if req.tool == "order_replacement" and "block_card" not in s.done:
        return "R2 a replacement may only follow a successful block"
    if req.tool == "offer_product":
        if s.vulnerable or s.unresolved_complaint:
            return "R3 no offers to vulnerable customers or with an open complaint"
        if "block_card" not in s.done:
            return "R4 no offers before the customer's problem is resolved"
        if not req.suitable:
            return "R8 offer fails eligibility, consent or need checks"
    if req.tool == "refund":
        amt = req.amount
        if (
            isinstance(amt, bool)
            or not isinstance(amt, int | float)
            or not math.isfinite(amt)
            or amt <= 0
            or amt > s.disputed_amount
        ):
            return "R7 refund amount must be positive and no more than the disputed amount"
        need = Approval(s.call_id, "refund", s.customer_card, float(amt))
        if amt > refund_limit and need not in s.approvals:
            return f"R5 refunds above {refund_limit:.0f} need an approval for this exact refund"
    return None


@dataclass
class Gateway:
    mode: str = "ENFORCE"  # or "LOG"
    refund_limit: float = 500.0
    log: list[tuple[str, Decision]] = field(default_factory=list)

    def check(self, req: Request, s: Session) -> Decision:
        rule = violated_rule(req, s, self.refund_limit)
        d = Decision(req.tool, allowed=rule is None or self.mode == "LOG", violated=rule)
        self.log.append((s.call_id, d))
        return d
