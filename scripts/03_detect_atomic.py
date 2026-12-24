"""Detect atomic arbitrage cycles; write data/full/atomic.parquet and print summary stats.

Each cycle row carries the detector output (classification, path, gross profit) and the
transaction's payments (priority fee, direct ETH and WETH to the fee recipient, base fee).
paid_to_builder_eth = priority fee + direct ETH + WETH sent to the fee recipient.

Uses only traces already on disk and reports how many are missing and what they would cost.
`--fetch-traces` downloads them from the paid RPC plan (trace_transaction, one call per cycle).
"""

import json
import sys

import polars as pl

from arb_attribution.atomic import build_atomic
from arb_attribution.split import tx_costs
from arb_attribution.traces import trace_cost_usd

df, stats = build_atomic("data/full", fetch_traces="--fetch-traces" in sys.argv)
stats["missing_trace_cost_usd"] = round(trace_cost_usd(stats["cycles_without_trace"]), 2)
costs = tx_costs("data/full", df["tx_hash"].to_list())
df = df.join(costs, on="tx_hash", how="left").with_columns(
    (pl.col("priority_fee_eth") + pl.col("coinbase_eth") + pl.col("weth_to_builder_eth")).alias(
        "paid_to_builder_eth"
    )
)
assert df["gas_used"].null_count() == 0, "every cycle tx must have a transaction row"
df.write_parquet("data/full/atomic.parquet")

arb = df.filter(pl.col("classification") == "atomic_arb")
stats["atomic_arb_total_gross_eth"] = round(arb["gross_profit_eth"].sum(), 4)
stats["atomic_arb_unpriced"] = arb["gross_profit_eth"].null_count()
stats["atomic_arb_price_forward"] = int(arb["price_forward"].fill_null(False).sum())
stats["atomic_arb_start_weth_share"] = round(
    (arb["start_token"] == "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2").mean(), 4
)
stats["atomic_arb_total_paid_to_builder_eth"] = round(arb["paid_to_builder_eth"].sum(), 4)
print(json.dumps(stats, indent=2))
