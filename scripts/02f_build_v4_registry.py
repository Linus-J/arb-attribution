"""Build data/full/v4_pools.parquet from the V4 Initialize logs (scripts/01c_extract_v4.sh).

One row per V4 pool: pool id, currency0/1 (raw; address zero = native ETH), the token used in the
swap table (native ETH mapped to WETH, so ETH and WETH legs join up in a cycle), static fee or the
dynamic-fee flag, tick spacing and hooks address.
"""

import duckdb
import polars as pl

from arb_attribution.pools import DYNAMIC_FEE_FLAG, NATIVE_ETH, decode_v4_initialize
from arb_attribution.pricing import WETH

rows = duckdb.sql(
    "select topic0, topic1, topic2, topic3, data "
    "from read_parquet('data/full/v4_initialize/*.parquet')"
).fetchall()
pools = [decode_v4_initialize([t0, t1, t2, t3], d) for t0, t1, t2, t3, d in rows]
df = pl.DataFrame(pools).with_columns(
    pl.when(pl.col("currency0") == NATIVE_ETH).then(pl.lit(WETH)).otherwise("currency0").alias("token0"),
    pl.when(pl.col("currency1") == NATIVE_ETH).then(pl.lit(WETH)).otherwise("currency1").alias("token1"),
    (pl.col("fee_static") == DYNAMIC_FEE_FLAG).alias("dynamic_fee"),
    (pl.col("hooks") != NATIVE_ETH).alias("has_hooks"),
)
assert df["pool"].n_unique() == df.height, "pool ids must be unique"
df.write_parquet("data/full/v4_pools.parquet")
print(f"{df.height:,} V4 pools; native ETH pools {(df['currency0'] == NATIVE_ETH).sum():,}; "
      f"with hooks {df['has_hooks'].sum():,}; dynamic fee {df['dynamic_fee'].sum():,}; "
      f"ETH/WETH pools (dropped from swaps) {(df['token0'] == df['token1']).sum():,}")
