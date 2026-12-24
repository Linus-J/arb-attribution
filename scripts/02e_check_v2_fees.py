"""Estimate each V2 venue's swap fee from data (handoff section 7, item 3).

Reserves before a swap = the pool's previous Sync event. For a swap with amount_in a and
amount_out o against reserves (r_in, r_out): effective input a_eff = o * r_in / (r_out - o) and
implied fee f = 1 - a_eff / a. Rounding in the pair makes f slightly high; we report the median.
"""

import statistics

import duckdb
import polars as pl

SYNC = "0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"
pools = pl.read_parquet("data/full/pools.parquet").filter(pl.col("kind") == "v2")
swaps = pl.read_parquet("data/full/swaps.parquet").filter(pl.col("venue").is_in(pools["venue"].unique().to_list()))
by_pool = {r["pool"]: r for r in pools.to_dicts()}
want = set(swaps["pool"].to_list())
rows = duckdb.sql(f"""
  select address, block_number, log_index, data from read_parquet('data/full/*__logs__*.parquet')
  where topic0 = '{SYNC}'
""").fetchall()
sync: dict[str, list] = {}
for addr, bn, li, data in rows:
    if addr in want:
        sync.setdefault(addr, []).append((bn, li, int(data[2:66], 16), int(data[66:130], 16)))
for v in sync.values():
    v.sort()

import bisect

fees: dict[str, list[float]] = {}
for r in swaps.iter_rows(named=True):
    s = sync.get(r["pool"])
    if not s:
        continue
    # reserves before = last Sync strictly before the Sync that precedes this swap
    i = bisect.bisect_left(s, (r["block_number"], r["log_index"], 0, 0)) - 2
    if i < 0:
        continue
    r0, r1 = s[i][2], s[i][3]
    p = by_pool[r["pool"]]
    r_in, r_out = (r0, r1) if r["token_in"] == p["token0"] else (r1, r0)
    a, o = r["amount_in"], r["amount_out"]
    if r_out <= o or a < 10**6:
        continue
    f = 1 - (o * r_in / (r_out - o)) / a
    fees.setdefault(r["venue"], []).append(f)
for venue, fs in fees.items():
    fs.sort()
    n = len(fs)
    print(f"{venue:15s} n={n:6d} median={statistics.median(fs):.5f} p10={fs[n // 10]:.5f} p90={fs[9 * n // 10]:.5f}")
