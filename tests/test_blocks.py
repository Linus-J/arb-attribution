"""Block accounting on a small made-up chain of six blocks."""

import polars as pl
import pytest

from arb_attribution.blocks import ROUTER, ROUTER_MULTI, build_blocks, router_recipient
from arb_attribution.split import split_arbs

BUILDER, PAYER, VALIDATOR, USER = ("0x" + c * 40 for c in "bcde")
LOCAL = "0x" + "1" * 40
ETH = 10**18


def calldata(to):
    return "0x6b1ad8bb" + to[2:]


def write(tmp, relay_values=("500", "500")):
    # (block, fee recipient, [(from, to, value, tip per gas, calldata)], direct payment)
    chain = [
        (1, BUILDER, [(USER, USER, 0, 7, "0x"), (BUILDER, ROUTER, 500, 3, calldata(VALIDATOR))], 900),
        (2, BUILDER, [(USER, USER, 0, 7, "0x"), (BUILDER, VALIDATOR, 60, 0, "0x")], 100),  # no relay record
        (3, LOCAL, [(USER, USER, 5, 7, "0x")], 0),
        (4, BUILDER, [(USER, USER, 0, 7, "0x")], 0),  # known builder, no record, no payment
        (5, BUILDER, [(BUILDER, ROUTER_MULTI, 40, 0, "0x"), (PAYER, ROUTER, 80, 0, calldata(VALIDATOR))], 200),
        (6, LOCAL, [], 0),
        (7, LOCAL, [(BUILDER, VALIDATOR, 77, 0, "0x")], 0),  # a builder's failed payment (value 77) is none
        (8, LOCAL, [(BUILDER, VALIDATOR, 33, 0, "0x")], 0),  # another block's fee recipient sends the last one
        (9, BUILDER, [(BUILDER, None, 5, 0, "0x60"), (BUILDER, None, 80, 0, "0x60")], 90),  # the second constructor pays
        (10, LOCAL, [(LOCAL, VALIDATOR, 77, 0, "0x")], 0),  # the fee recipient's own payment fails
        (11, BUILDER, [(PAYER, VALIDATOR, 44, 0, "0x")], 70),  # no relay record, paid by the payer wallet
    ]
    blocks = [{"block_hash": f"0xAB{n}", "author": a, "block_number": n, "extra_data": "0x", "timestamp": n,
               "base_fee_per_gas": 10} for n, a, *_ in chain]
    txs = [{"block_number": n, "transaction_index": i, "transaction_hash": f"0x{n}{i}", "from_address": f,
            "to_address": t, "value_string": str(v), "gas_price": 10 + tip, "gas_used": 2, "input": data, "success": v != 77}
           for n, _, rows, _ in chain for i, (f, t, v, tip, data) in enumerate(rows)]
    pl.DataFrame(blocks).write_parquet(tmp / "e__blocks__1.parquet")
    pl.DataFrame(txs).write_parquet(tmp / "e__transactions__1.parquet")
    for sub in ("coinbase", "relays"):
        (tmp / sub).mkdir()
    pl.DataFrame([{"block_number": n, "transaction_hash": f"0x{n}0", "from_address": USER, "value_wei": str(d)}
                  for n, _, _, d in chain if d]).write_parquet(tmp / "coinbase/a.parquet")
    row = {"slot": 1, "builder_pubkey": "0x1", "proposer_fee_recipient": VALIDATOR.upper().replace("0X", "0x")}
    for name, v in zip(("r1", "r2"), relay_values, strict=True):
        pl.DataFrame([
            {**row, "block_number": 1, "block_hash": "0xab1", "value": v, "relay": name},
            {**row, "block_number": 5, "block_hash": "0xab5", "value": "80", "relay": name},
            {**row, "block_number": 9, "block_hash": "0xab9", "value": "80", "relay": name},
            {**row, "block_number": 3, "block_hash": "0xother", "value": "9", "relay": name},  # a block that lost
        ]).write_parquet(tmp / f"relays/{name}.parquet")


def test_router_recipient():
    assert router_recipient("0x6b17ee1bbef7b36845ca31045e86d0b46dbcac4e6752a9ce") == "0xbef7b36845ca31045e86d0b46dbcac4e6752a9ce"
    assert router_recipient("0x6b17") is None


def test_blocks(tmp_path):
    write(tmp_path)
    b, p = build_blocks(tmp_path)
    b = {r["block_number"]: r for r in b.iter_rows(named=True)}
    assert [b[n]["payment_source"] for n in range(1, 7)] == ["relay", "onchain", "local", "unknown", "relay", "local"]
    # the builder's own tip (3 per gas) is not revenue
    assert [b[n]["revenue_wei"] for n in range(1, 7)] == [914, 114, 14, 14, 200, 0]
    assert [b[n]["proposer_wei"] for n in range(1, 7)] == [500, 60, 14, None, 80, 0]
    assert b[1]["builder_margin_wei"] == 414 and b[1]["relays"] == ["r1", "r2"]
    assert b[1]["onchain_to_proposer_wei"] == 500
    assert b[5]["onchain_to_proposer_wei"] == 80  # sent by the payer, not the fee recipient
    assert [b[n]["payment_source"] for n in range(7, 12)] == ["local", "local", "relay", "local", "onchain"]
    assert b[11]["proposer_wei"] == 44
    assert b[9]["onchain_to_proposer_wei"] == 80
    other = p.filter(~pl.col("to_proposer") & (pl.col("block_number") == 5))
    assert other.select("payer", "value_wei").rows() == [(BUILDER, 40)]


def test_relays_must_agree(tmp_path):
    write(tmp_path, ("500", "501"))
    with pytest.raises(ValueError, match="disagree"):
        build_blocks(tmp_path)


def test_split_adds_up(tmp_path):
    write(tmp_path)
    blocks, _ = build_blocks(tmp_path)
    blocks = blocks.with_columns(pl.col("revenue_wei", "proposer_wei") * ETH)
    arb = {"tx_hash": "0x10", "tx_from": BUILDER, "tx_to": PAYER, "block_number": 1, "classification": "atomic_arb",
           "gross_profit_eth": 200.0, "paid_to_builder_eth": 100.0, "base_fee_eth": 3.0,
           "price_start_wei": 1e18, "passed_on_start": 0}
    loss = {**arb, "tx_hash": "0x30", "block_number": 3, "gross_profit_eth": 1.0, "paid_to_builder_eth": 2.0}
    free = {**arb, "tx_hash": "0x60", "block_number": 6, "paid_to_builder_eth": 0.0}
    a = {r["tx_hash"]: r for r in split_arbs(pl.DataFrame([arb, loss, free]), blocks, tmp_path).iter_rows(named=True)}
    assert a["0x10"]["proposer_share_eth"] == pytest.approx(100 * 500 / 914)
    assert a["0x10"]["paid_by_others_eth"] == pytest.approx(900 / ETH)
    assert a["0x30"]["proposer_share_eth"] == pytest.approx(2) and a["0x30"]["searcher_net_eth"] == -4
    assert a["0x60"]["proposer_share_eth"] == 0  # empty block: no division by zero
    for r in a.values():
        parts = r["searcher_net_eth"] + r["builder_share_eth"] + r["proposer_share_eth"] + r["base_fee_eth"]
        assert parts == pytest.approx(r["gross_profit_eth"])
