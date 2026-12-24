"""Independent checks of the block accounting; writes data/full/block_checks.json and the pinned sample.

1. Balance: over a block, the fee recipient's ETH balance must change by revenue (plus the priority fees of its
   own transactions, plus withdrawals) minus what its own transactions sent and burned. Nothing in that sum
   is taken from the relays. Checked with eth_getBalance on 300 random blocks, 60 "onchain", 60 "local", the
   blocks where the fee recipient tipped itself, and every sampled block. It shows that no ETH income is
   missed or doubled. It cannot show that income is earned rather than a builder's own money going round, and
   a self-tip wrongly counted as revenue would cancel out (tests/test_blocks.py covers that rule).
2. Proposer: over a relay block, the proposer's balance should grow by exactly the relay value. Checked on 150
   random blocks where the builder's payment equals the relay value and 150 where it is smaller.
3. Relay: each sampled block is asked for again, by number, at a relay that reported it.

Sample: 20 random atomic arbs plus the 5 largest, seed SEED, kept in reports/milestone_4_sample_ids.json so
that later changes cannot reshuffle it. About 2,000 cheap RPC calls (about $0.02) and 25 relay requests.
"""

import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path

import duckdb
import polars as pl

from arb_attribution.rpc import batch

sys.path.insert(0, "scripts")
relays = import_module("04a_fetch_relays")

SEED = 20261228
D = "data/full"
IDS = Path("reports/milestone_4_sample_ids.json")
blocks = pl.read_parquet(f"{D}/block_split.parquet")
arb = pl.read_parquet(f"{D}/arb_split.parquet").sort("block_number", "tx_index")
rng = random.Random(SEED)
if not IDS.exists():
    top = arb.sort("gross_profit_eth", descending=True).head(5)["tx_hash"].to_list()
    rest = [h for h in arb["tx_hash"] if h not in top]
    IDS.write_text(json.dumps({"seed": SEED, "random": rng.sample(rest, 20), "largest": top}, indent=1))
ids = json.loads(IDS.read_text())
rng = random.Random(SEED + 1)
sampled = arb.filter(pl.col("tx_hash").is_in(ids["random"] + ids["largest"]))["block_number"].unique().to_list()
chosen = {*sampled, *rng.sample(blocks["block_number"].to_list(), 300)}
for source in ("onchain", "local"):
    chosen.update(rng.sample(blocks.filter(pl.col("payment_source") == source)["block_number"].to_list(), 60))
gap = pl.col("relay_value_wei") - pl.col("onchain_to_proposer_wei")
prop_blocks = sorted(n for f in (gap == 0, gap > 0) for n in rng.sample(blocks.filter(f)["block_number"].to_list(), 150))

con = duckdb.connect()
con.execute("set memory_limit='6GB'")
selftip = [r[0] for r in con.execute(f"""
    select distinct t.block_number from read_parquet('{D}/*__transactions__*.parquet') t
    join read_parquet('{D}/*__blocks__*.parquet') b on b.block_number = t.block_number and t.from_address = lower(b.author)
    where t.gas_price > b.base_fee_per_gas
""").fetchall()]
check = sorted(chosen | set(selftip))
row = {r["block_number"]: r for r in blocks.filter(pl.col("block_number").is_in(check + prop_blocks)).iter_rows(named=True)}
sent = {
    n: (int(tip), int(out))
    for n, tip, out in con.execute(f"""
        select t.block_number, sum(cast(gas_price - base_fee_per_gas as hugeint) * t.gas_used)::varchar,
               sum(cast(gas_price as hugeint) * t.gas_used
                   + case when success and to_address is distinct from from_address then cast(value_string as hugeint)
                     else 0 end)::varchar
        from read_parquet('{D}/*__transactions__*.parquet') t
        join read_parquet('{D}/*__blocks__*.parquet') b on b.block_number = t.block_number and t.from_address = lower(b.author)
        where t.block_number in ({','.join(map(str, check))}) group by 1
    """).fetchall()
}
calls = []
for n in check:
    a = row[n]["fee_recipient"]
    calls += [("eth_getBalance", [a, hex(n - 1)]), ("eth_getBalance", [a, hex(n)]), ("eth_getBlockByNumber", [hex(n), False])]
got = batch(calls, size=30)
balance = []
for i, n in enumerate(check):
    before, after, blk = got[3 * i : 3 * i + 3]
    r = row[n]
    own_tip, out = sent.get(n, (0, 0))
    wd = sum(int(w["amount"], 16) * 10**9 for w in blk.get("withdrawals", []) if w["address"].lower() == r["fee_recipient"])
    gap = int(after, 16) - int(before, 16) - (r["revenue_wei"] + own_tip + wd - out)
    balance.append({"block": n, "source": r["payment_source"], "fee_recipient": r["fee_recipient"], "gap_wei": str(gap),
                    "revenue_eth": r["revenue_wei"] / 1e18, "sampled": n in sampled,
                    "hash_ok": blk["hash"].lower() == r["block_hash"]})


assert all(x["hash_ok"] for x in balance), "a block hash differs from the node's"

# 2. the proposer's balance; its own transactions in the block are added back
own = dict(con.execute(f"""
    select block_number, sum(cast(gas_price as hugeint) * gas_used
           + case when success and to_address is distinct from from_address then cast(value_string as hugeint) else 0 end)::varchar
    from read_parquet('{D}/*__transactions__*.parquet')
    where (block_number, from_address) in ({",".join(f"({n}, '{row[n]['proposer_fee_recipient']}')" for n in prop_blocks)})
    group by 1
""").fetchall())
calls = []
for n in prop_blocks:
    p = row[n]["proposer_fee_recipient"]
    calls += [("eth_getBalance", [p, hex(n - 1)]), ("eth_getBalance", [p, hex(n)]), ("eth_getBlockByNumber", [hex(n), False])]
got = batch(calls, size=30)
proposer = []
for i, n in enumerate(prop_blocks):
    before, after, blk = got[3 * i : 3 * i + 3]
    p = row[n]["proposer_fee_recipient"]
    wd = sum(int(w["amount"], 16) * 10**9 for w in blk.get("withdrawals", []) if w["address"].lower() == p)
    grew = int(after, 16) - int(before, 16) - wd + int(own.get(n, 0))
    proposer.append({"block": n, "exact_payment": row[n]["relay_value_wei"] == row[n]["onchain_to_proposer_wei"],
                     "ok": grew == row[n]["relay_value_wei"], "off_eth": (grew - row[n]["relay_value_wei"]) / 1e18})


def ask(n: int) -> dict:
    r = row[n]
    if not r["relays"]:
        return {"block": n, "relay": None, "ok": None}
    name = r["relays"][-1]
    url = relays.RELAYS[name][0] + relays.PATH
    for x in relays.requests.get(url, params={"block_number": n}, timeout=30).json():
        if x["block_hash"].lower() == r["block_hash"]:
            return {"block": n, "relay": name, "ok": int(x["value"]) == r["relay_value_wei"]}
    return {"block": n, "relay": name, "ok": False}


with ThreadPoolExecutor(3) as ex:
    fresh = list(ex.map(ask, sampled))
Path(f"{D}/block_checks.json").write_text(json.dumps({"balance": balance, "relay": fresh, "proposer": proposer, "selftip": len(selftip)}, indent=1))
bad = [b for b in balance if abs(int(b["gap_wei"])) > 0]
print(f"balance: {len(balance) - len(bad)} of {len(balance)} blocks exact; hashes ok {all(b['hash_ok'] for b in balance)}")
for b in sorted(bad, key=lambda b: -abs(int(b["gap_wei"])))[:12]:
    print("  ", b["block"], b["source"], b["fee_recipient"], int(b["gap_wei"]) / 1e18, "revenue", round(b["revenue_eth"], 5))
for e in (True, False):
    x = [p for p in proposer if p["exact_payment"] is e]
    print("proposer balance grew by the relay value,", "payment equal" if e else "payment smaller", sum(p["ok"] for p in x), "of", len(x),
          [(p["block"], p["off_eth"]) for p in x if not p["ok"]][:6])
print("relay asked again:", sum(f["ok"] is True for f in fresh), "ok,", sum(f["ok"] is False for f in fresh), "wrong,",
      sum(f["ok"] is None for f in fresh), "without relay")
