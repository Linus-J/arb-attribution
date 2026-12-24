"""Admit V2/V3-style pools of other factories; write data/full/fork_pools.parquet.

Uses only data on disk. Input: every pool in pool_probe.parquet that is not in pools.parquet (02b).
An unknown factory vouches for its own pools, so asking it proves nothing. A pool is admitted on
evidence instead: in at least FORK_MIN_MATCH of its transactions, its Swap events must be backed by the
tokens that really moved in and out of it (ERC20 Transfer logs; see pools.transfer_match). Rejected in any case: a pool that names
one of the in-scope factories but was not confirmed by it (an impostor), and a pool without two tokens.
Pools that do not answer token0()/token1() get their tokens from their transfers.

fee_ppm is what a V3-style pool reports from fee(), and is null for V2-style pools. Some forks use other
units, so it is a label only; the detector never uses fees.
"""

from collections import Counter, defaultdict

import duckdb
import polars as pl

from arb_attribution.pools import (
    FACTORIES,
    FORK_MIN_MATCH,
    fork_venue,
    infer_tokens,
    transfer_match,
    word_to_address,
    word_to_int,
)
from arb_attribution.swaps import V2_SWAP_TOPIC, V3_SWAP_TOPIC, decode_v2, decode_v3

TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
D = "data/full"

known = set(pl.read_parquet(f"{D}/pools.parquet")["pool"])
probe = [r for r in pl.read_parquet(f"{D}/pool_probe.parquet").iter_rows(named=True) if r["pool"] not in known]
con = duckdb.connect()
con.execute("create table u (pool varchar)")
con.executemany("insert into u values (?)", [[r["pool"]] for r in probe])
events: dict = defaultdict(lambda: defaultdict(list))
n_events: Counter = Counter()
for pool, tx, topic, data in con.execute(f"""
    select address, transaction_hash, topic0, data from read_parquet('{D}/*__logs__*.parquet')
    where topic0 in ('{V2_SWAP_TOPIC}', '{V3_SWAP_TOPIC}') and address in (select pool from u)
""").fetchall():
    if topic == V2_SWAP_TOPIC:
        a0i, a1i, a0o, a1o = decode_v2(data)
        net = a0i - a0o, a1i - a1o
    else:
        net = decode_v3(data)[:2]
    events[pool][tx].append(net)
    n_events[pool] += 1
moved: dict = defaultdict(lambda: defaultdict(list))
seen: dict = defaultdict(Counter)
for tx, token, frm, to, data in con.execute(f"""
    select transaction_hash, address, frm, too, data from (
      select transaction_hash, address, '0x' || right(topic1, 40) frm, '0x' || right(topic2, 40) too, data
      from read_parquet('{D}/*__logs__*.parquet') where topic0 = '{TRANSFER}' and length(data) = 66)
    where frm in (select pool from u) or too in (select pool from u)
""").fetchall():
    for pool, sign in ((frm, -1), (to, 1)):
        if tx in events.get(pool, {}):
            moved[pool][tx].append((token, sign * int(data, 16)))
            seen[pool][token] += 1

rows, why = [], Counter()
for r in probe:
    pool, factory = r["pool"], word_to_address(r["factory"])
    t0, t1 = word_to_address(r["token0"]), word_to_address(r["token1"])
    inferred = None in (t0, t1)
    if inferred:
        t0, t1 = infer_tokens(seen[pool]) or (None, None)
    match = 0.0 if t0 is None else transfer_match(events[pool], moved[pool], t0, t1)
    status = (
        "impostor" if factory in FACTORIES
        else "no_tokens" if t0 is None
        else "admitted" if match >= FORK_MIN_MATCH
        else "no_match"
    )
    why[status, "pools"] += 1
    why[status, "events"] += n_events[pool]
    fee = word_to_int(r["fee"]) if r["kind"] == "v3" else None
    rows.append({"pool": pool, "venue": fork_venue(factory), "kind": r["kind"], "factory": factory,
                 "token0": t0, "token1": t1, "fee_ppm": fee if fee is not None and fee < 10**6 else None,
                 "tokens_inferred": inferred, "match": match, "swap_events": n_events[pool], "status": status})
df = pl.DataFrame(rows, infer_schema_length=None, schema_overrides={"fee_ppm": pl.UInt32})
df.write_parquet(f"{D}/fork_pools_all.parquet")
good = df.filter(pl.col("status") == "admitted")
good.drop("status").write_parquet(f"{D}/fork_pools.parquet")
print(f"{df.height:,} pools outside the in-scope venues, {df['swap_events'].sum():,} swap events")
for s in ("admitted", "no_match", "impostor", "no_tokens"):
    print(f"  {s}: {why[s, 'pools']:,} pools, {why[s, 'events']:,} events")
print("  admitted with inferred tokens:", good.filter("tokens_inferred").select("pool", "swap_events").rows())
print("admitted pools and events by threshold:", {
    t: (x.height, x["swap_events"].sum()) for t in (0.5, 0.8, 0.9, 0.95, 0.99, 1.0)
    for x in [df.filter((pl.col("match") >= t) & (pl.col("status") != "impostor"))]})
print("factories (pools, events, admitted pools, admitted events):")
f = df.group_by("factory").agg(
    pl.len(), pl.col("swap_events").sum(), (pl.col("status") == "admitted").sum().alias("ok"),
    pl.col("swap_events").filter(pl.col("status") == "admitted").sum().alias("ok_ev"),
).sort("swap_events", descending=True)
for r in f.head(12).iter_rows():
    print("  ", *r)
print("largest rejected:", df.filter(pl.col("status") != "admitted").sort("swap_events", descending=True)
      .head(8).select("pool", "status", pl.col("match").round(3), "swap_events").rows())
