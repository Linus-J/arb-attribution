"""Build data/full/pools.parquet from pool_probe.parquet.

Keeps pools whose factory is one of the four in-scope venues AND whose factory confirms the pool
(getPair / getPool returns the same address). Everything else is dropped and counted.
"""

import duckdb
import polars as pl

from arb_attribution.pools import FACTORIES, word_to_address, word_to_int
from arb_attribution.rpc import batch

probe = pl.read_parquet("data/full/pool_probe.parquet").to_dicts()
rows = []
for r in probe:
    fac = word_to_address(r["factory"])
    if fac not in FACTORIES:
        continue
    venue, kind, fixed_fee = FACTORIES[fac]
    t0, t1 = word_to_address(r["token0"]), word_to_address(r["token1"])
    fee = fixed_fee if fixed_fee is not None else word_to_int(r["fee"])
    if None in (t0, t1, fee) or kind != r["kind"]:
        continue
    rows.append({"pool": r["pool"], "venue": venue, "kind": kind, "factory": fac,
                 "token0": t0, "token1": t1, "fee_ppm": fee})

pad = lambda a: a[2:].rjust(64, "0")
calls = []
for x in rows:
    if x["kind"] == "v2":
        calls.append(("eth_call", [{"to": x["factory"], "data": "0xe6a43905" + pad(x["token0"]) + pad(x["token1"])}, "latest"]))
    else:
        data = "0x1698ee82" + pad(x["token0"]) + pad(x["token1"]) + hex(x["fee_ppm"])[2:].rjust(64, "0")
        calls.append(("eth_call", [{"to": x["factory"], "data": data}, "latest"]))
res = batch(calls)
for x, got in zip(rows, res, strict=True):
    x["verified"] = word_to_address(got) == x["pool"]

df = pl.DataFrame(rows)
good = df.filter(pl.col("verified")).drop("verified")
good.write_parquet("data/full/pools.parquet")

n_all = len(probe)
print(f"emitters {n_all}; in-scope factory {df.height}; verified {good.height}")
print(good.group_by("venue").agg(pl.len().alias("pools")).sort("pools", descending=True))
sw = duckdb.sql("""select count(*) from read_parquet('data/full/*__logs__*.parquet')
  where right(topic0,8) in ('0159d822','5fbcca67')""").fetchone()[0]
cov = duckdb.sql("""select count(*) from read_parquet('data/full/*__logs__*.parquet') l
  where right(topic0,8) in ('0159d822','5fbcca67')
  and address in (select pool from read_parquet('data/full/pools.parquet'))""").fetchone()[0]
print(f"swap events: {sw:,} total, {cov:,} in verified in-scope pools ({100*cov/sw:.1f}%)")
