import polars as pl

from arb_attribution import sizing as sz
from arb_attribution import swaps as sw

A, B, C = "0xa", "0xb", "0xc"


def s(pool, tin, x, tout, y, venue="uniswap_v3", hooks=False):
    return {"pool": pool, "token_in": tin, "token_out": tout, "amount_in": x, "amount_out": y, "venue": venue, "has_hooks": hooks}


def path(swaps):
    return [(x["pool"], x["token_in"], x["token_out"]) for x in swaps]


def test_loop_is_rotated_to_the_start_token():
    legs = [s("p", A, 100, B, 210), s("q", B, 200, A, 100)]  # the profit of 10 B is taken between the swaps
    assert sz.loops(path(legs), legs, A) == ("amounts not passed on in full", [])
    why, out = sz.loops(path(legs), legs, B)
    assert why == "ok" and [[x["pool"] for x in loop] for loop in out] == [["q", "p"]]


def test_several_loops():
    legs = [s("p", A, 10, B, 5), s("q", B, 5, A, 11), s("r", A, 20, B, 9), s("t", B, 9, A, 22)]
    why, out = sz.loops(path(legs), legs, A)
    assert why == "ok" and [len(x) for x in out] == [2, 2]
    legs[2]["pool"] = "p"
    assert sz.loops(path(legs), legs, A)[0] == "loops share a pool"


def test_not_modelled():
    ok = [s("p", A, 10, B, 5), s("q", B, 5, A, 11)]
    assert sz.loops(path(ok), ok, A)[0] == "ok"
    assert sz.loops(path(ok), ok, C)[0] == "profit not in a token of the cycle"
    assert sz.loops(path(ok), ok + ok[:1], A)[0] == "swaps outside the cycle"
    assert sz.loops(path(ok), [ok[0], s("q", B, 5, A, 11, venue="fork_1")], A)[0] == "exchange not modelled"
    assert sz.loops(path(ok), [ok[0], s("q", B, 5, A, 11, hooks=True)], A)[0] == "pool with hooks"


def test_known_selectors():
    assert sz.selector("getReserves()") == "0902f1ac"
    assert sz.selector("slot0()") == "3850c7bd"
    assert sz.selector("ticks(int24)") == "f30dba93"
    assert sz.V3_MINT == "0x7a53080ba414158be7ec69b987b5fb7d07dee101fe85488f0853ae16239d0bde"
    assert sz.V3_BURN == "0x0c396cd989a39f4459b5fa1aed6a9a8dcdbc45908acfd67e028cd568da98982c"


def test_multicall_round_trip():
    data = sz.encode_multicall([("0x" + "11" * 20, "0902f1ac"), ("0x" + "22" * 20, sz.selector("ticks(int24)") + sz.word(-60))])
    body = data[10:]
    w = [int(body[i : i + 64], 16) for i in range(0, 64 * 5, 64)]
    assert w == [0, 64, 2, 64, 64 + 128]  # no revert, offset, length, offsets of the two calls
    # answers: (true, 2 words), (false, empty)
    ans = "0x" + "".join(sz.word(x) for x in (32, 2, 64, 64 + 160, 1, 64, 64, 7, 8, 0, 64, 0))
    assert sz.decode_multicall(ans) == [[7, 8], None]
    reverted = "0x" + "".join(sz.word(x) for x in (32, 1, 32, 0, 64, 32, 9))  # a failed call can carry an error message
    assert sz.decode_multicall(reverted) == [None]


def test_signed_and_words():
    assert sz.signed(int(sz.word(-60), 16), 24) == -60
    assert sz.words_around([0], 60, 1000) == [-1, 0]
    assert sz.words_around([-5], 1, 1000) == [-4, -3, -2, -1, 0, 1, 2, 3]
    assert sz.ticks_of_word(0b101, -1, 10) == [-2560, -2540]


def test_liquidity_events():
    mint = [sz.V3_MINT, sz.word(1), "0x" + sz.word(-120), "0x" + sz.word(60)]
    assert sz.decode_liquidity_event(mint, "0x" + sz.word(9) + sz.word(500) + sz.word(1) + sz.word(1)) == {"pool": None, "lower": -120, "upper": 60, "delta": 500}
    burn = [sz.V3_BURN, *mint[1:]]
    assert sz.decode_liquidity_event(burn, "0x" + sz.word(500) + sz.word(1) + sz.word(1))["delta"] == -500
    v4 = sz.decode_liquidity_event([sz.V4_MODIFY, "0xid", "0x1"], "0x" + sz.word(-10) + sz.word(10) + sz.word(-7) + sz.word(0))
    assert v4 == {"pool": "0xid", "lower": -10, "upper": 10, "delta": -7}


def test_replay():
    state = {"sqrt_price": 5, "tick": 0, "liquidity": 100, "ticks": {-60: 100, 60: -100}}
    inside, above = {"lower": 0, "upper": 60, "delta": 40}, {"lower": 60, "upper": 120, "delta": 7}
    r = sz.replay_v3(state, [inside, above, {"sqrt_price": 9, "tick": 70, "liquidity": 7}, {"lower": 60, "upper": 120, "delta": -7}])
    assert r == {"sqrt_price": 9, "tick": 70, "liquidity": 0, "ticks": {-60: 100, 0: 40, 60: -140, 120: 0}}
    assert state["ticks"] == {-60: 100, 60: -100}


def test_native_eth_is_token0():
    x = {"token_in": "0xa0", "token_out": "0xc0", "native_in": False, "native_out": False}
    assert sz.zero_for_one(x)
    assert not sz.zero_for_one({**x, "native_out": True})  # 0xc0 is WETH here, but the pool holds native ETH
    assert sz.zero_for_one({"token_in": "0xc0", "token_out": "0xa0", "native_in": True, "native_out": False})


def test_replay_range_includes_lower_and_excludes_upper():
    state = {"sqrt_price": 5, "tick": 60, "liquidity": 100, "ticks": {}}
    assert sz.replay_v3(state, [{"lower": 60, "upper": 120, "delta": 7}])["liquidity"] == 107
    assert sz.replay_v3(state, [{"lower": 0, "upper": 60, "delta": 7}])["liquidity"] == 100


def test_only_earlier_transactions_count_and_in_log_order():
    events = [{"at": (4, 9)}, {"at": (2, 30)}, {"at": (3, 40)}, {"at": (2, 4)}]
    assert [e["at"] for e in sz.earlier(events, 4)] == [(2, 4), (2, 30), (3, 40)]


def test_swap_states_reads_all_three_kinds_of_log(tmp_path):
    def log(block, pool, topic0, words, topic1=None):
        return {"block_number": block, "transaction_index": 1, "log_index": 2, "address": pool, "topic0": topic0, "topic1": topic1, "data": "0x" + "".join(map(sz.word, words))}

    schema = {"block_number": pl.UInt32, "transaction_index": pl.UInt32, "log_index": pl.UInt32} | dict.fromkeys(("address", "topic0", "topic1", "data"), pl.String)
    for folder in ("pancake_v3_swaps", "v4_swaps"):
        (tmp_path / folder).mkdir()
    v3 = [log(n, "0xa", sw.V3_SWAP_TOPIC, (0, 0, 111, 222, -5)) for n in (7, 8)]  # zero amounts are kept
    pl.DataFrame(v3, schema=schema).write_parquet(tmp_path / "x__logs__1.parquet")
    pl.DataFrame([log(7, "0xb", sw.PANCAKE_V3_SWAP_TOPIC, (1, -1, 333, 444, 6, 0, 0))], schema=schema).write_parquet(tmp_path / "pancake_v3_swaps" / "1.parquet")
    pl.DataFrame([log(7, "0xmanager", sw.V4_SWAP_TOPIC, (-1, 1, 555, 666, -7, 3000), "0xc")], schema=schema).write_parquet(tmp_path / "v4_swaps" / "1.parquet")
    need = pl.DataFrame({"pool": ["0xa", "0xb", "0xc"]})
    got = {(r["block_number"], r["pool"]): (r["sqrt_price"], r["liquidity"], r["tick"]) for r in sz.swap_states(tmp_path, need).iter_rows(named=True)}
    assert got == {(7, "0xa"): ("111", "222", -5), (8, "0xa"): ("111", "222", -5), (7, "0xb"): ("333", "444", 6), (7, "0xc"): ("555", "666", -7)}
    only = sz.swap_states(tmp_path, pl.DataFrame({"pool": ["0xa"], "block_number": [8]}))
    assert only.select("block_number", "pool").rows() == [(8, "0xa")]
