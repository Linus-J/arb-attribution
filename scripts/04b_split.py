"""Block accounting and the profit split of every atomic arb (milestone 4).

Reads the relay records (04a), the chain data and data/full/atomic.parquet (03). Writes
data/full/block_split.parquet, data/full/builder_payments.parquet and data/full/arb_split.parquet.
"""

import polars as pl

from arb_attribution.blocks import build_blocks
from arb_attribution.split import split_arbs

D = "data/full"
blocks, payments = build_blocks(D)
blocks.write_parquet(f"{D}/block_split.parquet")
payments.write_parquet(f"{D}/builder_payments.parquet")
arbs = split_arbs(pl.read_parquet(f"{D}/atomic.parquet"), blocks, D)
arbs.write_parquet(f"{D}/arb_split.parquet")
print(blocks.group_by("payment_source").len().sort("len", descending=True).rows())
parts = ["searcher_net_eth", "builder_share_eth", "proposer_share_eth", "base_fee_eth"]
print({c: round(arbs[c].sum(), 4) for c in ["gross_profit_eth", "paid_to_builder_eth", *parts]})
gap = (arbs.select(pl.sum_horizontal(parts)).to_series() - arbs["gross_profit_eth"]).abs()
print("largest gap of a single arb, ETH:", gap.max())
assert gap.max() < 1e-9
