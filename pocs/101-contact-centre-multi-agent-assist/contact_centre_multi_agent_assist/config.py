"""Load simulation assumptions from configs/assumptions.json."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent.parent / "configs" / "assumptions.json"


@dataclass(frozen=True)
class Assumptions:
    read_median_s: dict[str, float]
    write_median_s: float
    read_sigma: float
    slow_backend_s: float
    model_call_median_s: float
    model_call_sigma: float
    tool_timeout_s: float
    review_s: dict[str, float]
    reviewers: int
    reviewer_offer_check_rate: float  # chance a reviewer checks an offer against eligibility
    dispute_check: dict[str, float]  # chance the dispute record is flagged, by dispute type
    refund_limit: float
    fault_rates: dict[str, float] = field(default_factory=dict)

    def scaled_faults(self, factor: float) -> Assumptions:
        """Scale every injected fault rate (not the refund share) by `factor`, capped at 1."""
        keep = {"refund", "repeat_caller"}
        rates = {
            k: (v if k in keep or k.startswith("mistake_") else min(1.0, v * factor))
            for k, v in self.fault_rates.items()
        }
        return replace(self, fault_rates=rates)


def load(path: Path = CONFIG_PATH) -> Assumptions:
    raw = {k: v for k, v in json.loads(path.read_text()).items() if not k.startswith("_")}
    return Assumptions(**raw)
