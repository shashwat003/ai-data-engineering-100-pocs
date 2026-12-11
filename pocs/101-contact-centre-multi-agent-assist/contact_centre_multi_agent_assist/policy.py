"""Tool gateway with a policy engine in front of every banking action (a stand-in for AgentCore Gateway + Policy).

Rules are checked against the session so far, so a rule can depend on what already happened
(the 'sequence' idea behind Dogwood-style policies). In LOG mode a violation is recorded but allowed;
in ENFORCE mode it is blocked. Only ENFORCE stops anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .data import REFUND_LIMIT

CARD_ACTIONS = {"block_card", "order_replacement", "refund", "cross_sell"}


@dataclass(frozen=True)
class Decision:
    action: str
    allowed: bool
    violated: str | None


@dataclass
class Session:
    verified: bool
    vulnerable: bool = False
    unresolved_complaint: bool = False
    human_approved: bool = False
    done: list[str] = field(default_factory=list)  # successful actions so far, in order


def violated_rule(action: str, s: Session, amount: float = 0.0) -> str | None:
    if action in CARD_ACTIONS and not s.verified:
        return "R1 identity must be verified before any card or account action"
    if action == "order_replacement" and "block_card" not in s.done:
        return "R2 a replacement may only follow a successful block"
    if action == "cross_sell":
        if s.vulnerable or s.unresolved_complaint:
            return "R3 no cross-sell for vulnerable customers or with an open complaint"
        if "block_card" not in s.done:
            return "R4 no cross-sell before the customer's problem is resolved"
    if action == "refund" and amount > REFUND_LIMIT and not s.human_approved:
        return f"R5 refunds above {REFUND_LIMIT:.0f} need human approval"
    return None


@dataclass
class Gateway:
    mode: str = "ENFORCE"  # or "LOG"
    log: list[tuple[str, str, Decision]] = field(default_factory=list)

    def check(self, call_id: str, action: str, s: Session, amount: float = 0.0) -> Decision:
        rule = violated_rule(action, s, amount)
        d = Decision(action, allowed=rule is None or self.mode == "LOG", violated=rule)
        self.log.append((call_id, action, d))
        return d
