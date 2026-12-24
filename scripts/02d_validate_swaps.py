"""Cross-check the swap table against ERC20 Transfer logs (an independent source).

For each swap: the pool must have RECEIVED amount_in of token_in and SENT amount_out of token_out
in the same transaction (exact value match on a Transfer log). Prints match rates by venue.
Mismatches are expected for fee-on-transfer / rebasing tokens.

Uniswap V4 is a singleton: tokens move to and from the PoolManager, and it settles each
transaction's *net* balances, so a per-swap match is only meaningful in transactions with exactly
one V4 swap, and only for ERC20 legs (native ETH has no Transfer log). Other V4 swaps get null
flags. V4 results are also split by whether the pool has hooks (hooks can change settled amounts).
Writes data/full/swap_validation.parquet (per-swap flags) for inspecting failures.
"""

import duckdb
import polars as pl

from arb_attribution.pools import V4_POOL_MANAGER

TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def hex64(v: int) -> str:
    return "0x" + format(v, "064x")


sw = pl.read_parquet("data/full/swaps.parquet")
single_v4 = (
    sw.filter(pl.col("venue") == "uniswap_v4").group_by("tx_hash").len().filter(pl.col("len") == 1)
)["tx_hash"].to_list()
s = sw.with_columns(
    pl.col("amount_in").map_elements(hex64, return_dtype=pl.String).alias("hin"),
    pl.col("amount_out").map_elements(hex64, return_dtype=pl.String).alias("hout"),
    pl.when(pl.col("venue") == "uniswap_v4")
    .then(pl.lit(V4_POOL_MANAGER))
    .otherwise("pool")
    .alias("holder"),
    ((pl.col("venue") != "uniswap_v4") | pl.col("tx_hash").is_in(single_v4)).alias("checkable"),
)
con = duckdb.connect()
s.write_parquet("data/full/_swaps_hex.parquet")
try:
    con.execute("create view s as select * from read_parquet('data/full/_swaps_hex.parquet')")
    con.execute(f"""
    create table tr as
    select transaction_hash h, address token, '0x' || right(topic1, 40) frm,
           '0x' || right(topic2, 40) to_, data v
    from read_parquet('data/full/*__logs__*.parquet')
    where topic0 = '{TRANSFER}' and length(data) = 66
      and transaction_hash in (select tx_hash from s)
    """)
    con.execute("""
    copy (select s.venue, s.has_hooks, s.tx_hash, s.log_index, s.pool, s.token_in, s.token_out,
      s.amount_in, s.amount_out,
      case when not s.checkable or s.native_in then null else
        exists (select 1 from tr where tr.h = s.tx_hash and tr.token = s.token_in
                and tr.to_ = s.holder and tr.v = s.hin) end as in_ok,
      case when not s.checkable or s.native_out then null else
        exists (select 1 from tr where tr.h = s.tx_hash and tr.token = s.token_out
                and tr.frm = s.holder and tr.v = s.hout) end as out_ok
    from s) to 'data/full/swap_validation.parquet' (format parquet)
    """)
finally:
    import os

    os.remove("data/full/_swaps_hex.parquet")
res = pl.read_parquet("data/full/swap_validation.parquet").with_columns(
    pl.when(pl.col("venue") == "uniswap_v4")
    .then(pl.concat_str(pl.lit("uniswap_v4 hooks="), pl.col("has_hooks").cast(pl.String)))
    .otherwise("venue")
    .alias("group")
)
pl.Config.set_tbl_rows(20)
print(
    res.group_by("group")
    .agg(
        pl.len().alias("swaps"),
        pl.col("in_ok").count().alias("in_checked"),
        pl.col("in_ok").mean().round(4),
        pl.col("out_ok").count().alias("out_checked"),
        pl.col("out_ok").mean().round(4),
    )
    .sort("swaps", descending=True)
)
legacy = res.filter(pl.col("venue") != "uniswap_v4")
print("V2/V3 venues both_ok:", round((legacy["in_ok"] & legacy["out_ok"]).mean(), 4))
