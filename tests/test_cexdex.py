import numpy as np
import polars as pl
import pytest

from arb_attribution.cexdex import (
    USDT,
    V4_POOL_MANAGER,
    Prices,
    add_gains,
    add_operator,
    classify,
    drop_offsets,
    match_tokens,
    milestone3_labels,
    net_trades,
    split_profit,
    token_offsets,
)

WETH, TKN = "0x" + "e" * 40, "0x" + "7" * 40


def swap(tx, tin, ain, tout, aout, block=1, idx=0, log=0, frm="0xf", to="0xbot", pool="p"):
    return {"tx_hash": tx, "block_number": block, "tx_index": idx, "log_index": log, "tx_from": frm, "tx_to": to, "pool": pool,
            "venue": "v3", "fee_ppm": 500, "token_in": tin, "token_out": tout, "amount_in": ain, "amount_out": aout}


@pytest.fixture
def cex(tmp_path):
    def put(name, rows):
        pl.DataFrame(rows, schema=["ts", "close"], orient="row", schema_overrides={"close": pl.Float64}).write_parquet(tmp_path / f"{name}.parquet")
    put("ETHUSDT", [(t, 1000.0 if t < 100 else 1010.0) for t in range(3000)])
    put("BTCUSDT", [(0, 50000.0)])
    put("WBTCBTC", [(0, 0.99)])
    put("TKNUSDT", [(0, 2.0)])
    put("FRAXUSDT", [(0, 0.17)])
    put("USDCUSDT", [(0, 1.001)])
    return tmp_path


def test_price_uses_only_finished_seconds(cex):
    p = Prices(cex)
    assert p.usdt("ETH", np.array([100, 101])).tolist() == [1000.0, 1010.0]  # second 100 closes at 101
    assert np.isnan(p.usdt("ETH", np.array([0]))[0])
    assert p.usdt("WBTC", np.array([5]))[0] == pytest.approx(49500)


def test_net_trades():
    s = pl.DataFrame([
        swap("0xone", USDT, 1000, WETH, 1),
        swap("0xhop", USDT, 1000, TKN, 50, idx=1), swap("0xhop", TKN, 50, WETH, 1, idx=1, log=1),
        swap("0xcycle", USDT, 1000, WETH, 1, idx=2), swap("0xcycle", WETH, 1, USDT, 1010, idx=2, log=1),
        swap("0xthree", USDT, 1000, TKN, 50, idx=3), swap("0xthree", TKN, 40, WETH, 1, idx=3, log=1),
    ])
    t = {r["tx_hash"]: r for r in net_trades(s).iter_rows(named=True)}
    assert set(t) == {"0xone", "0xhop"}
    assert (t["0xhop"]["sold"], t["0xhop"]["bought"], t["0xhop"]["n_swaps"]) == (USDT, WETH, 2)
    assert t["0xone"]["first_in_pool"]


def table(cex):
    tok = pl.DataFrame([{"token": WETH, "symbol": "WETH", "decimals": 18}, {"token": USDT, "symbol": "USDT", "decimals": 6},
                        {"token": TKN, "symbol": "TKN", "decimals": 0}, {"token": "0xfake", "symbol": "USDT", "decimals": 6}])
    m = match_tokens(tok, cex)
    assert m["base"].to_list() == ["ETH", "USDT", "TKN"]  # a second token called USDT is not matched
    return m


def test_gain_in_bp(cex):
    s = pl.DataFrame([swap("0xa", USDT, 1005 * 10**6, WETH, 10**18)], schema_overrides={"amount_in": pl.Int128, "amount_out": pl.Int128})
    t = net_trades(s).with_columns(pl.lit(101).alias("timestamp"))
    r = add_gains(t, table(cex), Prices(cex), (-2, 0)).row(0, named=True)
    assert r["gain_0"] == pytest.approx((1010 / 1005 - 1) * 1e4)
    assert r["gain_-2"] == pytest.approx((1000 / 1005 - 1) * 1e4)
    assert r["bought_usdt"] - r["sold_usdt"] == pytest.approx(5)
    r = add_gains(t.with_columns(pl.lit(100).alias("timestamp")), table(cex), Prices(cex), (-2, 0, 1)).row(0, named=True)
    assert r["gain_0"] == pytest.approx((1000 / 1005 - 1) * 1e4)  # the new price is known one second later
    assert r["gain_1"] == pytest.approx((1010 / 1005 - 1) * 1e4)
    assert r["eth_usdt"] == 1000


def test_price_age(cex):
    s = pl.DataFrame([swap("0xa", TKN, 500, WETH, 10**18)], schema_overrides={"amount_in": pl.Int128, "amount_out": pl.Int128})
    t = net_trades(s).with_columns(pl.lit(101).alias("timestamp"))
    assert add_gains(t, table(cex), Prices(cex), (-2, 0))["price_age_s"].to_list() == [100]
    assert Prices(cex).age("WBTC", np.array([61])).tolist() == [60]


def test_dollar_tokens(cex):
    tok = pl.DataFrame([{"token": "0xfrax", "symbol": "FRAX", "decimals": 18}, {"token": "0xusdc", "symbol": "USDC", "decimals": 6}, {"token": USDT, "symbol": "USDT", "decimals": 6}])
    m = match_tokens(tok, cex)
    assert m["symbol"].to_list() == ["USDC", "USDT"]  # FRAX on Binance is another asset
    s = pl.DataFrame([swap("0xa", USDT, 10**6, "0xusdc", 10**6)], schema_overrides={"amount_in": pl.Int128, "amount_out": pl.Int128})
    assert add_gains(net_trades(s).with_columns(pl.lit(50).alias("timestamp")), m, Prices(cex), (-2, 0)).height == 0  # dollar against dollar


def test_offset_tokens_are_dropped(cex):
    m = table(cex)
    t = pl.DataFrame({"sold": [USDT, TKN, USDT], "bought": [TKN, USDT, WETH], "gain_0": [90.0, -110.0, 1.0]})
    o = token_offsets(t, m)
    assert o["offset_bp"].to_list() == [100.0]
    assert drop_offsets(t, o)["bought"].to_list() == [WETH]
    small = t.with_columns(pl.Series("gain_0", [27.0, -33.0, 1.0]))
    assert drop_offsets(small, token_offsets(small, m)).height == 1  # 30 bp is still too much
    one_way = t.filter(pl.col("sold") == USDT)
    assert drop_offsets(one_way, token_offsets(one_way, m))["bought"].to_list() == [WETH]
    unmeasured = pl.DataFrame({"sold": ["0xother"], "bought": [TKN], "gain_0": [5000.0]})
    assert drop_offsets(unmeasured, token_offsets(unmeasured, m)).height == 0


def trades(op, n, before, now, rng, per_block=1):
    e = rng.normal(0, 1, n)
    return pl.DataFrame({"operator": op, "tx_from": "0xf", "block_number": np.arange(n) // per_block, "sold_usdt": 1.0,
                         "gain_-12": before + rng.normal(0, 3, n) + e, "gain_0": now + e})


def test_followers():
    rng = np.random.default_rng(1)
    c = classify(pl.concat([
        trades("follows", 200, -3, 2, rng), trades("lucky", 200, 2, 2, rng), trades("router", 200, -5, -5, rng),
        trades("few", 15, -3, 2, rng), trades("one_block", 200, -3, 2, rng, per_block=200), trades("loser", 200, -9, -4, rng)]))
    got = {op: set(d["class"]) for (op,), d in c.group_by("operator")}
    assert got["follows"] <= {"cex_dex", "follower_loss"} and "cex_dex" in got["follows"]
    assert "consistent" in got["lucky"] and "cex_dex" not in got["lucky"]
    assert "unexplained_gain" in got["few"] and "unexplained_gain" in got["one_block"]
    assert not got["loser"] & {"cex_dex", "follower_loss"}  # follows Binance but does not beat it
    assert got["router"] <= {"other", "unexplained_gain"}


def test_margin():
    c = classify(trades("follows", 200, -3, 2, np.random.default_rng(1)), margin_bp=2)
    assert c.filter(pl.col("class") == "cex_dex")["gain_0"].min() > 2


def test_public_contract_is_split_by_sender():
    s = pl.DataFrame([swap(f"0x{i}", USDT, 1, WETH, 1, frm=f"s{i}", to="router") for i in range(5)] + [swap("0xb", USDT, 1, WETH, 1)])
    assert add_operator(s, s, public=5)["operator"].to_list() == [f"s{i}" for i in range(5)] + ["0xbot"]


def test_pool_contract_is_not_an_operator():
    s = pl.DataFrame([swap("0xa", USDT, 1, WETH, 1, frm="s1", to=V4_POOL_MANAGER)])
    assert add_operator(s, s)["operator"].to_list() == ["s1"]


def test_one_broken_price_does_not_decide():
    rng = np.random.default_rng(1)
    d = trades("bot", 200, -3, 2, rng)
    d = d.with_columns(pl.when(pl.col("block_number") == 0).then(-1e6).otherwise("gain_-12").alias("gain_-12"))
    assert classify(d)["follower"].all()


def test_milestone3_labels(tmp_path):
    pl.DataFrame({"tx_hash": ["a", "b"], "sandwich_id": [None, "open"]}).write_parquet(tmp_path / "atomic.parquet")
    pl.DataFrame({"earlier": [["x", "y"], []]}, schema={"earlier": pl.List(pl.String)}).write_parquet(tmp_path / "sandwich.parquet")
    assert set(milestone3_labels(tmp_path)["tx_hash"]) == {"a", "b", "open", "x", "y"}


def test_split_profit():
    t = pl.DataFrame({"bought_usdt": [2000.0] * 2, "sold_usdt": [1000.0] * 2, "eth_usdt": [1000.0] * 2, "priority_fee_eth": [0.1] * 2, "coinbase_eth": [0.3] * 2,
                      "base_fee_eth": [0.05] * 2, "block_revenue_eth": [2.0, 0.0], "block_proposer_eth": [1.5, 0.0]})
    r = split_profit(t).to_dicts()
    assert r[0]["gross_eth"] == pytest.approx(1) and r[0]["searcher_net_eth"] == pytest.approx(0.55)
    assert r[0]["proposer_share_eth"] == pytest.approx(0.3) and r[0]["builder_share_eth"] == pytest.approx(0.1)
    assert r[1]["proposer_share_eth"] == 0 and r[1]["builder_share_eth"] == pytest.approx(0.4)
