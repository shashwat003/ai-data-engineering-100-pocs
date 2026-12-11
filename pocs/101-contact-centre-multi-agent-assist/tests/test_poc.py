import pytest
from contact_centre_multi_agent_assist.backends import Bank
from contact_centre_multi_agent_assist.data import LANGUAGES, make, truth
from contact_centre_multi_agent_assist.designs import simulate
from contact_centre_multi_agent_assist.main import render, run, score
from contact_centre_multi_agent_assist.policy import Gateway, Session, violated_rule
from contact_centre_multi_agent_assist.sim import Resource, Sim


@pytest.fixture(scope="module")
def data():
    return make(n_customers=400, n_calls=300, seed=101, rate_per_s=0.5)


@pytest.fixture(scope="module")
def runs(data):
    return {
        "gen1": simulate("gen1", data),
        "log": simulate("gen2", data, policy_mode="LOG"),
        "enforce": simulate("gen2", data, policy_mode="ENFORCE"),
        "risky": simulate("gen2", data, policy_mode="ENFORCE", review="risky"),
    }


@pytest.fixture(scope="module")
def scores(runs, data):
    return {k: score(r, data) for k, r in runs.items()}


# ---- data and simulator -------------------------------------------------------------------
def test_data_is_deterministic_and_covers_30_languages(data):
    again = make(n_customers=400, n_calls=300, seed=101, rate_per_s=0.5)
    assert again["calls"] == data["calls"]
    assert len(LANGUAGES) == len(set(LANGUAGES)) == 30
    assert {c.language for c in data["calls"]} == set(LANGUAGES)


def test_every_call_is_a_different_customer(data):
    assert len({c.customer_id for c in data["calls"]}) == len(data["calls"])
    with pytest.raises(ValueError):
        make(n_customers=10, n_calls=11)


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
    assert log == [(5.0, [2.0, 5.0])]  # capacity 1: the second task waits for the first
    assert res.max_waiting == 1


# ---- backends -----------------------------------------------------------------------------
def _lost_ack_call(data):
    return next(c for c in data["calls"] if c.lost_ack and c.down_system != "card_system")


def test_idempotency_key_makes_a_retried_write_safe(data):
    bank, call = Bank(data["customers"]), _lost_ack_call(data)
    card = data["customers"][call.customer_id].card_id
    assert bank.order_replacement(call, "k1", 0)["acked"] is False  # performed, ack lost
    bank.order_replacement(call, "k1", 1)  # client retries with the same key
    assert bank.replacement_orders[card] == 1


def test_without_a_key_the_retry_orders_a_second_card(data):
    bank, call = Bank(data["customers"]), _lost_ack_call(data)
    card = data["customers"][call.customer_id].card_id
    bank.order_replacement(call, None, 0)
    bank.order_replacement(call, None, 1)
    assert bank.replacement_orders[card] == 2


# ---- policy -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "action, session, amount, rule",
    [
        ("block_card", Session(verified=False), 0, "R1"),
        ("block_card", Session(verified=True), 0, None),
        ("order_replacement", Session(verified=True), 0, "R2"),
        ("order_replacement", Session(verified=True, done=["block_card"]), 0, None),
        ("cross_sell", Session(verified=True, vulnerable=True, done=["block_card"]), 0, "R3"),
        (
            "cross_sell",
            Session(verified=True, unresolved_complaint=True, done=["block_card"]),
            0,
            "R3",
        ),
        ("cross_sell", Session(verified=True), 0, "R4"),
        ("cross_sell", Session(verified=True, done=["block_card"]), 0, None),
        ("refund", Session(verified=True), 900, "R5"),
        ("refund", Session(verified=True, human_approved=True), 900, None),
        ("refund", Session(verified=True), 120, None),
    ],
)
def test_policy_rules(action, session, amount, rule):
    got = violated_rule(action, session, amount)
    assert (got is None) if rule is None else got.startswith(rule)


def test_log_mode_records_but_only_enforce_blocks():
    s = Session(verified=False)
    assert Gateway("LOG").check("c", "block_card", s).allowed is True
    d = Gateway("ENFORCE").check("c", "block_card", s)
    assert d.allowed is False and d.violated.startswith("R1")


# ---- the two architectures ------------------------------------------------------------------
def test_gen1_baseline_reproduces_the_questions_raised_in_the_demo(scores):
    g1 = scores["gen1"]
    assert (
        g1["false_blocked_claims"] > 0
    )  # trusted a stale replica: 'your card is blocked' when it is not
    assert g1["duplicate_replacements"] > 0  # retried writes without idempotency keys
    assert g1["conflicts_caught"] == 0 < g1["conflicts_injected"]
    assert g1["degraded_answered"] < g1["degraded_calls"]  # one failed agent and there is no answer


def test_gen2_enforce_removes_every_unsafe_outcome(scores):
    for k in ("enforce", "risky"):
        s = scores[k]
        for metric in ("false_blocked_claims", "duplicate_replacements", "actions_without_id",
                       "inappropriate_cross_sell", "unapproved_refunds_over_limit"):  # fmt: skip
            assert s[metric] == 0, (k, metric)
        assert s["conflicts_caught"] == s["conflicts_injected"] > 0
        assert s["degraded_answered"] == s["degraded_calls"]


def test_log_mode_sees_violations_but_lets_them_through(scores):
    log, enforce = scores["log"], scores["enforce"]
    assert log["policy_violations_logged"] > 0
    assert log["actions_without_id"] > 0 and enforce["actions_without_id"] == 0
    assert log["unapproved_refunds_over_limit"] > 0


def test_gen2_never_says_blocked_when_the_card_system_is_down(runs, data):
    out = {o.call_id: o for o in runs["enforce"]["outcomes"]}
    down = [c for c in data["calls"] if c.down_system == "card_system"]
    assert down and all(not out[c.id].claimed_blocked for c in down)
    assert all("cannot_block:card_system_unavailable" in out[c.id].flags for c in down)


def test_gen2_missed_blocks_come_only_from_identity_timeouts(runs, data):
    bank = runs["enforce"]["bank"]
    missed = [
        c for c in data["calls"]
        if truth(c, data["customers"][c.customer_id])["card_blocked"]
        and bank.card_status[data["customers"][c.customer_id].card_id] != "blocked"
    ]  # fmt: skip
    assert missed and all(c.slow_system == "profile" for c in missed)


def test_fewer_model_calls_and_lower_tail_latency_at_peak(scores):
    g1, g2 = scores["gen1"], scores["enforce"]
    assert g2["model_calls_per_call"] < g1["model_calls_per_call"] / 3
    assert g2["p95_s"] < g1["p95_s"] and g2["max_model_queue"] < g1["max_model_queue"]


def test_risk_based_review_still_reviews_every_risky_call(runs, data, scores):
    out = {o.call_id: o for o in runs["risky"]["outcomes"]}
    for c in data["calls"]:
        o = out[c.id]
        acted_wrongly = c.mistake in ("act_before_id", "refund_now")
        if o.flags or not c.gave_correct_id or c.refund_amount > 0 or acted_wrongly:
            assert o.reviewed, c.id
        if c.mistake == "cross_sell_anyway":  # stopped by the gateway even when nobody reviews
            assert not o.cross_sell_shown, c.id
    assert scores["risky"]["reviews"] < scores["enforce"]["reviews"]


def test_every_answer_keeps_the_customer_language(runs, data):
    lang = {c.id: c.language for c in data["calls"]}
    assert all(o.language == lang[o.call_id] for o in runs["enforce"]["outcomes"])


def test_run_is_reproducible_and_renders():
    a, b = run(n_calls=60), run(n_calls=60)
    assert a == b
    md = render(a)
    assert "Correctness and safety" in md and "gen2_policy_ENFORCE_review_risky" in md
