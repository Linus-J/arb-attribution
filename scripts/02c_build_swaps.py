"""Build data/full/swaps.parquet (uniform swap table) from logs + pools + transactions."""

from arb_attribution.swaps import build_swaps

df = build_swaps("data/full")
df.write_parquet("data/full/swaps.parquet")
print(df.group_by("venue").len().sort("len", descending=True))
print(df.head(3))
