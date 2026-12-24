"""Token -> ETH valuation at each block, from WETH swaps in the swap table.

Price unit: wei per raw token unit (so no token decimals are needed: value_wei = raw_amount * price).

For each token and block we take the WETH-volume-weighted execution price over all swaps between
the token and WETH in that block, keeping only blocks with at least MIN_WETH_VOLUME of WETH traded
(to stop dust trades in thin or spam pools setting the price). A lookup for block b uses the most
recent such price from a block strictly before b, so a transaction never prices itself. If the
token has no earlier price in the window, the first price from a strictly later block is used
and flagged (never the same block, which would include the transaction's own swaps).

Tokens that trade mostly against stablecoins (e.g. USDS, USDe) are priced through an anchor: their
volume-weighted price against USDC, USDT or DAI in that block, times the anchor's WETH price (latest
at or before that block). Such rows have source == "via_anchor". Each token uses only one source,
whichever has more volume (in ETH) over the whole window: USDe has a handful of WETH trades in tiny
pools at prices tens of thousands of times too high, which must not override its stablecoin markets.

Limitations: execution prices include the pool fee and price impact (an error of roughly the fee,
0.05 to 1%, doubled for anchor-priced tokens); tokens traded against neither WETH nor an anchor
have no price. For anchor-priced tokens the forward fallback (first later price) may use an
anchor price from the transaction's own block; in this window that affects 3 cycles worth
0.002 ETH in total.
"""

import polars as pl

WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
ANCHORS = (
    "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",  # USDC
    "0xdac17f958d2ee523a2206206994597c13d831ec7",  # USDT
    "0x6b175474e89094c44da98b954eedeac495271d0f",  # DAI
)
MIN_WETH_VOLUME = 5 * 10**16  # 0.05 ETH per block


def _volumes(swaps: pl.DataFrame, base: str) -> pl.DataFrame:
    """Per (token, block): summed volume of `base` and of the token, over swaps between them."""
    legs = pl.concat(
        [
            swaps.filter(pl.col("token_in") == base).select(
                pl.col("token_out").alias("token"), "block_number",
                pl.col("amount_in").alias("base"), pl.col("amount_out").alias("tok"),
            ),
            swaps.filter(pl.col("token_out") == base).select(
                pl.col("token_in").alias("token"), "block_number",
                pl.col("amount_out").alias("base"), pl.col("amount_in").alias("tok"),
            ),
        ]
    ).filter(pl.col("tok") > 0)
    return (
        legs.with_columns(pl.col("base").cast(pl.Float64), pl.col("tok").cast(pl.Float64))
        .group_by("token", "block_number")
        .agg(pl.col("base").sum().alias("base_volume"), pl.col("tok").sum().alias("tok_volume"))
    )


def build_price_table(swaps: pl.DataFrame) -> pl.DataFrame:
    """Return (token, block_number, price_wei_per_unit, weth_volume, source) for priced blocks."""
    direct = (
        _volumes(swaps, WETH)
        .rename({"base_volume": "weth_volume"})
        .filter(pl.col("weth_volume") >= MIN_WETH_VOLUME)
        .with_columns(
            (pl.col("weth_volume") / pl.col("tok_volume")).alias("price_wei_per_unit"),
            pl.lit("weth").alias("source"),
        )
        .select("token", "block_number", "price_wei_per_unit", "weth_volume", "source")
        .sort("token", "block_number")
    )
    via = []
    for anchor in ANCHORS:
        ap = direct.filter(pl.col("token") == anchor).select(
            pl.col("block_number").alias("_ab"), pl.col("price_wei_per_unit").alias("_ap")
        ).sort("_ab")
        if ap.is_empty():
            continue
        v = _volumes(swaps, anchor).filter(~pl.col("token").is_in([WETH, *ANCHORS]))
        if v.is_empty():
            continue
        v = v.sort("block_number").join_asof(
            ap, left_on="block_number", right_on="_ab", strategy="backward", check_sortedness=False
        ).filter(pl.col("_ap").is_not_null())
        via.append(v.with_columns((pl.col("base_volume") * pl.col("_ap")).alias("weth_volume")))
    if via:
        anchored = (
            pl.concat([x.select("token", "block_number", "weth_volume", "tok_volume") for x in via])
            .group_by("token", "block_number")
            .agg(pl.col("weth_volume").sum(), pl.col("tok_volume").sum())
            .filter(pl.col("weth_volume") >= MIN_WETH_VOLUME)
            .with_columns(
                (pl.col("weth_volume") / pl.col("tok_volume")).alias("price_wei_per_unit"),
                pl.lit("via_anchor").alias("source"),
            )
            .select(direct.columns)
        )
        both = pl.concat([direct, anchored])
        source = (
            both.group_by("token", "source")
            .agg(pl.col("weth_volume").sum())
            .sort("weth_volume", "source", descending=True)
            .unique("token", keep="first", maintain_order=True)
        )
        direct = both.join(source.select("token", "source"), on=["token", "source"], how="semi")
    return direct.sort("token", "block_number")


def extend_prices(prices: pl.DataFrame, fallback: pl.DataFrame) -> pl.DataFrame:
    """`prices` plus the rows of `fallback` for tokens `prices` does not have at all. Used so that pools
    of unknown factories price only the tokens that trade nowhere else, and never move other prices."""
    extra = fallback.join(prices.select("token").unique(), on="token", how="anti")
    return pl.concat([prices, extra]).sort("token", "block_number")


def lookup(prices: pl.DataFrame, queries: pl.DataFrame) -> pl.DataFrame:
    """queries: (token, block_number). Adds price_wei_per_unit, price_block, price_forward.

    WETH is priced at 1 wei per unit. Uses the latest price from a block < block_number,
    falling back to the earliest later price (price_forward = True).
    """
    q = queries.with_row_index("_qid").sort("block_number")
    p = prices.select(
        "token", pl.col("block_number").alias("price_block"), "price_wei_per_unit"
    ).sort("price_block")
    # strictly-before: a price observed at block k is usable from block k + 1
    back = q.join_asof(
        p.with_columns((pl.col("price_block") + 1).alias("_usable")).sort("_usable"),
        left_on="block_number",
        right_on="_usable",
        by="token",
        strategy="backward",
        check_sortedness=False,
    ).drop("_usable")
    # strictly-after: a price observed at block k is a forward candidate only for blocks < k
    fwd = q.with_columns(pl.col("block_number").cast(pl.Int64).alias("_bn")).join_asof(
        p.with_columns((pl.col("price_block").cast(pl.Int64) - 1).alias("_before")).sort("_before"),
        left_on="_bn",
        right_on="_before",
        by="token",
        strategy="forward",
        check_sortedness=False,
    ).select("_qid", pl.col("price_wei_per_unit").alias("_fp"), pl.col("price_block").alias("_fb"))
    out = back.join(fwd, on="_qid", how="left")
    out = out.rename({"price_wei_per_unit": "_bp", "price_block": "_bb"}).with_columns(
        pl.coalesce("_bp", "_fp").alias("price_wei_per_unit"),
        pl.coalesce("_bb", "_fb").alias("price_block"),
        (pl.col("_bp").is_null() & pl.col("_fp").is_not_null()).alias("price_forward"),
    )
    out = out.with_columns(
        pl.when(pl.col("token") == WETH)
        .then(pl.lit(1.0))
        .otherwise(pl.col("price_wei_per_unit"))
        .alias("price_wei_per_unit"),
        pl.when(pl.col("token") == WETH)
        .then(pl.lit(False))
        .otherwise(pl.col("price_forward"))
        .alias("price_forward"),
    )
    return out.sort("_qid").select(
        *queries.columns, "price_wei_per_unit", "price_block", "price_forward"
    )
