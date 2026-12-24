"""Probe every pool address that emitted a V2/V3 Swap in the window: factory, tokens, fee.
Writes data/full/pool_probe.parquet (raw eth_call results). Resumable only by rerun (cheap).
"""

import duckdb
import polars as pl

from arb_attribution.rpc import batch

SEL = {"factory": "0xc45a0155", "token0": "0x0dfe1681", "token1": "0xd21220a7", "fee": "0xddca3f43"}
V2_SWAP = "0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822"
V3_SWAP = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"

query = (
    f"select address, max(case when topic0 = '{V3_SWAP}' then 3 else 2 end) v "
    "from read_parquet('data/full/*__logs__*.parquet') "
    f"where topic0 in ('{V2_SWAP}','{V3_SWAP}') group by 1"
)
rows = duckdb.sql(query).fetchall()
pools = [r[0] for r in rows]
kind = {r[0]: ("v3" if r[1] == 3 else "v2") for r in rows}
print(len(pools), "pools")
calls = [
    ("eth_call", [{"to": p, "data": SEL[f]}, "latest"]) for p in pools for f in SEL
]
res = batch(calls)
out = {"pool": pools, "kind": [kind[p] for p in pools]}
for j, f in enumerate(SEL):
    out[f] = [res[i * len(SEL) + j] for i in range(len(pools))]
pl.DataFrame(out).write_parquet("data/full/pool_probe.parquet")
print(pl.DataFrame(out).head(3))
