import polars as pl

from arb_attribution.pricing import ANCHORS, MIN_WETH_VOLUME, WETH, build_price_table, lookup

TOK = "0x" + "1" * 40
E = 10**18


def swaps(rows):
    return pl.DataFrame(
        rows,
        schema={"block_number": pl.UInt32, "token_in": pl.String, "token_out": pl.String,
                "amount_in": pl.Int128, "amount_out": pl.Int128},
        orient="row",
    )


def test_vwap_both_directions_and_dust_filter():
    s = swaps([
        (10, WETH, TOK, 1 * E, 2000 * 10**6),      # buy TOK: 1 ETH for 2000 units
        (10, TOK, WETH, 1000 * 10**6, E // 2),     # sell TOK: 1000 units for 0.5 ETH
        (11, WETH, TOK, MIN_WETH_VOLUME // 10, 1), # dust in block 11: absurd price, filtered
    ])
    p = build_price_table(s)
    assert p.height == 1
    row = p.row(0, named=True)
    assert row["block_number"] == 10
    assert abs(row["price_wei_per_unit"] - (1.5 * E) / (3000 * 10**6)) < 1e-6


def test_lookup_uses_strictly_earlier_block_and_forward_fallback():
    p = pl.DataFrame({"token": [TOK, TOK], "block_number": [10, 20],
                      "price_wei_per_unit": [1.0, 2.0], "weth_volume": [1e18, 1e18]},
                     schema_overrides={"block_number": pl.UInt32})
    q = pl.DataFrame({"token": [TOK, TOK, TOK, TOK, WETH], "block_number": [5, 10, 11, 21, 5]},
                     schema_overrides={"block_number": pl.UInt32})
    out = lookup(p, q).rows(named=True)
    # block 10 must never use its own block's price: nothing earlier exists, so it falls forward
    # to block 20 (flagged)
    assert [r["price_wei_per_unit"] for r in out] == [1.0, 2.0, 1.0, 2.0, 1.0]
    assert [r["price_forward"] for r in out] == [True, True, False, False, False]
    assert [r["price_block"] for r in out[:4]] == [10, 20, 10, 20]


USDC = ANCHORS[0]
USDS = "0x" + "5" * 40


def test_anchor_pricing_for_token_without_weth_trades():
    s = swaps([
        (10, WETH, USDC, 1 * E, 2000 * 10**6),        # USDC: 1e18 / 2e9 wei per unit
        (12, USDC, USDS, 1000 * 10**6, 1000 * E),     # USDS trades only against USDC, 1:1 in value
    ])
    p = build_price_table(s)
    usds = p.filter(pl.col("token") == USDS).row(0, named=True)
    assert usds["source"] == "via_anchor" and usds["block_number"] == 12
    expected = (1000 * 10**6) * (E / (2000 * 10**6)) / (1000 * E)  # = 0.0005 wei/unit (1 USDS = 0.0005 ETH)
    assert abs(usds["price_wei_per_unit"] - expected) < 1e-12
    # anchors themselves are always priced against WETH
    assert p.filter(pl.col("token") == USDC)["source"].to_list() == ["weth"]


def test_deeper_market_wins_over_a_few_absurd_weth_trades():
    s = swaps([
        (10, WETH, USDC, 1 * E, 2000 * 10**6),
        (12, USDC, USDS, 1000 * 10**6, 1000 * E),     # 0.5 ETH of volume at the right price
        (12, WETH, USDS, E // 10, E // 100),          # 0.1 ETH at a price 20,000 times too high
    ])
    p = build_price_table(s).filter(pl.col("token") == USDS)
    assert p["source"].to_list() == ["via_anchor"]
    assert abs(p["price_wei_per_unit"][0] - 0.0005) < 1e-12
    deep = swaps([(10, WETH, USDC, 1 * E, 2000 * 10**6), (12, USDC, USDS, 200 * 10**6, 200 * E),
                  (12, WETH, USDS, 5 * E, 10000 * E)])
    assert build_price_table(deep).filter(pl.col("token") == USDS)["source"].to_list() == ["weth"]
