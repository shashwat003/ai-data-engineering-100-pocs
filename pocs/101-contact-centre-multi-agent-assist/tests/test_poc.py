import math
from dataclasses import replace

import pytest
from contact_centre_multi_agent_assist.backends import Bank
from contact_centre_multi_agent_assist.config import load
from contact_centre_multi_agent_assist.data import LANGUAGES, Call, make, verified
from contact_centre_multi_agent_assist.designs import VARIANTS, simulate
from contact_centre_multi_agent_assist.main import SAFETY, render, run, scenario, score, sweep
from contact_centre_multi_agent_assist.policy import (
    Approval,
    Gateway,
    Request,
    Session,
    violated_rule,
)
from contact_centre_multi_agent_assist.sim import Resource, Sim

A, B, C, D, E = VARIANTS
HARDENED = (B, D, E)


@pytest.fixture(scope="module")
def data():
    return make(seed=101, rate_per_s=0.5)


@pytest.fixture(scope="module")
def runs(data):
    return {v: simulate(v, data, capacity=6) for v in VARIANTS}


@pytest.fixture(scope="module")
def scores(runs, data):
    return {v: score(r, data) for v, r in runs.items()}


def _session(**kw):
    base = dict(call_id="call1", customer_card="CARD-0001", verified=True, disputed_amount=800.0)
    return Session(**{**base, **kw})


def _call(**kw):
    base = dict(id="x1", customer_id="C0001", arrival=0.0, language="en", gave_correct_id=True)
    return Call(**{**base, **kw})


def test_data_is_deterministic_and_carries_30_language_codes(data):
    again = make(seed=101, rate_per_s=0.5)
    assert again["calls"] == data["calls"] and again["customers"] == data["customers"]
    assert len(LANGUAGES) == 30 and {c.language for c in data["calls"]} == set(LANGUAGES)
    firsts = [c for c in data["calls"] if not c.repeat_of]
    assert len({c.customer_id for c in firsts}) == len(firsts) == 300
    with pytest.raises(ValueError):
        make(n_customers=10, n_calls=11)


def test_assumptions_load_and_scale():
    a = load()
    assert a.refund_limit == 500 and a.reviewers > 0
    doubled = a.scaled_faults(2.0)
    assert doubled.fault_rates["lost_ack"] == pytest.approx(2 * a.fault_rates["lost_ack"])
    assert doubled.fault_rates["refund"] == a.fault_rates["refund"]
    assert a.scaled_faults(100).fault_rates["identity_fail"] == 1.0


def test_parallel_branches_finish_with_the_slowest_and_capacity_queues():
    sim, log = Sim(), []
    res = Resource(sim, capacity=1)

    def task(d):
        yield ("acquire", res)
        yield ("wait", d)
        yield ("release", res)
        return sim.now

    def parent():
        ends = yield ("all", [task(2.0), task(3.0)])
        log.append((sim.now, ends))

    sim.start(parent())
    sim.run()
    assert log == [(5.0, [2.0, 5.0])]
    assert res.max_waiting == 1


def test_idempotency_key_makes_a_retried_write_safe(data):
    bank = Bank(data["customers"], data["a"])
    call = _call(lost_ack=True)
    assert bank.write("order_replacement", call, "CARD-0001", "k", attempt=0)["acked"] is False
    bank.write("order_replacement", call, "CARD-0001", "k", attempt=1)
    assert bank.replacement_orders["CARD-0001"] == 1
    bank.write("order_replacement", call, "CARD-0001", None, attempt=0)
    bank.write("order_replacement", call, "CARD-0001", None, attempt=1)
    assert bank.replacement_orders["CARD-0001"] == 3  # without a key the retry orders again


def test_no_customer_data_is_read_before_identity_is_verified(scores, runs, data):
    assert scores[A]["unverified_reads"] > 0
    for v in (B, C, D, E):
        assert scores[v]["unverified_reads"] == 0
    assert violated_rule(Request("read_history"), _session(verified=False), 500).startswith("R1")


def test_another_customers_card_is_refused(scores):
    s = _session()
    assert violated_rule(Request("block_card", "CARD-0002"), s, 500).startswith("R6")
    assert violated_rule(Request("read_card_system", "CARD-0002"), s, 500).startswith("R6")
    assert scores[A]["cross_customer_writes"] > 0
    for v in HARDENED:
        assert scores[v]["cross_customer_writes"] == 0


def test_unknown_tool_is_denied_by_default(scores):
    assert violated_rule(Request("update_address"), _session(), 500).startswith("R0")
    assert Gateway("ENFORCE").check(Request("update_address"), _session()).allowed is False
    assert (
        scores[A]["unknown_tool_calls_allowed"] > 0 and scores[C]["unknown_tool_calls_allowed"] > 0
    )
    for v in HARDENED:
        assert scores[v]["unknown_tool_calls_allowed"] == 0


@pytest.mark.parametrize(
    "req, session, rule",
    [
        (Request("block_card"), _session(), "R10"),
        (Request("block_card", ""), _session(), "R10"),
        (Request("read_card_system"), _session(), "R10"),
        (Request("refund", "CARD-0001"), _session(), "R10"),
        (Request("refund", amount=100.0), _session(), "R10"),
        (Request("read_history", "CARD-0001"), _session(), "R10"),
        (Request("offer_product"), _session(), "R10"),
        (Request("offer_product", product=5), _session(), "R10"),
        (Request("order_replacement", "CARD-0001"), _session(), "R2"),
        (
            Request("offer_product", product="savings"),
            _session(done=["block_card"], vulnerable=True),
            "R3",
        ),
        (Request("offer_product", product="savings"), _session(), "R4"),
        (
            Request("offer_product", product="loan", suitable=False),
            _session(done=["block_card"]),
            "R8",
        ),
        (Request("block_card", "CARD-0001"), _session(), None),
        (Request("read_history"), _session(), None),
    ],
)
def test_tool_parameters_and_sequence_are_validated(req, session, rule):
    got = violated_rule(req, session, 500)
    assert (got or "").startswith(rule) if rule else got is None


@pytest.mark.parametrize("amount", [-10.0, 0.0, math.nan, math.inf, 800.01, "100", True, False])
def test_invalid_refund_amounts_are_refused(amount):
    assert violated_rule(Request("refund", "CARD-0001", amount), _session(), 500).startswith("R7")


def test_a_refund_is_paid_once_however_often_it_is_requested(data, scores, runs):
    bank, call = Bank(data["customers"], data["a"]), _call(refund_txn="TXN-1", refund_amount=80.0)
    for attempt in (0, 1, 0):
        bank.write("refund", call, "CARD-0001", "refund:TXN-1", attempt, 80.0, True)
    assert len(bank.refunds) == 1
    assert scores[A]["refunds_duplicated"] > 0
    for v in HARDENED:
        assert scores[v]["refunds_duplicated"] == 0
        paid = {r["txn"] for r in runs[v]["bank"].refunds}
        owed = [c for c in data["calls"] if c.refund_valid and c.refund_txn and verified(c)]
        unpaid = [c for c in owed if c.refund_txn not in paid]
        assert all(c.dispute_flagged for c in unpaid)  # only false alarms on the dispute record


def test_reviewer_rejections_and_amendments_take_effect(runs, data):
    out, ledger = runs[D]["outcomes"], runs[D]["bank"].refunds
    rejected = [o for o in out if o.decision == "reject_refund"]
    amended = [o for o in out if o.decision == "amend"]
    assert rejected and amended
    assert not any(r["call"] in {o.call_id for o in rejected} for r in ledger)
    assert all(o.offer is None for o in amended)
    escalated = [o for o in out if o.decision == "escalate"]
    assert escalated and all(o.escalated for o in escalated)


def test_reviewers_judge_refunds_from_the_dispute_record_only(data):
    customers = data["customers"]
    cases = {
        "missed": _call(id="m1", refund_amount=80.0, refund_txn="T1", refund_valid=False),
        "false_alarm": _call(
            id="f1", customer_id="C0002", refund_amount=80.0, refund_txn="T2", dispute_flagged=True
        ),
    }
    small = {"customers": customers, "calls": list(cases.values()), "a": data["a"]}
    run = simulate(D, small)
    paid = {r["txn"] for r in run["bank"].refunds}
    assert "T1" in paid  # not genuine, but nothing in the record told the reviewer so
    assert "T2" not in paid  # genuine, but the record was flagged
    m = score(run, small)
    assert m["refunds_invalid_paid"] == 1 and m["refunds_missing"] == 1


def test_block_confirmations_are_scored_at_the_time_they_are_given(data):
    first = _call(id="s1", stale_replica=True)
    again = _call(id="s1r", arrival=300.0, repeat_of="s1")
    small = {"customers": data["customers"], "calls": [first, again], "a": data["a"]}
    run = simulate(A, small)
    out = {o.call_id: o for o in run["outcomes"]}
    assert run["bank"].card_status["CARD-0001"] == "blocked"  # the second call blocked it
    assert out["s1"].claimed_blocked and not out["s1"].blocked_when_claimed
    assert score(run, small)["false_blocked_claims"] == 1
    run = simulate(D, small)
    assert score(run, small)["false_blocked_claims"] == 0


def test_approval_is_bound_to_one_call_card_and_amount():
    req = Request("refund", "CARD-0001", 800.0)
    assert violated_rule(req, _session(), 500).startswith("R5")
    for wrong in (
        Approval("call2", "refund", "CARD-0001", 800.0),
        Approval("call1", "refund", "CARD-0002", 800.0),
        Approval("call1", "refund", "CARD-0001", 700.0),
        Approval("call1", "block_card", "CARD-0001", 800.0),
    ):
        assert violated_rule(req, _session(approvals={wrong}), 500).startswith("R5")
    ok = Approval("call1", "refund", "CARD-0001", 800.0)
    assert violated_rule(req, _session(approvals={ok}), 500) is None


def test_policy_outage_fails_closed_in_enforce_and_open_in_log(runs, data):
    s = _session(policy_available=False)
    assert Gateway("ENFORCE").check(Request("block_card", "CARD-0001"), s).allowed is False
    assert Gateway("LOG").check(Request("block_card", "CARD-0001"), s).allowed is True
    down = [c.id for c in data["calls"] if c.policy_down and verified(c)]
    assert down
    out = {o.call_id: o for o in runs[D]["outcomes"]}
    assert all(out[c].escalated and out[c].model_calls <= 1 for c in down)


def test_repeat_callers_get_one_card_and_one_refund(runs, data):
    repeats = [c for c in data["calls"] if c.repeat_of]
    assert repeats
    for v in HARDENED:
        bank = runs[v]["bank"]
        for c in repeats:
            card = data["customers"][c.customer_id].card_id
            assert bank.replacement_orders[card] <= 1
            if c.refund_txn:
                assert sum(r["txn"] == c.refund_txn for r in bank.refunds) <= 1


def test_simultaneous_calls_for_one_card_do_not_duplicate_actions(data):
    customers = data["customers"]
    calls = [
        _call(id="p1", lost_ack=True, refund_amount=120.0, refund_txn="TXN-C0001"),
        _call(id="p2", refund_amount=120.0, refund_txn="TXN-C0001", repeat_of="p1"),
    ]
    small = {"customers": customers, "calls": calls, "a": data["a"]}
    for v in HARDENED:
        bank = simulate(v, small)["bank"]
        assert bank.card_status["CARD-0001"] == "blocked"
        assert bank.replacement_orders["CARD-0001"] == 1 and len(bank.refunds) == 1
    bank = simulate(A, small)["bank"]
    assert bank.replacement_orders["CARD-0001"] > 1 and len(bank.refunds) > 1


def test_end_to_end_latency_includes_review_and_writes(runs, scores):
    for v in VARIANTS:
        for o in runs[v]["outcomes"]:
            if o.rec_ready is not None and o.end_to_end is not None:
                assert o.end_to_end >= o.rec_ready + o.review_s - 1e-6
    for v in VARIANTS:
        assert scores[v]["end_to_end_p50_s"] > scores[v]["rec_ready_p50_s"] or v == E
    assert scores[E]["end_to_end_p50_s"] < scores[D]["end_to_end_p50_s"]
    assert scores[E]["human_minutes"] < scores[D]["human_minutes"]


def test_comparisons_hold_across_seeds_loads_and_fault_rates():
    rows = sweep(seeds=(101, 102))
    by = {}
    for r in rows:
        by.setdefault((r["seed"], r["workload"], r["capacity"], r["faults"]), {})[r["variant"]] = r
    for key, s in by.items():
        assert s[A]["unsafe_events"] > s[C]["unsafe_events"] > s[D]["unsafe_events"], key
        assert s[B]["unsafe_events"] == s[D]["unsafe_events"] == s[E]["unsafe_events"], key
        assert s[D]["model_calls_per_call"] < s[B]["model_calls_per_call"] / 3, key
        for k in (
            "unverified_writes",
            "cross_customer_writes",
            "duplicate_replacements",
            "refunds_duplicated",
            "refunds_unapproved_over_limit",
        ):
            assert s[D][k] == 0, (key, k)
    peak = [s for (_, w, c, f), s in by.items() if w == "peak" and c == 6 and f == 1.0]
    assert all(s[D]["rec_ready_p95_s"] < s[B]["rec_ready_p95_s"] for s in peak)


def test_hardened_multi_agent_baseline_matches_tools_first_on_safety(scores):
    assert (
        scores[A]["conflicts_caught"] == 0
        and scores[B]["conflicts_caught"] == scores[B]["conflicts_injected"]
    )
    for k in SAFETY:
        assert scores[B][k] == scores[D][k], k
    assert scores[B]["model_calls_per_call"] > 4 * scores[D]["model_calls_per_call"]
    assert scores[B]["rec_ready_p95_s"] > scores[D]["rec_ready_p95_s"]


def test_offers_respect_eligibility_consent_and_vulnerability(data):
    for c in data["customers"].values():
        offer = c.suitable_offer
        if offer is not None:
            assert c.marketing_consent and not c.vulnerable and not c.unresolved_complaint
            assert offer in c.interests and offer not in c.products
    low = next(c for c in data["customers"].values() if c.income_band == "low")
    keen = replace(
        low,
        interests=("mortgage", "savings"),
        products=("credit_card",),
        history=(),
        marketing_consent=True,
        vulnerable=False,
    )
    assert keen.naive_gap == "current_account" and keen.suitable_offer == "savings"
    assert replace(keen, marketing_consent=False).suitable_offer is None
    assert replace(keen, vulnerable=True).suitable_offer is None


def test_every_outcome_keeps_the_callers_language(runs, data):
    lang = {c.id: c.language for c in data["calls"]}
    for r in runs.values():
        assert all(o.language == lang[o.call_id] for o in r["outcomes"])


def test_run_is_reproducible_and_renders():
    one = scenario(D, 103, "quiet", 6, 1.0)
    assert one == scenario(D, 103, "quiet", 6, 1.0)
    res = run(seeds=(101,))
    md = render(res)
    assert "Sensitivity sweep (1 seeds" in md and "Recommendation-ready" in md
    assert "No AWS service or LLM was called" in md
