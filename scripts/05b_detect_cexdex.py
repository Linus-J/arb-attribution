"""Find CEX-DEX arbitrages and split their estimated profit. Needs 05a, 03, 04b.

Writes data/full/cexdex.parquet (every net two-token trade with a price, its class, gains at several times, payments and
the split) and data/full/cexdex_offsets.parquet (lasting DEX/Binance price gap per
token); cexdex_dropped.parquet keeps the trades left out because of that gap.

The profit is an ESTIMATE: gain at Binance's last trade price at block time, without exchange fees or price impact of
the hedge. The division of the builder payment between builder and proposer is the allocation of milestone 4.
"""

from pathlib import Path

import polars as pl

from arb_attribution import cexdex as cd
from arb_attribution.split import tx_costs

D = Path("data/full")

if __name__ == "__main__":
    swaps = pl.read_parquet(D / "swaps.parquet")
    blocks = pl.read_parquet(D / "block_split.parquet")
    labelled = cd.milestone3_labels(D)
    tokens = cd.match_tokens(pl.read_parquet(D / "tokens.parquet"), D / "cex")
    two = cd.net_trades(swaps)
    t = two.join(labelled, on="tx_hash", how="anti")
    print(f"transactions with swaps {swaps['tx_hash'].n_unique():,}; net two tokens {two.height:,}; without a milestone 3 label {t.height:,}")
    t = t.join(blocks.select("block_number", "timestamp"), on="block_number")
    t = cd.add_gains(t, tokens, cd.Prices(D / "cex"))
    off = cd.token_offsets(t, tokens).join(tokens.select("token", "symbol", "base"), on="token")
    off.write_parquet(D / "cexdex_offsets.parquet")
    n = t.height
    t = cd.add_operator(t, swaps)
    kept = cd.drop_offsets(t, off)
    t.join(kept.select("tx_hash"), on="tx_hash", how="anti").write_parquet(D / "cexdex_dropped.parquet")
    t = kept
    print(f"both tokens priced {n:,}; after dropping tokens with a lasting price gap {t.height:,}")
    t = cd.classify(t)
    cost = tx_costs(D, t["tx_hash"].to_list()).select("tx_hash", "gas_used", "base_fee_eth", "priority_fee_eth", "coinbase_eth")
    t = t.join(cost, on="tx_hash", how="left", validate="1:1")
    assert t["base_fee_eth"].null_count() == 0
    wei = {c: (pl.col(c).cast(pl.Float64) / 1e18) for c in ("revenue_wei", "proposer_wei")}
    t = t.join(blocks.select("block_number", "fee_recipient", "payment_source", wei["revenue_wei"].alias("block_revenue_eth"),
                             wei["proposer_wei"].alias("block_proposer_eth")), on="block_number")
    t = cd.split_profit(t)
    t.sort("block_number", "tx_index").write_parquet(D / "cexdex.parquet")
    with pl.Config(tbl_cols=20, tbl_width_chars=200, float_precision=3):
        print(t.group_by("class").agg(
            pl.len().alias("trades"), pl.col("operator").n_unique().alias("operators"), (pl.col("sold_usdt").sum() / 1e6).alias("volume_musd"),
            pl.col("gain_0").median().alias("median_bp"), pl.col("gross_eth", "paid_to_builder_eth", "base_fee_eth", "searcher_net_eth",
            "builder_share_eth", "proposer_share_eth").sum()).sort("trades", descending=True))
