"""How much atomic_arb profit is the closing half of a multi-transaction position (a sandwich)?

An arb is flagged when an EARLIER transaction in the SAME block with the same tx.to (or the same
sender) traded one of its pools in the opposite direction. For each flagged group the pool flow of
all its transactions is added up: that is what the bot really made. Writes data/full/sandwich.parquet.
"""

import json
from collections import defaultdict
from pathlib import Path

import polars as pl

from arb_attribution.pricing import WETH, build_price_table, lookup

D = "data/full"
a = pl.read_parquet(f"{D}/atomic.parquet")
s = pl.read_parquet(f"{D}/swaps.parquet").select(
    "block_number", "tx_index", "tx_hash", "tx_from", "tx_to", "pool", "token_in", "token_out",
    "amount_in", "amount_out")
cyc = a.filter(pl.col("classification").is_in(["atomic_arb", "cycle_profit_elsewhere"]))
legs = s.join(cyc.select("tx_hash"), on="tx_hash", how="semi")
pairs = []
for key in ("tx_to", "tx_from"):
    pairs.append(
        legs.join(s, left_on=["block_number", "pool", key, "token_in", "token_out"],
                  right_on=["block_number", "pool", key, "token_out", "token_in"], suffix="_e")
        .filter(pl.col("tx_index_e") < pl.col("tx_index"))
        .select("tx_hash", "tx_hash_e")
    )
pairs = pl.concat(pairs).unique()
earlier = defaultdict(set)
for h, e in pairs.iter_rows():
    earlier[h].add(e)

need = pl.DataFrame({"tx_hash": sorted(set(earlier) | {e for v in earlier.values() for e in v})})
flow: dict = defaultdict(lambda: defaultdict(int))
for h, ti, to, x, y in s.join(need, on="tx_hash", how="semi").select(
        "tx_hash", "token_in", "token_out", "amount_in", "amount_out").iter_rows():
    flow[h][ti] -= x
    flow[h][to] += y
info = {r["tx_hash"]: r for r in cyc.iter_rows(named=True) if r["tx_hash"] in earlier}
q = pl.DataFrame(sorted({(t, info[h]["block_number"]) for h in earlier for x in {h} | earlier[h] for t in flow[x]}),
                 schema=["token", "block_number"], orient="row")
price = {(t, b): p for t, b, p in lookup(build_price_table(pl.read_parquet(f"{D}/swaps.parquet")), q)
         .select("token", "block_number", "price_wei_per_unit").iter_rows()}
rows = []
for h, es in earlier.items():
    tot: dict = defaultdict(int)
    for x in {h} | es:
        for t, v in flow[x].items():
            tot[t] += v
    b = info[h]["block_number"]
    val = sum(v * (1.0 if t == WETH else price.get((t, b)) or 0) for t, v in tot.items()) / 1e18
    rows.append({"tx_hash": h, "classification": info[h]["classification"], "tx_to": info[h]["tx_to"],
                 "gross_eth": info[h]["gross_profit_eth"], "group_eth": val,
                 "weth_net_eth": tot.get(WETH, 0) / 1e18, "earlier": sorted(es)})
r = pl.DataFrame(rows).sort("gross_eth", descending=True, nulls_last=True)
r.write_parquet(f"{D}/sandwich.parquet")
arb = a.filter(pl.col("classification") == "atomic_arb")
f = r.filter(pl.col("classification") == "atomic_arb")
total, bad = arb["gross_profit_eth"].sum(), f["gross_eth"].sum()
print(f"atomic_arb: {arb.height} / {total:.2f} ETH; closing legs: {f.height} / {bad:.2f} ETH; "
      f"remaining: {arb.height - f.height} / {total - bad:.2f} ETH")
print(f"value of the flagged groups taken together: {f['group_eth'].sum():.3f} ETH")
rest = arb.join(f, on="tx_hash", how="anti").sort("gross_profit_eth", descending=True, nulls_last=True)
print("largest remaining:", [(h[:12], round(g, 3)) for h, g in rest.select("tx_hash", "gross_profit_eth").head(8).iter_rows()])
for x in r.head(14).iter_rows(named=True):
    print(x["tx_hash"][:12], x["classification"][:14], x["tx_to"][:10], f"gross {x['gross_eth']:.4f} group {x['group_eth']:.4f} wethnet {x['weth_net_eth']:.4f} n_earlier {len(x['earlier'])}")
sample = {x["tx_hash"]: x["sample_group"] for x in json.loads(Path("reports/milestone_3_sample.json").read_text())}
print("flagged in sample:", [(h[:12], sample[h]) for h in r["tx_hash"] if h in sample])

# opening halves of flagged groups that are labelled cycle_loss
loss = a.filter(pl.col("classification").is_in(["cycle_loss", "sandwich_open"]))
opened = {e for es in f["earlier"] for e in es}
lo = loss.filter(pl.col("tx_hash").is_in(list(opened)))
print(f"cycle_loss + sandwich_open: {loss.height} / {loss['gross_profit_eth'].sum():.2f} ETH, of which openings of flagged "
      f"arbs: {lo.height} / {lo['gross_profit_eth'].sum():.2f} ETH")
own = f.filter(pl.col("earlier").list.eval(pl.element().is_in(loss["tx_hash"].to_list())).list.any())
print(f"flagged atomic_arb with a losing opening (should be only those under the 10% threshold): {own.height} / {own['gross_eth'].sum():.2f} ETH gross, "
      f"{own['group_eth'].sum():.3f} ETH as groups")

# every linked pair should have somebody else's trade in one of the closing half's pools
# between the first opening transaction and the close
first = {r["tx_hash"]: r for r in s.filter(pl.col("tx_hash").is_in(a["sandwich_id"].drop_nulls().unique().to_list()))
         .group_by("tx_hash").agg(pl.col("tx_index").first()).iter_rows(named=True)}
closes = a.filter(pl.col("classification") == "sandwich_close")
by_block = {k[0]: v for k, v in s.join(closes.select("block_number").unique(), on="block_number", how="semi")
            .partition_by("block_number", as_dict=True).items()}
between = 0
for x in closes.iter_rows(named=True):
    o = first[x["sandwich_id"]]
    between += by_block[x["block_number"]].filter(
        pl.col("tx_index").is_between(o["tx_index"], x["tx_index"], closed="none")
        & pl.col("pool").is_in(x["path_pools"]) & (pl.col("tx_from") != x["tx_from"])).height > 0
net = a.filter(pl.col("sandwich_id").is_not_null()).unique("sandwich_id")["sandwich_net_eth"]
print(f"sandwich pairs with another sender's trade in between: {between} of {closes.height}; "
      f"group net {net.sum():.2f} ETH, smallest {net.min():.6f}")
