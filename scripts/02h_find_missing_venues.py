"""Which contracts behave like exchanges but are not decoded? Uses only data on disk.

A contract behaves like an exchange in a transaction if it takes in one ERC20 token and pays out a
different one (net, from Transfer logs). Contracts that do so for many different senders, and are neither
a registered pool nor the V4 PoolManager, are candidates. Routers and bots pass tokens through and net to
zero, so they mostly drop out; user wallets and market makers trade for few senders or in few token pairs.
Ranked by the number of transactions that also have a decoded swap but are not a closed cycle, because
that is where arbs could be hiding. Limits: only transactions with a decoded swap are searched, and a
venue that pays one side in native ETH is missed, because only ERC20 transfers are read. Writes data/full/missing_venues.parquet.
"""

import duckdb
import polars as pl

from arb_attribution.pools import V4_POOL_MANAGER

D = "data/full"
T = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
con = duckdb.connect()
con.execute("set memory_limit='12GB'")
con.execute(f"""
create table known as
  select pool a from read_parquet('{D}/pools.parquet') union select pool from read_parquet('{D}/fork_pools.parquet')
  union select pool from read_parquet('{D}/pancake_v3_pools.parquet')
  union select '{V4_POOL_MANAGER}' union select '{WETH}' union select '0x' || repeat('0', 40)
""")
# transactions with a decoded swap, and whether the detector sees a cycle
con.execute(f"""
create table tx as
  select s.tx_hash h, any_value(s.tx_from) f, any_value(s.tx_to) t, max(a.tx_hash is not null) cyc,
         max(coalesce(a.classification, '') = 'atomic_arb') arb
  from read_parquet('{D}/swaps.parquet') s left join read_parquet('{D}/atomic.parquet') a using (tx_hash) group by 1
""")
con.execute(f"""
create table mv as
  select l.transaction_hash h, l.address tok, '0x' || right(topic1, 40) f, '0x' || right(topic2, 40) t,
         cast('0x' || substr(data, 36, 15) as ubigint)::hugeint * 18446744073709551616
           + cast('0x' || right(data, 16) as ubigint)::hugeint v  -- low 124 bits, exact
  from read_parquet('{D}/*__logs__*.parquet') l join tx on tx.h = l.transaction_hash
  where topic0 = '{T}' and length(data) = 66 and topic1 <> topic2
""")
con.execute("""
create table net as
  select h, a, tok, sum(v) v from (select h, t a, tok, v from mv union all select h, f, tok, -v from mv)
  where a not in (select a from known) group by 1, 2, 3 having sum(v) <> 0
""")
rows = con.execute("""
  with x as (select h, a, count(*) filter (v > 0) i, count(*) filter (v < 0) o from net group by 1, 2)
  select x.a, count(*) txs, count(distinct tx.f) senders, count(*) filter (not cyc) not_cycle,
         count(*) filter (arb) in_arbs, count(*) filter (cyc and not arb) in_near_misses
  from x join tx on tx.h = x.h
  where i > 0 and o > 0 and x.a <> tx.f and x.a <> coalesce(tx.t, '')
  group by 1 having count(distinct tx.f) >= 20 order by not_cycle desc
""").fetchall()
df = pl.DataFrame(rows, schema=["address", "txs", "senders", "not_cycle", "in_arbs", "in_near_misses"], orient="row")
df.write_parquet(f"{D}/missing_venues.parquet")
print(f"{df.height:,} candidate contracts; transactions (with overlap): {df['txs'].sum():,}")
for r in df.head(30).iter_rows():
    print("  ", *r)
