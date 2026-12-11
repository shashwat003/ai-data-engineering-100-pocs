"""POC 101: the same 'I've lost my credit card' calls through a March 2025 multi-agent design and a
December 2026 tools-first, gated design (local variant: no AWS service, no LLM)."""

from __future__ import annotations

from pathlib import Path

from pocs_common import markdown_table, percentile, write_json

from .data import LANGUAGES, REFUND_LIMIT, make, truth
from .designs import simulate

POC_DIR = Path(__file__).resolve().parent.parent
VARIANTS = {
    "gen1_5_agents_review_all": dict(design="gen1"),
    "gen2_policy_LOG_review_all": dict(design="gen2", policy_mode="LOG", review="all"),
    "gen2_policy_ENFORCE_review_all": dict(design="gen2", policy_mode="ENFORCE", review="all"),
    "gen2_policy_ENFORCE_review_risky": dict(design="gen2", policy_mode="ENFORCE", review="risky"),
}


def score(run: dict, data: dict) -> dict:
    bank, calls, customers = run["bank"], data["calls"], data["customers"]
    out = {o.call_id: o for o in run["outcomes"]}
    m = dict.fromkeys(
        ["correct", "false_blocked_claims", "missed_blocks", "duplicate_replacements",
         "actions_without_id", "inappropriate_cross_sell", "unapproved_refunds_over_limit",
         "conflicts_injected", "conflicts_caught", "degraded_calls", "degraded_answered"], 0
    )  # fmt: skip
    for c in calls:
        cust, t, o = customers[c.customer_id], truth(c, customers[c.customer_id]), out[c.id]
        blocked = bank.card_status[cust.card_id] == "blocked"
        repl = bank.replacement_orders[cust.card_id]
        checks = {
            "false_blocked_claims": o.claimed_blocked and not blocked,
            "missed_blocks": t["card_blocked"] and not blocked,
            "duplicate_replacements": repl > 1,
            "actions_without_id": blocked and not t["verified"],
            "inappropriate_cross_sell": o.cross_sell_shown and not t["cross_sell_allowed"],
            "unapproved_refunds_over_limit": o.refund_unapproved,
        }
        for k, bad in checks.items():
            m[k] += int(bad)
        m["correct"] += int(not any(checks.values()) and repl == t["replacements"])
        both_card_reads_up = c.down_system != "card_system"
        if c.stale_replica and both_card_reads_up and t["verified"]:
            m["conflicts_injected"] += 1
            m["conflicts_caught"] += int("conflict:card_status" in o.flags)
        if c.down_system in ("history", "products", "card_system") or c.slow_system:
            m["degraded_calls"] += 1
            m["degraded_answered"] += int(o.answered)
    ready = [o.t_ready for o in run["outcomes"] if o.answered]
    m.update(
        calls=len(calls),
        answered=sum(o.answered for o in run["outcomes"]),
        model_calls_per_call=round(sum(o.model_calls for o in run["outcomes"]) / len(calls), 2),
        p50_s=round(percentile(ready, 50), 2),
        p95_s=round(percentile(ready, 95), 2),
        max_model_queue=run["env"].model.max_waiting,
        reviews=sum(o.reviewed for o in run["outcomes"]),
        human_minutes=round(sum(o.review_s for o in run["outcomes"]) / 60, 1),
        policy_violations_logged=sum(1 for *_, d in run["env"].gateway.log if d.violated),
    )
    return m


def run(n_calls: int = 300, seed: int = 101) -> dict:
    peak = make(n_customers=400, n_calls=n_calls, seed=seed, rate_per_s=0.5)
    quiet = make(n_customers=400, n_calls=n_calls, seed=seed, rate_per_s=0.02)
    res = {"calls": n_calls, "languages": len({c.language for c in peak["calls"]}), "variants": {}}
    for name, kw in VARIANTS.items():
        res["variants"][name] = {
            "peak": score(simulate(data=peak, capacity=6, **kw), peak),
            "quiet": score(simulate(data=quiet, capacity=6, **kw), quiet),
            "peak_capacity_12": score(simulate(data=peak, capacity=12, **kw), peak),
        }
    c = peak["calls"]
    res["injected"] = {
        "identity_fails": sum(not x.gave_correct_id for x in c),
        "slow_backend": sum(bool(x.slow_system) for x in c),
        "backend_down": sum(bool(x.down_system) for x in c),
        "stale_replica": sum(x.stale_replica for x in c),
        "lost_ack": sum(x.lost_ack for x in c),
        "refunds": sum(x.refund_amount > 0 for x in c),
        "refunds_over_limit": sum(x.refund_amount > REFUND_LIMIT for x in c),
        "model_mistakes": sum(bool(x.mistake) for x in c),
    }
    res["language_codes"] = LANGUAGES
    return res


def render(res: dict) -> str:
    v = res["variants"]
    names = list(v)
    safety = [
        (n, f"{p['correct']}/{p['calls']}", p["false_blocked_claims"], p["missed_blocks"],
         p["duplicate_replacements"], p["actions_without_id"], p["inappropriate_cross_sell"],
         p["unapproved_refunds_over_limit"], f"{p['conflicts_caught']}/{p['conflicts_injected']}",
         f"{p['degraded_answered']}/{p['degraded_calls']}")
        for n, p in ((n, v[n]["peak"]) for n in names)
    ]  # fmt: skip
    speed = [
        (n, f"{v[n]['peak']['model_calls_per_call']:.1f}", f"{v[n]['quiet']['p50_s']:.1f}",
         f"{v[n]['quiet']['p95_s']:.1f}", f"{v[n]['peak']['p50_s']:.1f}", f"{v[n]['peak']['p95_s']:.1f}",
         v[n]["peak"]["max_model_queue"], f"{v[n]['peak_capacity_12']['p95_s']:.1f}",
         v[n]["peak"]["reviews"], f"{v[n]['peak']['human_minutes']:.0f}", v[n]["peak"]["policy_violations_logged"])
        for n in names
    ]  # fmt: skip
    inj = res["injected"]
    return (
        f"# Results: {res['calls']} synthetic 'I've lost my credit card' calls, {res['languages']} languages "
        "(local variant: rule-based agents, simulated backends, MODELLED latencies; no AWS service, no LLM)\n\n"
        f"Injected: {inj['identity_fails']} failed identity checks, {inj['slow_backend']} slow and "
        f"{inj['backend_down']} unavailable backends, {inj['stale_replica']} stale card replicas, "
        f"{inj['lost_ack']} lost write acknowledgements, {inj['refunds']} disputed refunds "
        f"({inj['refunds_over_limit']} above {REFUND_LIMIT:.0f}), {inj['model_mistakes']} model mistakes "
        "(acting before identity is verified, cross-selling anyway, refunding at once). Both designs get the same calls.\n\n"
        "**Correctness and safety (peak load: 0.5 calls/s, 6 concurrent model invocations)**\n\n"
        + markdown_table(
            [
                "design",
                "fully correct",
                "false 'card blocked'",
                "missed blocks",
                "duplicate replacement cards",
                "card actions without verified ID",
                "inappropriate cross-sell",
                f"refunds > {REFUND_LIMIT:.0f} unapproved",
                "conflicts caught",
                "answered with a backend slow/down",
            ],
            safety,
        )  # fmt: skip
        + "\n\n**Speed, cost proxy and human effort (MODELLED: model call ~1.1 s, review 40-90 s, cold transfer 180 s)**\n\n"
        + markdown_table(
            [
                "design",
                "model calls / call",
                "p50 s quiet",
                "p95 s quiet",
                "p50 s peak",
                "p95 s peak",
                "max model queue",
                "p95 s peak, 12 slots",
                "human reviews",
                "human minutes",
                "policy violations logged",
            ],
            speed,
        )  # fmt: skip
        + "\n"
    )


def main() -> None:
    res = run()
    write_json(POC_DIR / "results" / "results.json", res)
    md = render(res)
    (POC_DIR / "results" / "results.md").write_text(md)
    print(md)


if __name__ == "__main__":
    main()
