import json
from pathlib import Path

import polars as pl
import pytest

from arb_attribution.atomic import (
    _apply_round_trips,
    _named_part,
    amounts_close,
    classify,
    executor_net,
    executor_profit_token,
    forwarded_profit,
    is_closed_cycle,
    is_open_chain,
    is_strict_chain,
    link_sandwiches,
    native_net,
    negative_flow_ratio,
    order_legs,
    order_path,
    other_loss_ratio,
    outside_net,
    pool_flow,
    reversal_value,
    round_trips,
    split_path,
    third_party_recipient,
    uncovered_tokens,
)

W, A, B, C = "weth", "tka", "tkb", "tkc"
BOT, EOA, BUILDER, POOL1, POOL2, OTHER = "bot", "eoa", "builder", "p1", "p2", "x"


def test_strict_chain_triangle():
    e = [(W, A), (A, B), (B, W)]
    assert is_strict_chain(e) and is_closed_cycle(e)


def test_reversed_log_order_is_cycle_but_not_strict_chain():
    # nested flash swap: inner swap (A->W) logs before outer swap (W->A)
    e = [(A, W), (W, A)]
    assert is_closed_cycle(e)
    assert is_strict_chain(e)  # 2-cycles are a chain either way
    e3 = [(B, W), (A, B), (W, A)]  # logical W->A->B->W, logged inner-first
    assert is_closed_cycle(e3) and not is_strict_chain(e3)


def test_figure_eight_is_closed_cycle():
    e = [(W, A), (A, W), (W, B), (B, W)]
    assert is_closed_cycle(e) and is_strict_chain(e)  # every hop feeds the next
    shuffled = [(W, A), (W, B), (A, W), (B, W)]
    assert is_closed_cycle(shuffled) and not is_strict_chain(shuffled)


def test_two_disconnected_cycles_rejected():
    assert not is_closed_cycle([(W, A), (A, W), (B, C), (C, B)])


@pytest.mark.parametrize("edges", [
    [(W, A), (A, B)],            # open path
    [(W, A), (W, A)],            # same direction twice
    [(W, A)],                    # single swap
    [(W, W), (W, W)],            # degenerate self-swap
])
def test_not_cycles(edges):
    assert not is_closed_cycle(edges)


def test_open_chain():
    assert is_open_chain([(W, A), (A, B)])
    assert not is_open_chain([(W, A), (A, W)])
    assert not is_open_chain([(W, A), (B, W)])


def test_pool_flow():
    sw = [{"token_in": W, "token_out": A, "amount_in": 100, "amount_out": 50},
          {"token_in": A, "token_out": W, "amount_in": 50, "amount_out": 103}]
    assert pool_flow(sw) == {W: 3, A: 0}


def test_executor_net_ignores_internal_and_separates_builder_payment():
    transfers = [
        (W, BOT, POOL1, 100),        # bot pays pool 1
        (W, POOL2, BOT, 103),        # pool 2 pays bot
        (W, BOT, EOA, 2),            # bot forwards to its own EOA: internal, ignored
        (W, BOT, BUILDER, 1),        # bot pays builder in WETH: excluded, recorded
        (A, POOL1, BOT, 50),
        (A, BOT, POOL2, 50),
    ]
    net, to_builder = executor_net(transfers, {BOT, EOA}, BUILDER)
    assert net == {W: 3, A: 0}
    assert to_builder == {W: 1}


PRICE = {W: 1.0, A: 2.0, B: None, C: 1.0}


def test_classify_atomic_arb_picks_profit_token_by_pool_flow():
    label, start, loss = classify([A, W], A, {W: 10, A: 0}, {W: 10, A: 0}, PRICE)
    assert (label, start, loss) == ("atomic_arb", W, False)


def test_classify_dust_loss_tolerated_material_loss_flagged():
    assert classify([W, A], W, {W: 1, A: -1}, {W: 1000, A: -1}, PRICE)[0] == "atomic_arb"
    assert classify([W, A], W, {W: 1, A: -100}, {W: 1000, A: -100}, PRICE)[0] == (
        "cycle_other_token_loss"
    )


def test_classify_unpriced_negative_leg_is_flagged():
    assert classify([W, B], W, {W: 1, B: -1}, {W: 1000, B: -1}, PRICE)[0] == "cycle_other_token_loss"


def test_classify_near_miss_classes():
    assert classify([W, A], W, {W: 0}, {W: 5}, PRICE)[0] == "cycle_profit_elsewhere"
    assert classify([W, A], W, {W: 765}, {W: -3}, PRICE)[0] == "cycle_external_inflow"
    assert classify([W, A], W, {W: -5}, {W: -5}, PRICE)[0] == "cycle_loss"


def test_net_trade_is_other_token_loss_even_if_executor_kept_nothing():
    # pools paid out 5 A but took in 100 W net, and the executor paid that W: a purchase of A
    assert classify([W, A], W, {A: 0, W: -100}, {A: 5, W: -100}, PRICE)[0] == "cycle_other_token_loss"


def test_out_of_scope_leg_pass_through_is_not_a_loss():
    # route W -> A -> [A -> C on an unseen venue] -> C -> W. In-scope pool flows: A +200 (out to the
    # unseen venue), C -200 (came from it), W +7. The executor kept W; A and C only passed through.
    label, start, loss = classify(
        [W, A, C], W, {W: 7, A: 0, C: 0}, {W: 7, A: 100, C: -200}, PRICE
    )
    assert (label, start, loss) == ("atomic_arb", W, False)


def test_solver_net_trade_paid_from_elsewhere_is_loss():
    # a solver sells user WETH for USDC-like token C across two pools; WETH comes from users, so the
    # executor shows no WETH loss, but nothing offsets the negative WETH pool flow
    label, start, _ = classify([W, C], W, {C: 162, W: 0}, {C: 162, W: -109}, PRICE)
    assert (start, label) == (C, "cycle_other_token_loss")


def test_executor_inflow_does_not_inflate_profit_token_choice():
    # executor got a big unrelated WETH inflow but the pools paid out A: A is the profit token
    label, start, _ = classify([W, A], W, {W: 10**21, A: 5}, {W: 0, A: 5}, PRICE)
    assert (label, start) == ("atomic_arb", A)


def test_classify_no_prices_falls_back_to_first_token_in():
    label, start, _ = classify([B, "tkz"], B, {B: 7}, {B: 7}, {B: None, "tkz": None})
    assert (label, start) == ("atomic_arb", B)


def test_other_loss_ratio():
    assert other_loss_ratio([W, A], W, {W: 1000, A: -1}, PRICE) == 2 / 1000
    assert other_loss_ratio([W, A], W, {W: 1000, A: 0}, PRICE) == 0.0
    assert other_loss_ratio([W, B], W, {W: 1000, B: -1}, PRICE) == float("inf")
    # mirror pair through an unseen venue: A +100 (200 wei) offsets C -201 (201 wei): 1 wei unexplained
    assert other_loss_ratio([W, A, C], W, {W: 1000, A: 100, C: -201}, PRICE) == 1 / 1000


def test_negative_flow_ratio_before_netting():
    assert negative_flow_ratio([W, A, C], W, {W: 1000, A: 100, C: -201}, PRICE) == 201 / 1000
    assert negative_flow_ratio([W, A], W, {W: 1000, A: 0}, PRICE) == 0.0
    assert negative_flow_ratio([W, B], W, {W: 1000, B: -1}, PRICE) is None


WETH_ADDR = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"


def test_native_net_ignores_wrapping_payments_and_internal():
    native = [
        ("poolmanager", BOT, 105),   # V4 pays the bot native ETH
        (BOT, WETH_ADDR, 100),       # bot wraps: neutral
        (WETH_ADDR, BOT, 7),         # bot unwraps: neutral
        (BOT, BUILDER, 3),           # payment to the fee recipient: counted in split.py
        (EOA, BOT, 50),              # internal
        (BOT, OTHER, 1),             # real outflow
    ]
    assert native_net(native, {BOT, EOA}, BUILDER) == 104


PM = "0x000000000004444c5dc75cb358380d2e3de08a90"


def test_poolmanager_payment_to_builder_counts_as_executor_payment():
    # EIP-7702 EOA calls the PoolManager directly; the PoolManager takes 2 WETH straight to the
    # builder out of the EOA's credit, and 1 WETH to the EOA
    transfers = [
        (W, POOL1, EOA, 100),        # V3 leg pays the EOA
        (W, EOA, PM, 100),           # EOA settles with the PoolManager
        (W, PM, BUILDER, 2),         # take to the builder
        (W, PM, EOA, 1),             # take to the EOA
    ]
    net, to_builder = executor_net(transfers, {EOA}, BUILDER, frozenset({PM}))
    assert net == {W: 3} and to_builder == {W: 2}
    # without payers the builder payment is lost from the net
    assert executor_net(transfers, {EOA}, BUILDER)[0] == {W: 1}


def test_native_net_poolmanager_payment_added_back():
    native = [(PM, BUILDER, 5), (PM, BOT, 10), (BOT, PM, 8)]
    assert native_net(native, {BOT}, BUILDER, frozenset({PM})) == 7
    assert native_net(native, {BOT}, BUILDER) == 2


def cyc(h, idx, value, trades, bots=("bot",), block=1, arb=None):
    return {"tx_hash": h, "block_number": block, "tx_index": idx, "bots": set(bots), "value": value,
            "trades": set(trades), "is_arb": value > 0 if arb is None else arb}


OPEN = [(POOL1, W, A), (POOL2, A, W)]
CLOSE = [(POOL2, W, A), (POOL1, A, W)]


def test_sandwich_close_is_linked_to_its_losing_opening():
    # block 26,580,625: the bot loses 60.7975 ETH at index 210 and takes 60.7980 back at 213
    rows = [cyc("open", 210, -60.7975, OPEN), cyc("close", 213, 60.7980, CLOSE)]
    assert link_sandwiches(rows) == {"close": ["open"]}


@pytest.mark.parametrize("other", [
    cyc("o", 214, -60.0, OPEN),                    # loss comes after the arb
    cyc("o", 210, 1.0, OPEN),                      # earlier trade was itself profitable
    cyc("o", 210, -60.0, CLOSE),                   # same direction, not a reversal
    cyc("o", 210, -60.0, OPEN, bots=("other",)),   # somebody else's loss is what an arb feeds on
    cyc("o", 210, -60.0, OPEN, block=2),
])
def test_not_a_sandwich(other):
    assert "close" not in link_sandwiches([other, cyc("close", 213, 60.0, CLOSE)])


def test_profit_sent_to_third_address_needs_nobody_to_lose():
    transfers = [(W, BOT, POOL1, 100), (A, POOL1, BOT, 50), (A, BOT, POOL2, 50), (W, POOL2, BOT, 110),
                 (W, BOT, OTHER, 8), (W, BOT, BUILDER, 2)]
    out = outside_net(transfers, [], {POOL1, POOL2}, BUILDER)
    assert third_party_recipient(out, W, 10, PRICE) == OTHER
    # the same cycle, but a user paid 5 A for it
    paid = outside_net([*transfers, (A, "user", OTHER, 5)], [], {POOL1, POOL2}, BUILDER)
    assert third_party_recipient(paid, W, 10, PRICE) is None
    # an unpriced loss counts as material
    unpriced = outside_net([*transfers, (B, "user", OTHER, 1)], [], {POOL1, POOL2}, BUILDER)
    assert third_party_recipient(unpriced, W, 10, PRICE) is None


def test_executor_profit_token_is_chosen_by_value():
    assert executor_profit_token([A, W, B], {A: 1, W: 100, B: 10**9}, PRICE) == W
    assert executor_profit_token([W], {W: -1}, PRICE) is None


def test_paying_the_builder_from_own_weth_is_not_a_loss():
    # tx 0x8df3fa76: the profit address gains USDC and pays the builder a smaller amount in WETH
    assert third_party_recipient({OTHER: {A: 10, W: -8}}, A, 10, PRICE) == OTHER
    assert third_party_recipient({OTHER: {A: 10}, "user": {W: -8}}, A, 10, PRICE) is None


def test_opening_mixed_with_other_swaps_or_split_over_transactions():
    # the opening loses 60 W; its swaps may come from any of the bot's earlier transactions
    a, b = ("t1", POOL1, W, A, 61 * 10**18, 5), ("t2", POOL2, A, W, 5, 1 * 10**18)
    assert reversal_value(set(CLOSE), [a, b], PRICE) == pytest.approx(-60)
    # reversing only one leg is an ordinary trade, not an opening
    assert reversal_value(set(CLOSE), [a], PRICE) is None
    assert reversal_value(set(CLOSE), [], PRICE) is None


# ---- paths of the real transactions named in reports/milestone_3_etherscan.md
REAL = json.loads((Path(__file__).parent / "fixtures/paths_real.json").read_text())
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
USDT = "0xdac17f958d2ee523a2206206994597c13d831ec7"


def real_path(tx):
    """(cycles as closed token lists, pools per cycle) with every hop checked against its swap."""
    sw = [{**x, "amount_in": int(x["amount_in"]), "amount_out": int(x["amount_out"])} for x in REAL[tx]["swaps"]]
    cycles = order_path(sw, REAL[tx]["start_token"])
    assert sorted(i for c in cycles for i in c) == list(range(len(sw)))  # every swap exactly once
    for c in cycles:
        for i, j in zip(c, c[1:] + c[:1], strict=True):
            assert sw[i]["token_out"] == sw[j]["token_in"]
    return [[sw[i]["token_in"] for i in c] + [sw[c[0]]["token_in"]] for c in cycles], sw


def test_path_of_nested_swaps_follows_the_tokens():
    (path,), _ = real_path("0x06bae885")  # WETH-GROVE-USDC-WETH, was listed USDC-GROVE-WETH-GROVE
    grove = path[1]
    assert path == [WETH_ADDR, grove, USDC, WETH_ADDR] and grove not in (USDC, WETH_ADDR)
    (path,), _ = real_path("0x7342ca55")
    assert path == [WETH_ADDR, USDT, USDC, WETH_ADDR]


def test_two_cycles_are_not_joined():
    paths, _ = real_path("0xe78b9444")
    assert paths == [[WETH_ADDR, USDT, USDC, WETH_ADDR], [WETH_ADDR, USDC, WETH_ADDR]]


def test_log_order_is_kept_when_it_is_a_chain():
    (path,), sw = real_path("0xabffa333")
    assert path[:-1] == [x["token_in"] for x in sw]


@pytest.mark.parametrize("tx,gone,back", [("0x8e0a5df3", USDT, USDC), ("0xa8388ab9", USDC, USDT)])
def test_missing_leg_is_shown(tx, gone, back):
    _, sw = real_path(tx)
    price = {WETH_ADDR: 1.0, USDC: 6.8e8, USDT: 6.8e8}
    assert uncovered_tokens(list(price), WETH_ADDR, pool_flow(sw), price) == ([gone], [back])


def test_long_route_with_missing_legs_still_walks():
    paths, _ = real_path("0x133939f9")
    assert all(p[0] == p[-1] for p in paths)


def test_complete_path_has_no_missing_leg():
    _, sw = real_path("0xe78b9444")
    price = {WETH_ADDR: 1.0, USDC: 6.8e8, USDT: 6.8e8}
    assert uncovered_tokens(list(price), WETH_ADDR, pool_flow(sw), price) == ([], [])


def test_split_path():
    assert split_path([W, A, W, B, C, B], [2, 2]) == [[W, A, W], [B, C, B]]


def test_profit_passed_on_is_counted():
    # tx 0x807046ec: the pools paid 440500989185013 wei; 376760496049941 went to the builder and the
    # rest to an address that only received. The contract itself kept nothing.
    paid, passed = 376760496049941, 63740493135072
    transfers = [(WETH_ADDR, POOL1, BOT, paid + passed)]
    native = [(WETH_ADDR, BOT, paid + passed), (BOT, BUILDER, paid), (BOT, OTHER, passed)]
    out = outside_net(transfers, native, {POOL1}, BUILDER)
    assert forwarded_profit(transfers, native, {BOT, EOA}, out, WETH_ADDR) == passed
    kept = executor_net(transfers, {BOT, EOA}, BUILDER)[0][WETH_ADDR] + native_net(native, {BOT, EOA}, BUILDER)
    assert kept + passed == pool_flow(real_path("0x807046ec")[1])[WETH_ADDR] == 440500989185013


def test_payment_for_a_trade_is_not_profit_passed_on():
    # an uncovered venue takes W and gives A: it is a counterparty
    transfers = [(W, BOT, OTHER, 5), (A, OTHER, BOT, 3)]
    out = outside_net(transfers, [], set(), BUILDER)
    assert forwarded_profit(transfers, [], {BOT}, out, W) == 0


# ---- split routes and fork pools: transactions named by the Etherscan session, real swaps
SPLIT = json.loads((Path(__file__).parent / "fixtures/split_routes_real.json").read_text())


def split_swaps(tx):
    return [{**x, "amount_in": int(x["amount_in"]), "amount_out": int(x["amount_out"])} for x in SPLIT[tx]["swaps"]]


@pytest.mark.parametrize("tx,wei", [
    ("0xd05a2f06", 547240745392817191),  # read on Etherscan
    ("0x73be5376", 819653641543161891),  # read on Etherscan
    ("0x557c20df", 22873624687251),
    ("0x1a3fce53", 25246352992318),
    ("0x51453509", 227934100310274),  # one leg in 0x728fd0a9, whose tokens are inferred
    ("0x3a7d393e", 2502625758296331000),
])
def test_known_arbs_close_by_amount(tx, wei):
    sw = split_swaps(tx)
    flow = {t: v for t, v in pool_flow(sw).items() if v}
    assert amounts_close(sw) == "gain"
    assert flow.pop(WETH_ADDR) == pytest.approx(wei, rel=1e-9)
    assert not flow or min(flow.values()) > 0


def test_split_route_is_missed_by_the_count_test():
    sw = split_swaps("0x73be5376")
    assert not is_closed_cycle([(x["token_in"], x["token_out"]) for x in sw])


def test_profit_in_two_tokens():
    # 3.18 WETH and about 245 USDT: gross profit counts the start token only
    flow = pool_flow(split_swaps("0x73cda7f2"))
    assert flow[WETH_ADDR] > 3 * 10**18 and flow[USDT] > 200 * 10**6


def test_sandwich_half_that_nearly_closes_is_rejected():
    # 0xf9bacdda: pools paid 61.38 WETH and took in 0.006 ETH worth of USDT; the same bot lost 61.38 WETH
    # in the same pools two transactions earlier. A 1% tolerance would call it the largest arb.
    assert amounts_close(split_swaps("0xf9bacdda")) is None


def swap(a, b, x, y, pool=POOL1, venue="uniswap_v2"):
    return {"token_in": a, "token_out": b, "amount_in": x, "amount_out": y, "pool": pool, "venue": venue}


def test_amounts_close():
    assert amounts_close([swap(W, A, 5, 50), swap(W, A, 5, 40), swap(A, W, 90, 11)]) == "gain"
    assert amounts_close([swap(W, A, 5, 50), swap(W, A, 5, 40), swap(A, W, 90, 9)]) == "loss"
    assert amounts_close([swap(W, A, 5, 50), swap(A, W, 51, 9)]) is None  # one unit of A lost
    assert amounts_close([swap(W, A, 5, 50), swap(A, W, 50, 5)]) is None  # nothing gained
    assert amounts_close([swap(W, A, 5, 50), swap(W, A, 5, 40)]) is None  # a plain split trade


def test_legs_of_a_split_route_are_listed_from_the_start_token():
    sw = [swap(B, W, 9, 11), swap(A, B, 90, 9), swap(W, A, 5, 50), swap(W, A, 5, 40)]
    assert order_legs(sw, W) == [2, 3, 1, 0]
    assert sorted(order_legs([swap(W, A, 1, 1), swap(B, C, 1, 1)], W)) == [0, 1]  # unreachable leg kept


def as_row(swaps):
    return {"tx_hash": "h", **{k: [x[k] for x in swaps] for k in swaps[0]}}


def test_named_part():
    base = [swap(W, A, 10, 90), swap(A, W, 90, 11, POOL2)]
    fork = swap(W, B, 7, 7, "p3", "fork_12345678")
    part = _named_part(as_row([base[0], fork, base[1]]))
    assert part["pool"] == [POOL1, POOL2] and part["route"] == "walk"
    assert _named_part(as_row(base)) is None  # nothing to leave out
    assert _named_part(as_row([base[0], {**base[1], "venue": "fork_12345678"}])) is None  # needs the fork


def _trades(*rows):
    """(tx, token_in, amount_in, token_out, amount_out); the tx number is also its index."""
    return [{"tx_hash": f"tx{i}", "tx_index": i, "token_in": a, "amount_in": x, "token_out": b, "amount_out": y}
            for i, a, x, b, y in rows]


def _gain(trades, tx, arbs=()):
    return sum(t["gain"] for t in round_trips(trades, set(arbs)) if t["tx_hash"] == tx)


def test_round_trip_in_one_pool():
    # bought 100 X for 50 Y, sold 60 of them back for 33 Y: they had cost 30
    assert _gain(_trades((1, "Y", 50, "X", 100), (3, "X", 60, "Y", 33)), "tx3") == pytest.approx(3)
    # only the 100 bought earlier count
    assert _gain(_trades((1, "Y", 50, "X", 100), (3, "X", 200, "Y", 110)), "tx3") == pytest.approx(5)
    assert _gain(_trades((1, "Y", 50, "X", 100), (3, "X", 60, "Y", 27)), "tx3") == pytest.approx(-3)
    # the same direction again, or both swaps in one transaction, is no round trip
    assert round_trips(_trades((1, "Y", 50, "X", 100), (3, "Y", 50, "X", 90)), set()) == []
    assert round_trips(_trades((1, "Y", 50, "X", 100), (1, "X", 100, "Y", 55)), set()) == []


def test_position_is_given_back_only_once():
    open_, close = (1, "Y", 50, "X", 100), (3, "X", 100, "Y", 55)
    t = _trades(open_, close, (5, "X", 40, "Y", 30))
    assert _gain(t, "tx3") == pytest.approx(5)
    assert _gain(t, "tx5") == 0  # nothing left of the opening
    t = _trades(open_, (3, "X", 70, "Y", 40), (5, "X", 40, "Y", 30))
    assert _gain(t, "tx5") == pytest.approx(30 * (30 / 40 - 0.5))  # only the last 30 X
    # oldest position first
    t = _trades(open_, (2, "Y", 60, "X", 100), (3, "X", 150, "Y", 90))
    assert _gain(t, "tx3") == pytest.approx(100 * (0.6 - 0.5) + 50 * (0.6 - 0.6))


def test_position_opened_by_an_arb_is_not_an_opening():
    t = _trades((1, "Y", 50, "X", 100), (3, "X", 100, "Y", 55))
    assert round_trips(t, {"tx1"}) == []


def test_partly_reversed_sandwich():
    # 0xa7a92a30: 52.07 ETH of USDT bought 51.88 WETH in one pool two transactions earlier (0x4196fb66);
    # it sells 30.62 WETH back there for 30.74 and rebuys elsewhere. Gross 0.0777 ETH.
    t = _trades((377, "USDT", 52.06963, "WETH", 51.87631), (379, "WETH", 30.61553, "USDT", 30.74094))
    assert 0.1 * 0.0777 < _gain(t, "tx379") < 0.0777


def _apply(trades, others=(), gross=1.0):
    """Run _apply_round_trips on one block; tx9 is the arb. trades and others: (pool, sender, trade)."""
    swaps = pl.DataFrame([
        {"block_number": 1, "pool": p, "tx_from": f, "log_index": t["tx_index"] * 10 + i, **t}
        for i, (p, f, t) in enumerate([*trades, *others])
    ], strict=False)
    out = [{"tx_hash": "tx9", "classification": "atomic_arb", "gross_profit_eth": gross, "start_token": "Y",
            "price_start_wei": 1e18, "sandwich_loss_ratio": None, "sandwich_rule": None}]
    _apply_round_trips(out, [{"tx_hash": "tx9", "price": {"X": 5e17, "Y": 1e18}}], swaps)
    return out[0]


def test_apply_round_trips():
    opening, arb, victim = _trades((1, "Y", 50, "X", 100), (9, "X", 100, "Y", 52), (5, "Y", 10, "X", 19))
    mine = [("p", "bot", opening), ("p", "bot", arb)]
    r = _apply(mine, [("p", "user", victim)], gross=4.0)
    assert (r["classification"], r["sandwich_id"], r["sandwich_rule"]) == ("sandwich_close", "tx1", "round_trip")
    assert r["sandwich_loss_ratio"] == pytest.approx(0.5)
    # nobody in between, or gain under 10% of the profit: still an arb
    assert _apply(mine, gross=4.0)["classification"] == "atomic_arb"
    assert _apply(mine, [("p", "bot", victim)], gross=4.0)["classification"] == "atomic_arb"
    assert _apply(mine, [("p", "user", victim)], gross=40.0)["classification"] == "atomic_arb"


def test_apply_round_trips_counts_losses_in_other_pools():
    a, b, c, d, v = _trades((1, "Y", 50, "X", 100), (2, "X", 100, "Y", 50), (9, "X", 100, "Y", 52),
                            (9, "Y", 50, "X", 96.4), (5, "Y", 10, "X", 19))
    # +2 Y in pool p; in pool q 50 Y were bought for 100 X and give back 96.4 X: -3.6 X, worth -1.87 Y
    r = _apply([("p", "bot", a), ("q", "bot", b), ("p", "bot", c), ("q", "bot", d)], [("p", "user", v)], gross=4.0)
    assert r["classification"] == "atomic_arb"
    assert r["sandwich_loss_ratio"] == pytest.approx((2 - 3.6 * 50 / 96.4) / 4)
