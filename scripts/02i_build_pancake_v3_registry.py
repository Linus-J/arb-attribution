"""Registry of the pools that emit PancakeSwap V3's Swap event; write data/full/pancake_v3_pools.parquet.

Each emitter in data/full/pancake_v3_swaps (01d) is asked for its factory, tokens and fee, about 1,200
eth_call in all. A pool is venue "pancakeswap_v3" if it names PANCAKE_V3_FACTORY and that factory returns
the same address from getPool; like the official Uniswap pools, it is then admitted. Other emitters are
treated like the pools of any unknown factory (see 02g): their Swap events must match real token transfers.
The match is recorded for every pool.
"""

from collections import Counter, defaultdict

import duckdb
import polars as pl

from arb_attribution.pools import (
    FORK_MIN_MATCH,
    PANCAKE_V3_FACTORY,
    fork_venue,
    transfer_match,
    word_to_address,
    word_to_int,
)
from arb_attribution.rpc import batch
from arb_attribution.swaps import decode_pancake_v3

TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
D = "data/full"
SEL = {"factory": "0xc45a0155", "token0": "0x0dfe1681", "token1": "0xd21220a7", "fee": "0xddca3f43"}

con = duckdb.connect()
logs = con.execute(f"select address, transaction_hash, data from read_parquet('{D}/pancake_v3_swaps/*.parquet')").fetchall()
events: dict = defaultdict(lambda: defaultdict(list))
n_events: Counter = Counter()
for pool, tx, data in logs:
    events[pool][tx].append(decode_pancake_v3(data)[:2])
    n_events[pool] += 1
pools = sorted(events)
got = batch([("eth_call", [{"to": p, "data": d}, "latest"]) for p in pools for d in SEL.values()])
info = {p: dict(zip(SEL, got[4 * i : 4 * i + 4], strict=True)) for i, p in enumerate(pools)}
pad = lambda a: a[2:].rjust(64, "0")
rows = []
for p in pools:
    r = info[p]
    rows.append({"pool": p, "kind": "v3", "factory": word_to_address(r["factory"]), "token0": word_to_address(r["token0"]),
                 "token1": word_to_address(r["token1"]), "fee_ppm": word_to_int(r["fee"]), "swap_events": n_events[p]})
claim = [r for r in rows if r["factory"] == PANCAKE_V3_FACTORY and r["token0"] and r["token1"] and r["fee_ppm"] is not None]
back = batch([
    ("eth_call", [{"to": PANCAKE_V3_FACTORY, "data": "0x1698ee82" + pad(r["token0"]) + pad(r["token1"]) + f"{r['fee_ppm']:064x}"}, "latest"])
    for r in claim
])
confirmed = {r["pool"] for r, w in zip(claim, back, strict=True) if word_to_address(w) == r["pool"]}

con.execute("create table u (pool varchar)")
con.executemany("insert into u values (?)", [[p] for p in pools])
moved: dict = defaultdict(lambda: defaultdict(list))
for tx, token, frm, to, data in con.execute(f"""
    select transaction_hash, address, frm, too, data from (
      select transaction_hash, address, '0x' || right(topic1, 40) frm, '0x' || right(topic2, 40) too, data
      from read_parquet('{D}/*__logs__*.parquet') where topic0 = '{TRANSFER}' and length(data) = 66)
    where frm in (select pool from u) or too in (select pool from u)
""").fetchall():
    for pool, sign in ((frm, -1), (to, 1)):
        if tx in events.get(pool, {}):
            moved[pool][tx].append((token, sign * int(data, 16)))
for r in rows:
    ok = None not in (r["token0"], r["token1"])
    r["match"] = transfer_match(events[r["pool"]], moved[r["pool"]], r["token0"], r["token1"]) if ok else 0.0
    r["venue"] = "pancakeswap_v3" if r["pool"] in confirmed else fork_venue(r["factory"])
    impostor = r["factory"] == PANCAKE_V3_FACTORY and r["pool"] not in confirmed
    r["status"] = "impostor" if impostor else "admitted" if r["pool"] in confirmed or r["match"] >= FORK_MIN_MATCH else "no_match"
df = pl.DataFrame(rows, infer_schema_length=None, schema_overrides={"fee_ppm": pl.UInt32})
df.write_parquet(f"{D}/pancake_v3_pools_all.parquet")
df.filter(pl.col("status") == "admitted").drop("status").write_parquet(f"{D}/pancake_v3_pools.parquet")
print(df.group_by("venue", "status").agg(pl.len().alias("pools"), pl.col("swap_events").sum()).sort("swap_events", descending=True).rows())
print("rejected:", df.filter(pl.col("status") != "admitted").sort("swap_events", descending=True).head(8)
      .select("pool", "factory", "swap_events", pl.col("match").round(3), "status").rows())
