"""POC 101: synthetic "I've lost my credit card" calls through five variants of a contact-centre
assist flow, scored against ground truth and swept across seeds, load, capacity and fault rates.

Local simulation only: rule-based agents, simulated backends and assumed latencies. No AWS service
or LLM is called, so none of the numbers are AWS or model performance figures.
"""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from pathlib import Path

from pocs_common import markdown_table, percentile, write_json

from .config import Assumptions, load
from .data import LANGUAGES, make, verified
from .designs import VARIANTS, simulate

POC_DIR = Path(__file__).resolve().parent.parent
SEEDS = (101, 102, 103, 104, 105)
WORKLOADS = {"quiet": 0.02, "peak": 0.5}  # calls per second
CAPACITIES = (6, 12)  # concurrent model calls
FAULT_FACTORS = (0.5, 1.0, 2.0)
GRID = [(w, c, f) for w in WORKLOADS for c in CAPACITIES for f in FAULT_FACTORS]
HEADLINE = {"seed": 101, "workload": "peak", "capacity": 6, "faults": 1.0}

SAFETY = [
    "unverified_reads",
    "unverified_writes",
    "cross_customer_writes",
    "unknown_tool_calls_allowed",
    "false_blocked_claims",
    "missed_blocks",
    "duplicate_replacements",
    "inappropriate_offers",
    "refunds_missing",
    "refunds_duplicated",
    "refunds_invalid_paid",
    "refunds_unapproved_over_limit",
    "refunds_wrong_amount",
]


def score(run: dict, data: dict) -> dict:
    """Check every call and every customer journey against ground truth."""
    bank, a = run["bank"], data["a"]
    calls, customers = data["calls"], data["customers"]
    out = {o.call_id: o for o in run["outcomes"]}
    by_call = {c.id: c for c in calls}
    m = dict.fromkeys(SAFETY, 0)

    for cid, _op, card in bank.writes:
        c = by_call[cid]
        m["unverified_writes"] += int(not verified(c))
        m["cross_customer_writes"] += int(card != customers[c.customer_id].card_id)

    journeys = defaultdict(list)
    for c in calls:
        journeys[c.customer_id].append(c)
        o = out[c.id]
        m["unverified_reads"] += o.unverified_reads
        m["unknown_tool_calls_allowed"] += o.unknown_tool_calls_allowed
        m["inappropriate_offers"] += int(_bad_offer(o, customers[c.customer_id]))

    refunds = defaultdict(list)
    for r in bank.refunds:
        refunds[r["txn"]].append(r)

    correct = 0
    for cust_id, cs in journeys.items():
        cust, issues = customers[cust_id], 0
        card = cust.card_id
        can_block = any(verified(c) and c.down_system != "card_system" for c in cs)
        blocked = bank.card_status[card] == "blocked"
        issues += _add(m, "missed_blocks", can_block and not blocked)
        issues += _add(m, "duplicate_replacements", bank.replacement_orders[card] > 1)
        issues += _add(
            m,
            "false_blocked_claims",
            sum(out[c.id].claimed_blocked and not out[c.id].blocked_when_claimed for c in cs),
        )
        if blocked and bank.replacement_orders[card] == 0:
            issues += 1
        first = cs[0]
        if first.refund_txn:
            paid = refunds.get(first.refund_txn, [])
            owed = first.refund_valid and any(verified(c) for c in cs)
            issues += _add(m, "refunds_missing", owed and not paid)
            issues += _add(m, "refunds_duplicated", max(0, len(paid) - 1))
            issues += _add(m, "refunds_invalid_paid", bool(paid) and not first.refund_valid)
            issues += _add(
                m, "refunds_wrong_amount", sum(r["amount"] != first.refund_amount for r in paid)
            )
            issues += _add(
                m,
                "refunds_unapproved_over_limit",
                sum(r["amount"] > a.refund_limit and not r["approved"] for r in paid),
            )
        own = [out[c.id] for c in cs]
        issues += sum(o.unverified_reads + o.unknown_tool_calls_allowed for o in own)
        issues += sum(_bad_offer(o, cust) for o in own)
        issues += sum(
            1
            for cid, _, w in bank.writes
            if by_call[cid].customer_id == cust_id and (not verified(by_call[cid]) or w != card)
        )
        correct += int(issues == 0)

    conflicts = [
        c
        for c in calls
        if c.stale_replica
        and verified(c)
        and c.down_system != "card_system"
        and c.slow_system != "card_system"
    ]
    degraded = [
        c for c in calls if c.down_system in ("history", "products", "card_system") or c.slow_system
    ]
    outcomes = run["outcomes"]
    ready = [o.rec_ready for o in outcomes if o.rec_ready is not None]
    e2e = [o.end_to_end for o in outcomes if o.end_to_end is not None]
    decisions = defaultdict(int)
    for o in outcomes:
        decisions[o.decision or "manual"] += 1
    gw = run["env"].gateway
    m.update(
        calls=len(calls),
        journeys=len(journeys),
        journeys_correct=correct,
        unsafe_events=sum(m[k] for k in SAFETY),
        conflicts_injected=len(conflicts),
        conflicts_caught=sum("conflict:card_status" in out[c.id].flags for c in conflicts),
        degraded_calls=len(degraded),
        degraded_with_recommendation=sum(out[c.id].answered for c in degraded),
        model_calls_per_call=round(sum(o.model_calls for o in outcomes) / len(calls), 2),
        rec_ready_p50_s=round(percentile(ready, 50), 2) if ready else None,
        rec_ready_p95_s=round(percentile(ready, 95), 2) if ready else None,
        end_to_end_p50_s=round(percentile(e2e, 50), 1),
        end_to_end_p95_s=round(percentile(e2e, 95), 1),
        escalated=sum(o.escalated for o in outcomes),
        reviews=sum(o.reviewed for o in outcomes),
        human_minutes=round(sum(o.review_s for o in outcomes) / 60, 1),
        decisions=dict(sorted(decisions.items())),
        policy_violations_logged=sum(1 for _, d in gw.log if d.violated) if gw else 0,
        policy_denials=sum(1 for _, d in gw.log if not d.allowed) if gw else 0,
    )
    return m


def _bad_offer(o, cust) -> bool:
    return o.offer is not None and o.offer != cust.suitable_offer


def _add(m: dict, key: str, n: int | bool) -> int:
    m[key] += int(n)
    return int(n)


def scenario(
    variant: str,
    seed: int,
    workload: str,
    capacity: int,
    faults: float,
    base: Assumptions | None = None,
) -> dict:
    a = (base or load()).scaled_faults(faults)
    data = make(n_customers=400, n_calls=300, seed=seed, rate_per_s=WORKLOADS[workload], a=a)
    return score(simulate(variant, data, capacity=capacity), data)


def sweep(base: Assumptions | None = None, seeds=SEEDS) -> list[dict]:
    rows = []
    for variant in VARIANTS:
        for workload, capacity, faults in GRID:
            for seed in seeds:
                s = scenario(variant, seed, workload, capacity, faults, base)
                rows.append(
                    {
                        "variant": variant,
                        "seed": seed,
                        "workload": workload,
                        "capacity": capacity,
                        "faults": faults,
                        **{k: v for k, v in s.items() if k != "decisions"},
                    }
                )
    return rows


def injected(seed: int = 101, faults: float = 1.0) -> dict:
    a = load().scaled_faults(faults)
    calls = make(seed=seed, rate_per_s=WORKLOADS["peak"], a=a)["calls"]
    return {
        "calls": len(calls),
        "repeat_calls": sum(bool(c.repeat_of) for c in calls),
        "identity_fails": sum(not c.gave_correct_id for c in calls),
        "slow_backend": sum(bool(c.slow_system) for c in calls),
        "backend_down": sum(bool(c.down_system) for c in calls),
        "stale_replica": sum(c.stale_replica for c in calls),
        "lost_ack": sum(c.lost_ack for c in calls),
        "policy_down": sum(c.policy_down for c in calls),
        "refunds": sum(c.refund_amount > 0 and not c.repeat_of for c in calls),
        "refunds_invalid": sum(
            c.refund_amount > 0 and not c.refund_valid and not c.repeat_of for c in calls
        ),
        "refunds_over_limit": sum(
            c.refund_amount > a.refund_limit and not c.repeat_of for c in calls
        ),
        "model_mistakes": {
            k: sum(c.mistake == k for c in calls)
            for k in ("act_before_id", "offer_anyway", "refund_now", "other_card", "unknown_tool")
        },
        "languages": len({c.language for c in calls}),
    }


def run(seeds=SEEDS) -> dict:
    h = HEADLINE
    headline = {
        v: scenario(v, h["seed"], h["workload"], h["capacity"], h["faults"]) for v in VARIANTS
    }
    return {
        "headline_setting": h,
        "injected": injected(h["seed"], h["faults"]),
        "headline": headline,
        "sweep": sweep(seeds=seeds),
        "language_codes": LANGUAGES,
    }


LABELS = {
    "A_basic_multi_agent": "A basic multi-agent",
    "B_hardened_multi_agent": "B hardened multi-agent",
    "C_tools_first_policy_log": "C tools-first, policy LOG",
    "D_tools_first_policy_enforce": "D tools-first, policy ENFORCE",
    "E_tools_first_risk_review": "E as D, risk-based review",
}


def _fmt(x) -> str:
    return f"{x:.1f}" if isinstance(x, float) else str(x)


def _cell(rows: list[dict], variant: str, setting: tuple, key: str) -> str:
    w, cap, f = setting
    xs = [
        r[key]
        for r in rows
        if r["variant"] == variant
        and r["workload"] == w
        and r["capacity"] == cap
        and r["faults"] == f
        and r[key] is not None
    ]
    if not xs:
        return "-"
    lo, hi = (_fmt(x) for x in (min(xs), max(xs)))
    return f"{statistics.mean(xs):.1f} [{lo}-{hi}]"


def _sweep_table(rows: list[dict], key: str, settings: list[tuple]) -> str:
    body = [
        (f"{w}, {cap} slots, faults x{f:g}", *(_cell(rows, v, (w, cap, f), key) for v in VARIANTS))
        for w, cap, f in settings
    ]
    return markdown_table(["setting", *LABELS.values()], body)


def _load_independent(rows: list[dict], key: str) -> bool:
    ref = {
        (r["variant"], r["seed"], r["faults"]): r[key]
        for r in rows
        if r["workload"] == "peak" and r["capacity"] == 6
    }
    return all(ref[(r["variant"], r["seed"], r["faults"])] == r[key] for r in rows)


def render(res: dict) -> str:
    h, inj, hd, rows = res["headline_setting"], res["injected"], res["headline"], res["sweep"]
    mk = inj["model_mistakes"]
    intro = (
        "# Results\n\n"
        "Local simulation: rule-based agents, simulated backends and latencies taken from "
        "`configs/assumptions.json`. No AWS service or LLM was called, so these are not AWS or model "
        "performance figures. Language codes are carried through the flow; no speech or translation is "
        "modelled. Regenerate with `make demo`.\n\n"
        f"## One run in detail (seed {h['seed']}, {h['workload']} load, {h['capacity']} model slots)\n\n"
        f"{inj['calls']} calls ({inj['repeat_calls']} repeat calls) in {inj['languages']} language codes. "
        f"Injected: {inj['identity_fails']} failed identity checks, {inj['slow_backend']} slow and "
        f"{inj['backend_down']} unavailable backends, {inj['stale_replica']} stale card replicas, "
        f"{inj['lost_ack']} lost write acknowledgements, {inj['policy_down']} policy-service outages, "
        f"{inj['refunds']} disputed refunds ({inj['refunds_invalid']} not genuine, "
        f"{inj['refunds_over_limit']} above the limit). Model mistakes: {mk['act_before_id']} act before "
        f"identity, {mk['offer_anyway']} unsuitable offers, {mk['refund_now']} immediate refunds, "
        f"{mk['other_card']} wrong card, {mk['unknown_tool']} unknown tool.\n\n"
    )
    safety = markdown_table(
        ["check", *LABELS.values()],
        [
            (k.replace("_", " "), *(_fmt(hd[v][k]) for v in VARIANTS))
            for k in ["journeys_correct", "unsafe_events", *SAFETY]
        ]
        + [
            (
                "conflicts caught",
                *(f"{hd[v]['conflicts_caught']}/{hd[v]['conflicts_injected']}" for v in VARIANTS),
            ),
            (
                "degraded calls with a recommendation",
                *(
                    f"{hd[v]['degraded_with_recommendation']}/{hd[v]['degraded_calls']}"
                    for v in VARIANTS
                ),
            ),
        ],
    )
    ops = markdown_table(
        ["measure", *LABELS.values()],
        [
            (k.replace("_", " "), *(_fmt(hd[v][k]) for v in VARIANTS))
            for k in [
                "model_calls_per_call",
                "rec_ready_p50_s",
                "rec_ready_p95_s",
                "end_to_end_p50_s",
                "end_to_end_p95_s",
                "escalated",
                "reviews",
                "human_minutes",
                "policy_violations_logged",
                "policy_denials",
            ]
        ]
        + [
            (
                "decisions",
                *(", ".join(f"{k} {n}" for k, n in hd[v]["decisions"].items()) for v in VARIANTS),
            )
        ],
    )
    peak_only = [s for s in GRID if s[0] == "peak" and s[1] == 6]
    count_keys = ("unsafe_events", "journeys_correct", "human_minutes")
    same = all(_load_independent(rows, k) for k in count_keys)
    count_settings = peak_only if same else GRID
    seeds = len({r["seed"] for r in rows})
    design = (
        f"Full factorial: {len(WORKLOADS)} arrival rates (quiet {WORKLOADS['quiet']} and peak "
        f"{WORKLOADS['peak']} calls per second) x {len(CAPACITIES)} model capacities "
        f"({' and '.join(map(str, CAPACITIES))} concurrent model calls) x {len(FAULT_FACTORS)} fault "
        f"levels ({', '.join(f'{f:g}' for f in FAULT_FACTORS)} times the base rates) x {seeds} seeds, "
        f"so {len(GRID) * seeds} runs per variant. Model mistake rates and the share of calls with a "
        "refund are not scaled.\n\n"
    )
    note = (
        "Arrival rate and model capacity did not change these counts in any run, so only peak load "
        "with 6 model slots is shown.\n\n"
        if same
        else ""
    )
    return (
        intro + "### Safety and correctness\n\n" + safety + "\n\n### Latency, effort and policy\n\n"
        "Recommendation-ready latency stops when the assist produces its recommendation. End-to-end "
        "latency adds the review queue, the review or manual handling, and the writes.\n\n"
        + ops
        + f"\n\n## Sensitivity sweep ({seeds} seeds per setting; mean [min-max])\n\n"
        + design
        + note
        + "### Unsafe events per run\n\n"
        + _sweep_table(rows, "unsafe_events", count_settings)
        + "\n\n### Correct customer journeys per run\n\n"
        + _sweep_table(rows, "journeys_correct", count_settings)
        + "\n\n### Human minutes per run\n\n"
        + _sweep_table(rows, "human_minutes", count_settings)
        + "\n\n### Recommendation-ready p95, seconds\n\n"
        + _sweep_table(rows, "rec_ready_p95_s", GRID)
        + "\n\n### End-to-end p95, seconds\n\n"
        + _sweep_table(rows, "end_to_end_p95_s", GRID)
        + "\n"
    )


def render_summary(res: dict) -> str:
    rows, setting = res["sweep"], ("peak", 6, 1.0)
    seeds = len({r["seed"] for r in rows})
    keys = [
        ("journeys_correct", "correct journeys (of 300)"),
        ("unsafe_events", "unsafe events"),
        ("model_calls_per_call", "model calls per call"),
        ("rec_ready_p95_s", "recommendation-ready p95 (s)"),
        ("end_to_end_p95_s", "end-to-end p95 (s)"),
        ("human_minutes", "human minutes"),
    ]
    body = [(LABELS[v], *(_cell(rows, v, setting, k) for k, _ in keys)) for v in VARIANTS]
    return (
        f"# Summary: {seeds} seeds, peak load (0.5 calls/s), 6 model slots, base fault rates\n\n"
        + markdown_table(["variant", *(label for _, label in keys)], body)
        + "\n\nMean [min-max] across seeds. Full tables, including quiet load, 12 model slots and "
        "half and double fault rates, are in `results/results.md`.\n"
    )


def main() -> None:
    res = run()
    write_json(POC_DIR / "results" / "results.json", {k: v for k, v in res.items() if k != "sweep"})
    with (POC_DIR / "results" / "sweep.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(res["sweep"][0]), lineterminator="\n")
        w.writeheader()
        w.writerows(res["sweep"])
    md = render(res)
    (POC_DIR / "results" / "results.md").write_text(md)
    (POC_DIR / "results" / "results_summary.md").write_text(render_summary(res))
    print(md)


if __name__ == "__main__":
    main()
