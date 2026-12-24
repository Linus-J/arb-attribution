"""Write reports/milestone_5.md, reports/milestone_5_sample.json and data/full/cexdex_summary.json (for 07a). Run 05a, 05b and 05c first.

Numbers are computed here, except those quoted from the two papers.
"""

import json
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl

from arb_attribution import cexdex as cd
from arb_attribution.pricing import WETH

D = Path("data/full")
t = pl.read_parquet(D / "cexdex.parquet")
dropped = pl.read_parquet(D / "cexdex_dropped.parquet")
offsets = pl.read_parquet(D / "cexdex_offsets.parquet")
blocks = pl.read_parquet(D / "block_split.parquet")
atomic = pl.read_parquet(D / "arb_split.parquet")
checks = json.loads((D / "cexdex_checks.json").read_text())
ids = json.loads(Path("reports/milestone_5_sample_ids.json").read_text())
PARTS = {"searcher_net_eth": "searcher (net)", "builder_share_eth": "builder", "proposer_share_eth": "proposer", "base_fee_eth": "base fee (burned)"}
PUSH_ETH, PUSH_LOSS, PUSH_LOW = 1000, 10_000, 500  # a "push": one transaction trades this much ETH and loses this many dollars against Binance
STATS = ["n_trades", "n_senders", "win", "median_gain_bp", "volume_usdt", "n_blocks", "rise_bp", "t", "win_low", "follower", "consistent", "class"]
raw = t.drop(STATS)
c = t.filter(pl.col("class") == "cex_dex")
f = t.filter("follower")
g, paid = pl.col("gross_eth"), pl.col("paid_to_builder_eth")
gross, ag = c["gross_eth"].sum(), atomic["gross_profit_eth"].sum()


def at(o: int) -> pl.Expr:
    """Gross gain in ETH if the hedge is valued `o` seconds after the block timestamp."""
    return pl.col("sold_usdt") * pl.col(f"gain_{o}") / 1e4 / pl.col("eth_usdt")


def pct(d: pl.DataFrame) -> str:
    return " | ".join(f"{100 * d[k].sum() / d['gross_eth'].sum():.1f}%" for k in PARTS)


def row(label: str, d: pl.DataFrame) -> str:
    x = d.filter(pl.col("class") == "cex_dex")
    return f"| {label} | {x['operator'].n_unique():,} | {x.height:,} | {x['gross_eth'].sum():.1f} | {x['paid_to_builder_eth'].sum():.1f} |"


# ---------------------------------------------------------------- sensitivity
base = row(f"**as reported** (t of at least {cd.MIN_T:g}, {cd.FOLLOW_SECONDS} s, gain above 0)", t)
sens = [base]
sens += [row(f"operator test: t of at least {x}", cd.classify(raw, min_t=x)) for x in (3, 4, 8, 12)]
sens += [row(f"operator test: compare with prices {x} s earlier", cd.classify(raw, seconds=x)) for x in (6, 24, 60)]
sens += [row(f"gain above {x} bp", cd.classify(raw, margin_bp=x)) for x in (1, 2, 5, 10)]
sens += [row(f"gain measured {abs(x)} s {'before' if x < 0 else 'after'} the block time", cd.classify(raw, gain=f"gain_{x}").with_columns(at(x).alias("gross_eth"))) for x in (-2, 2, 5)]
full = pl.concat([raw.select(dropped.columns), dropped])
costs = raw.select("tx_hash", "gross_eth", "paid_to_builder_eth")
for lim in (10, 50, 1e9):
    d = cd.classify(cd.drop_offsets(full, offsets, lim) if lim < 1e9 else full)
    d = d.with_columns(((pl.col("bought_usdt") - pl.col("sold_usdt")) / pl.col("eth_usdt")).alias("gross_eth")).join(
        costs.select("tx_hash", "paid_to_builder_eth"), on="tx_hash", how="left").with_columns(paid.fill_null(0))
    sens.append(row(f"tokens with a price gap up to {lim:g} bp" if lim < 1e9 else "no limit on the price gap of a token (payments of the added trades not counted)", d))
gwei = (paid * 1e9 / pl.col("gas_used")) >= 1
sens.append(row("both prices at most 60 s old", cd.classify(raw.filter(pl.col("price_age_s") <= 60))))
sens.append(row("both prices at most 10 s old", cd.classify(raw.filter(pl.col("price_age_s") <= 10))))
extra = {
    "also: one swap only": pl.col("n_swaps") == 1,
    "also: first in its pool and direction in the block": pl.col("first_in_pool"),
    "also: pays the builder at least 1 gwei per gas": gwei,
    "also: among the first 30 transactions of the block": pl.col("tx_index") < 30,
    "also: among the first 10 transactions of the block": pl.col("tx_index") < 10,
}
sens += [row(k, t.filter(v)) for k, v in extra.items()]
hand = t.filter((pl.col("n_swaps") == 1) & gwei & (pl.col("gain_0") > 0))
hand10 = hand.filter(pl.col("tx_index") < 10)
hand_rows = "\n".join(
    f"| {lab} | {d.height:,} | {d['gross_eth'].sum():.1f} | {100 * d['follower'].mean():.0f}% | {100 * d.filter('follower')['gross_eth'].sum() / d['gross_eth'].sum():.0f}% | {100 * d.filter(pl.col('class') == 'cex_dex').height / c.height:.0f}% |"
    for lab, d in (("one swap, gain above 0, at least 1 gwei per gas, first 10 of the block", hand10), ("the same anywhere in the block", hand)))

# ---------------------------------------------------------------- pushes
swaps = pl.read_parquet(D / "swaps.parquet")
net_eth = (pl.col("token_out") == WETH) * pl.col("amount_out").cast(pl.Float64) - (pl.col("token_in") == WETH) * pl.col("amount_in").cast(pl.Float64)
big = swaps.group_by("tx_hash").agg((net_eth.sum() / 1e18).alias("eth")).filter(pl.col("eth").abs() >= PUSH_LOW)
tokens = pl.read_parquet(D / "tokens.parquet")
base_of = dict(cd.match_tokens(tokens, D / "cex").select("token", "base").iter_rows())
dec = dict(tokens.select("token", "decimals").iter_rows())
dai = set(tokens.filter(pl.col("symbol") == "DAI")["token"])  # no Binance pair, taken as 1 dollar
prices = cd.Prices(D / "cex")
stamp = dict(blocks.select("block_number", "timestamp").iter_rows())
pushes, unpriced_big = [], 0
for (h,), d in swaps.join(big, on="tx_hash").group_by("tx_hash"):
    net: dict = {}
    for tok_in, a_in, tok_out, a_out in d.select("token_in", "amount_in", "token_out", "amount_out").iter_rows():
        net[tok_in] = net.get(tok_in, 0) - a_in
        net[tok_out] = net.get(tok_out, 0) + a_out
    n, idx, to = d.select("block_number", "tx_index", "tx_to").row(0)
    left = {k: v / 10 ** (dec.get(k) or 0) for k, v in net.items() if v}
    if any(k not in base_of and k not in dai for k in left):
        unpriced_big += abs(d["eth"][0]) >= PUSH_ETH
        continue
    loss = -sum(v * (1.0 if k in dai else float(prices.usdt(base_of[k], np.array([stamp[n]]))[0])) for k, v in left.items())
    if loss >= PUSH_LOSS:
        pushes.append({"block": n, "tx": h, "index": idx, "to": to, "eth": d["eth"][0], "loss": loss})
low = {x["block"] for x in pushes}  # with the lower limit
n_low = len(pushes)
pushes = sorted((x for x in pushes if abs(x["eth"]) >= PUSH_ETH), key=lambda x: x["block"])
in_push = {x["block"] for x in pushes}
near = in_push | {n + 1 for n in in_push}
calm, calm_f = c.filter(~pl.col("block_number").is_in(near)), f.filter(~pl.col("block_number").is_in(near))
low_f = f.filter(~pl.col("block_number").is_in(low | {n + 1 for n in low}))
near_c, near_a = c.filter(pl.col("block_number").is_in(near)), atomic.filter(pl.col("block_number").is_in(near))

# ---------------------------------------------------------------- hedge time and fees
OFF = (-60, -12, -6, -2, 0, 1, 2, 3, 5, 12, 30, 60, 300)
pub = t.filter(~pl.col("follower") & pl.col("public_contract"))
curve = "\n".join(f"| {o:+d} s | {f[f'gain_{o}'].median():.2f} | {f.select(at(o)).sum().item():.1f} | {c.select(at(o)).sum().item():.1f} | {pub[f'gain_{o}'].median():.2f} |" for o in OFF)
usd = sorted(cd.STABLES)
n_legs = (~pl.col("sold_symbol").str.to_uppercase().is_in(usd)).cast(pl.Int8) + (~pl.col("bought_symbol").str.to_uppercase().is_in(usd)).cast(pl.Int8)


def fees(d: pl.DataFrame, bp: float) -> float:
    """Total exchange fees in ETH for one hedge trade per side that is not a dollar token."""
    return d.select((n_legs * pl.col("sold_usdt") * bp / 1e4 / pl.col("eth_usdt")).sum()).item()


def net(d: pl.DataFrame, seconds: int, bp: float) -> float:
    """Searcher net in ETH with the hedge valued `seconds` after block time and a fee of `bp` per hedge trade."""
    return d.select(at(seconds).sum() - (paid + pl.col("base_fee_eth")).sum()).item() - fees(d, bp)


net_rows = "\n".join(
    f"| all trades of the same operators, hedged {when}, {f'{bp:g} bp per hedge trade' if bp else 'no exchange fee'} | {net(f, o, bp):.1f} | {net(calm_f, o, bp):.1f} |"
    for o, when in ((0, "at block time"), (2, "2 s later")) for bp in (0, 0.5, 1))
fee_rows = "\n".join(f"| {bp:g} bp | {fees(c, bp):.1f} | {c['searcher_net_eth'].sum() - fees(c, bp):.1f} | {f['searcher_net_eth'].sum() - fees(f, bp):.1f} | {calm_f['searcher_net_eth'].sum() - fees(calm_f, bp):.1f} |" for bp in (0, 0.5, 1, 2, 5))

# ---------------------------------------------------------------- results
CLASSES = {
    "cex_dex": "**CEX-DEX arbitrage**: operator follows Binance, trade has a gain", "follower_loss": "same operators, no gain at block time",
    "consistent": "operator does not follow Binance, but gains reliably", "unexplained_gain": "any other gain (luck, few trades, badly priced)", "other": "no gain"}
class_rows = "\n".join(
    f"| {lab} | {(d := t.filter(pl.col('class') == k)).height:,} | {d['operator'].n_unique():,} | {d['sold_usdt'].sum() / 1e6:.1f} | {d['gain_0'].median():.1f} | "
    + (f"{d['gross_eth'].sum():.1f}" if k in ("cex_dex", "follower_loss", "consistent") else "not meaningful") + f" | {d['paid_to_builder_eth'].sum():.1f} |" for k, lab in CLASSES.items())
pos_rows = "\n".join(
    f"| {lab} | {(d := f.filter((pl.col('tx_index') >= lo) & (pl.col('tx_index') < hi))).height:,} | {100 * d.height / f.height:.0f}% | {100 * (d['gain_0'] > 0).mean():.0f}% | {d['gross_eth'].sum():.1f} |"
    for lab, lo, hi in (("0 to 2", 0, 3), ("3 to 9", 3, 10), ("10 to 29", 10, 30), ("30 to 99", 30, 100), ("100 and later", 100, 10**6)))
top = c.group_by("operator").agg(pl.len().alias("n"), (pl.col("sold_usdt").sum() / 1e6).alias("vol"), g.sum(), paid.sum(), pl.col("searcher_net_eth").sum(),
                                 pl.col("win").first(), pl.col("t").first(), pl.col("fee_recipient").mode().first().alias("fr"),
                                 (pl.col("fee_recipient") == pl.col("fee_recipient").mode().first()).mean().alias("fs")).sort("gross_eth", descending=True)
label = {x["contract"]: f" ({x['name']})" for x in checks["published"]}
extra_data = dict(blocks.group_by("fee_recipient").agg(pl.col("extra_data").mode().first()).iter_rows())


def builder(a: str) -> str:
    s = bytes.fromhex(extra_data[a][2:]).decode(errors="ignore")
    return ("".join(ch for ch in s if ch.isascii() and ch.isprintable() and ch != "|").strip() or a[:10])[:32]


top_rows = "\n".join(
    f"| `{r['operator']}`{label.get(r['operator'], '')} | {r['n']:,} | {r['vol']:.1f} | {r['gross_eth']:.1f} | {100 * r['paid_to_builder_eth'] / r['gross_eth']:.0f}% | "
    f"{r['searcher_net_eth']:.1f} | {100 * r['win']:.0f}% | {r['t']:.0f} | {builder(r['fr'])} {100 * r['fs']:.0f}% |" for r in top.head(10).iter_rows(named=True))
excl = top.filter((pl.col("n") >= 100) & (pl.col("fs") >= 0.9))
b_all = c.group_by("fee_recipient").agg(pl.len(), g.sum(), paid.sum(), pl.col("builder_share_eth").sum()).sort("paid_to_builder_eth", descending=True).head(6)
builder_rows = "\n".join(f"| {builder(r[0])} | {r[1]:,} | {r[2]:.1f} | {r[3]:.1f} | {r[4]:.1f} |" for r in b_all.iter_rows())
SIZES = (("up to 0.0001", 0, 1e-4), ("0.0001 to 0.001", 1e-4, 1e-3), ("0.001 to 0.01", 1e-3, 1e-2), ("0.01 to 0.1", 1e-2, 0.1), ("0.1 to 1", 0.1, 1), ("over 1", 1, 1e9))
size_rows = "\n".join(f"| {lab} | {(d := c.filter((g > lo) & (g <= hi))).height:,} | {d['gross_eth'].sum():.1f} | {pct(d)} |" for lab, lo, hi in SIZES)
q_rows = "\n".join(f"| {lab} | " + " | ".join(f"{100 * (c[k] / c['gross_eth']).quantile(q):.1f}%" for q in (0.05, 0.25, 0.5, 0.75, 0.95)) + " |" for k, lab in PARTS.items())
one = c.filter(pl.col("n_swaps") == 1).with_columns(
    pl.col("venues").list.first().str.replace("fork_.*", "another exchange").alias("venue"),
    pl.when(pl.col("fees_ppm").list.first().is_in([100, 500, 3000, 10000])).then(pl.col("fees_ppm").list.first() / 10000).otherwise(None).alias("tier"))
venue_rows = "\n".join(
    f"| {r[0]} | {'other' if r[1] is None else f'{r[1]:g}%'} | {r[2]:,} | {r[3]:.1f} | {r[4]:.1f} | {100 * r[5]:.0f}% |" for r in one.group_by("venue", "tier").agg(
        pl.len(), (pl.col("sold_usdt").sum() / 1e6).alias("v"), g.sum(), (paid.sum() / g.sum()).alias("p")).sort("gross_eth", descending=True).head(10).iter_rows())
major = ["WETH", "WBTC", "CBBTC", *cd.STABLES]
is_major = pl.col("sold_symbol").str.to_uppercase().is_in(major) & pl.col("bought_symbol").str.to_uppercase().is_in(major)
eth_usd = pl.col("sold_base").is_in(["ETH"]) & pl.col("bought_symbol").str.to_uppercase().is_in(usd) | pl.col("bought_base").is_in(["ETH"]) & pl.col("sold_symbol").str.to_uppercase().is_in(usd)

early = pl.min_horizontal(at(-cd.FOLLOW_SECONDS).clip(0), g)  # part of the gain that was there at the earlier price
old, old_calm = c.select(early.sum()).item(), calm.select(early.sum()).item()
stale = c.filter(pl.col("price_age_s") > 60)
gw = c.filter(gwei)
first10 = c.filter(pl.col("tx_index") < 10)
wm = f.filter(pl.col("operator") == top["operator"][0])
wm_calm = calm_f.filter(pl.col("operator") == top["operator"][0])
# how much of what the followers' contracts did could be priced
mine = swaps.filter(pl.col("tx_to").is_in(f["operator"].unique().implode()))
n_mine = mine["tx_hash"].n_unique()
unl = mine.join(cd.milestone3_labels(D), on="tx_hash", how="anti")
n_label, two = n_mine - unl["tx_hash"].n_unique(), cd.net_trades(unl)
n_not_two = unl["tx_hash"].n_unique() - two.height
n_priced = f.filter(pl.col("tx_to") == pl.col("operator")).height
# the largest operator directly behind a push at the top of the block, and, for contrast, in the block after a push where it was not
second = c.filter((pl.col("operator") == top["operator"][0]) & (pl.col("tx_index") == 1) & pl.col("block_number").is_in(in_push)).sort("block_number")
top_push = {x["block"] for x in pushes if x["index"] == 0}
sec_blocks = second["block_number"].to_list()
sec_builder = second["fee_recipient"].unique().to_list()
assert set(sec_blocks) <= top_push and len(sec_builder) == 1
fixed = c.filter((pl.col("operator") == top["operator"][0]) & paid.is_between(7.4, 7.6))
assert fixed["block_number"].sort().to_list() == sec_blocks[:4]
missed = [n for n in sorted(top_push) if n not in sec_blocks and blocks.filter(pl.col("block_number") == n)["fee_recipient"][0] == sec_builder[0]]
assert len(missed) == 1
later = c.filter((pl.col("operator") == top["operator"][0]) & (pl.col("block_number") == missed[0] + 1) & (g > 0.5))
later_builder = later["fee_recipient"].unique().to_list()
assert len(later_builder) == 1
push_eth = sum(x["loss"] for x in pushes) / c["eth_usdt"].median()
regained = near_c["gross_eth"].sum() + near_a["gross_profit_eth"].sum()
calm_ag = ag - near_a["gross_profit_eth"].sum()
push_rows = "\n".join(
    f"| {x['block']} | {x['index']} | [`{x['tx'][:12]}…`](https://etherscan.io/tx/{x['tx']}) | `{x['to'][:12]}…` | {builder(blocks.filter(pl.col('block_number') == x['block'])['fee_recipient'][0])} | {x['eth']:+,.0f} | "
    f"{x['loss']:,.0f} | {c.filter(pl.col('block_number').is_in([x['block'], x['block'] + 1]))['gross_eth'].sum():.1f} | "
    f"{atomic.filter(pl.col('block_number').is_in([x['block'], x['block'] + 1]))['gross_profit_eth'].sum():.1f} |" for x in pushes)

# ---------------------------------------------------------------- for the write-up
def sens_row(r: str) -> dict:
    lab, ops, n, eth, _ = (x.strip().replace("**", "") for x in r.strip("| ").split("|"))
    return {"variant": lab, "operators": int(ops), "trades": int(n.replace(",", "")), "gross_eth": float(eth)}


(D / "cexdex_summary.json").write_text(json.dumps({
    "push_blocks": sorted(in_push), "push_and_next_blocks": sorted(near), "push_eth": PUSH_ETH, "push_loss_usd": sum(x["loss"] for x in pushes), "push_loss_eth": push_eth, "push_contracts": len({x["to"] for x in pushes}), "push_unpriced": unpriced_big, "push_unexplained_eth": push_eth - regained,
    "near_trades": near_c.height, "near_gross_eth": near_c["gross_eth"].sum(), "near_atomic_eth": near_a["gross_profit_eth"].sum(),
    "net": [{"trades": k, "blocks": w, "seconds": s, "bp": bp, "eth": net(d, s, bp)} for k, w, d in (("gain", "all", c), ("gain", "calm", calm), ("all", "all", f), ("all", "calm", calm_f))
            for s in (0, 2) for bp in (0, 0.5, 1)],
    "top_operator": top["operator"][0], "top_gross_eth": top["gross_eth"][0], "second_trades": second.height, "second_net_eth": second["searcher_net_eth"].sum(),
    "second_gross_eth": second["gross_eth"].sum(), "second_paid_eth": second["paid_to_builder_eth"].sum(), "already_there_eth": old, "already_there_calm_eth": old_calm,
    "first10_trades": first10.height, "first10_gross_eth": first10["gross_eth"].sum(), "placebo_followers": sum(x["pass"] for x in checks["placebo"][1:]), "placebo_shifts": len(checks["placebo"]) - 1,
    "sensitivity": [sens_row(r) for r in sens]}, indent=1))

# ---------------------------------------------------------------- sample
cols = ["tx_hash", "block_number", "tx_index", "timestamp", "tx_from", "tx_to", "operator", "class", "sold_symbol", "bought_symbol", "sold", "bought", "sold_raw", "bought_raw",
        "sold_decimals", "bought_decimals", "venues", "pools", "fees_ppm", "sold_usdt", "bought_usdt", "eth_usdt", "gain_-12", "gain_0", "gain_2", "gain_5", "gross_eth",
        "priority_fee_eth", "coinbase_eth", "paid_to_builder_eth", *PARTS, "fee_recipient", "t", "win"]
fresh = {x["tx_hash"]: x for x in checks["sample"]}
sample = [{"sample_group": k, "etherscan": f"https://etherscan.io/tx/{h}", **t.filter(pl.col("tx_hash") == h).select(list(dict.fromkeys(cols))).row(0, named=True)} for k in ("random", "largest") for h in ids[k]]
assert all(s["class"] == "cex_dex" for s in sample), "a sampled trade changed class"
Path("reports/milestone_5_sample.json").write_text(json.dumps(sample, indent=1))
sample_rows = "\n".join(
    f"| {s['sample_group']} | [`{s['tx_hash'][:12]}…`]({s['etherscan']}) | {s['block_number']} | {s['tx_index']} | {s['sold_raw'] / 10 ** s['sold_decimals']:.6g} {s['sold_symbol']} | "
    f"{s['bought_raw'] / 10 ** s['bought_decimals']:.6g} {s['bought_symbol']} | {s['gain_-12']:.1f} | {s['gain_0']:.1f} | {s['gross_eth']:.5f} | {s['paid_to_builder_eth']:.5f} |" for s in sample)
pl_real, *pl_shift = checks["placebo"]
moved = checks["moved"]
pub_rows = "\n".join(f"| {x['name']} | `{x['contract']}` | {x['trades']:,} | {'yes' if x['follower'] else 'no'} | {x['t']:.1f} | {100 * x['win']:.0f}% |" for x in checks["published"] if x["trades"])
bad_tokens = offsets.filter(pl.col("offset_bp").is_null() | (pl.col("offset_bp").abs() > cd.MAX_OFFSET_BP))
days = blocks.height * 12 / 86400

report = f"""# Milestone 5: CEX-DEX arbitrage

Generated by `scripts/05d_report_cexdex.py` on {date.today().isoformat()}. Window: blocks {blocks['block_number'].min():,} to {blocks['block_number'].max():,}. Amounts are in ETH
unless marked. "bp" is a hundredth of a percent.

**This is a heuristic.** The trade on the exchange is never seen. Profits are estimates at Binance prices, before
exchange fees.

## Summary

{c.height:,} trades by {c['operator'].n_unique()} operators look like CEX-DEX arbitrage, with an estimated {gross:.1f} ETH of gross profit. That is
{gross / ag:.1f} times the {ag:.1f} ETH of atomic arbitrage found in the same week. Without the pushed blocks described below and the ones right after, it is {calm['gross_eth'].sum():.0f} ETH
against {calm_ag:.0f} ETH, or {calm['gross_eth'].sum() / calm_ag:.1f} times.

| | ETH | share | atomic arbs, for comparison |
|---|---:|---:|---:|
""" + "\n".join(f"| {lab} | {c[k].sum():.1f} | {100 * c[k].sum() / gross:.1f}% | {100 * atomic[k].sum() / ag:.1f}% |" for k, lab in PARTS.items()) + f"""
| **gross** | **{gross:.1f}** | **100%** | |

- **Without a few pushed blocks, the searchers' net is small and uncertain.** In {len(pushes)} blocks somebody pushed the price with a very large losing trade. Those blocks and the
  ones right after hold {near_c.height} of the trades but {near_c['gross_eth'].sum():.0f} ETH ({100 * near_c['gross_eth'].sum() / gross:.0f}%) of the gross profit (see "Pushed blocks"). Outside them, with losing trades counted,
  the net is {net(calm_f, 0, 0):.0f} ETH if hedged at block time and {net(calm_f, 2, 0):.0f} ETH if hedged two seconds later. A fee of 1 bp per hedge trade makes both negative.
- **The searcher's {c['searcher_net_eth'].sum():.0f} ETH is an upper figure** for a hedge at block time: it counts only trades that show a gain, before exchange fees.

| Searcher net, ETH | all blocks | without the pushed blocks |
|---|---:|---:|
| trades with a gain, hedged at block time, no exchange fee | {net(c, 0, 0):.1f} | {net(calm, 0, 0):.1f} |
{net_rows}

- **One contract makes {100 * top['gross_eth'][0] / gross:.0f}% of the gross profit**: `{top['operator'][0]}`, which Wu et al. (2025) list as Wintermute. Over all its
  trades it nets {wm['searcher_net_eth'].sum():.1f} ETH, and {wm_calm['searcher_net_eth'].sum():.1f} ETH without the pushed blocks. All other
  operators together net {calm_f['searcher_net_eth'].sum() - wm_calm['searcher_net_eth'].sum():.1f} ETH outside the pushed blocks.
- **{second.height} trades bring {100 * second['searcher_net_eth'].sum() / c['searcher_net_eth'].sum():.0f}% of the searchers' {c['searcher_net_eth'].sum():.0f} ETH.** That contract made them directly behind a push, as the second transaction of the block, and paid the builder
  only {100 * second['paid_to_builder_eth'].sum() / second['gross_eth'].sum():.0f}% of their gross profit. For all trades found it is {100 * c['paid_to_builder_eth'].sum() / gross:.0f}%.
- **Much of the profit is not from a fresh move on Binance.** {old:.0f} ETH of the {gross:.0f} was already there at the prices {cd.FOLLOW_SECONDS} seconds earlier
  ({old_calm:.0f} of {calm['gross_eth'].sum():.0f} without the pushed blocks). These operators also trade back what somebody pushed.
- **The handoff's position rule does not fit.** {100 * first10.height / c.height:.0f}% of the trades, with {100 * first10['gross_eth'].sum() / gross:.0f}% of the gross profit, are among the first 10 transactions of a block.

## How a trade is recognised

1. The transaction's swaps net to one token sold and one bought, both traded on Binance, not both US dollar tokens, and
   milestone 3 gave it no label.
2. At the last Binance price before the block timestamp, what was bought is worth more than what was sold. The pool fee
   and price impact are already in the amounts, so the pool's price was off by more than its fee.
3. Its **operator follows Binance**. An operator is the called contract, or the sender if {cd.PUBLIC_SENDERS:,} or more addresses use the contract. For each
   operator the same trades are valued at the prices {cd.FOLLOW_SECONDS} seconds before the block. If they were worse then, by a margin that
   chance does not explain (t of at least {cd.MIN_T:g} over at least {cd.MIN_BLOCKS} blocks), the operator's trades are on average related to recent moves on Binance. This is
   shown for the operator, not for each trade. The median gain must also be above 0.

Rule 3 replaces the handoff's rules on position and payment. A gain alone proves little, since any user gains when the price
happens to move the right way. The payment rule would lose searchers that pay the builder little: trades paying at least 1 gwei per
gas are {100 * gw.height / c.height:.0f}% of the trades found, but {100 * gw['gross_eth'].sum() / gross:.0f}% of the gross profit. So the rule matters for the count more than for the total.

| Median gain, bp, if valued at | operators that follow Binance | their total, ETH | trades counted as arbitrage, ETH | users of public contracts |
|---|---:|---:|---:|---:|
{curve}

Times are relative to the block timestamp. The total in ETH peaks about two seconds after it, the median gain keeps rising slowly for a minute.
Trades through public contracts lose at every time, and move far less around the block time.

**Position in the block**, all trades of the followers:

| Position | trades | share | with a gain | gross |
|---|---:|---:|---:|---:|
{pos_rows}

**The handoff's rules without the operator test** find:

| Rules | trades | gross | made by followers | same, by gross | share of the {c.height:,} found |
|---|---:|---:|---:|---:|---:|
{hand_rows}

Their totals are inflated: most of the gross that is not made by followers comes from a few sandwich legs and partly decoded transactions.

## All priced trades

| Class | trades | operators | volume, M USDT | median gain, bp | gross | paid to builder |
|---|---:|---:|---:|---:|---:|---:|
{class_rows}

The third class probably holds more arbitrage: bots that trade back what somebody else pushed gain without following
Binance. It is not in the totals. In the last two classes, a few wrongly priced or partly decoded transactions
(sandwiches, for example) dominate the sum, so no total is given.

## Sensitivity

| Variant | operators | trades | gross | paid to builder |
|---|---:|---:|---:|---:|
{chr(10).join(sens)}

**Why these thresholds.** With prices shifted by 10 minutes to 2 hours, the highest t among about {pl_shift[0]['testable']} operators is {max(x['max_t'] for x in pl_shift):.1f}, so 5 rules out
chance. There is no clear gap between followers and others: {t.filter('follower').group_by('operator').agg(pl.col('t').first()).filter(pl.col('t') < 8).height} of the {f['operator'].n_unique()} have a t between 5 and 8. They are small, so the total changes little between 3 and 12. The gain margin matters more for the count than for the total. The
price-gap limit removes tokens that only share a symbol with a Binance asset, cannot be moved there or cannot be measured ({bad_tokens.height} tokens, among them
{', '.join(sorted(bad_tokens.filter(pl.col('offset_bp').is_not_null()).sort(pl.col('n_buy') + pl.col('n_sell'), descending=True)['symbol'].head(8).to_list()))}).

**Exchange fees**, with the hedge at block time. Trades against a dollar token need one hedge trade, others two. Large firms pay different fees, which are not public:

| Fee per hedge trade | total fees | searcher net, trades with a gain | searcher net, all trades of the followers | the same without the pushed blocks |
|---|---:|---:|---:|---:|
{fee_rows}

## Pushed blocks

A push is one transaction that trades at least {PUSH_ETH:,} ETH net and loses at least {PUSH_LOSS:,} dollars against Binance prices (DAI taken as 1 dollar). There are {len(pushes)}:

| Block | position | tx | contract | builder | ETH bought (+) or sold (-) | loss, USD | CEX-DEX gross, this and next block | atomic gross, same |
|---|---:|---|---|---|---:|---:|---:|---:|
{push_rows}

They lost {sum(x['loss'] for x in pushes) / 1e6:.2f} million dollars, about {sum(x['loss'] for x in pushes) / c['eth_usdt'].median():.0f} ETH. Arbitrage found in these and the next blocks made {near_c['gross_eth'].sum():.0f} ETH (CEX-DEX) and {near_a['gross_profit_eth'].sum():.0f} ETH (atomic, {100 * near_a['gross_profit_eth'].sum() / ag:.0f}% of
the week's total). Who owns the contracts on either side is not known. About {push_eth - regained:.0f} ETH of the loss is not accounted for. Pool fees, trades the detectors miss and arbitrage in later blocks
are possible reasons; none has been checked. Why somebody would trade this way is not known. {unpriced_big} other transactions of that size contain a token without a
Binance price and could not be judged. Smaller pushes exist: with a limit of {PUSH_LOW} ETH there are {n_low}, and the followers' net outside them is {low_f['searcher_net_eth'].sum():.1f} ETH
instead of {calm_f['searcher_net_eth'].sum():.1f}.

**Second place in the block.** In blocks {', '.join(map(str, sec_blocks))}, all built by {builder(sec_builder[0])}, the push is the first transaction
and `{top['operator'][0]}` (Wintermute in Wu et al.) the second. These {second.height} trades made {second['gross_eth'].sum():.1f} ETH gross, paid the builder {second['paid_to_builder_eth'].sum():.1f} ETH
({100 * second['paid_to_builder_eth'].sum() / second['gross_eth'].sum():.0f}%) and kept {second['searcher_net_eth'].sum():.1f} ETH.

- In the first {fixed.height}, it paid between {fixed['paid_to_builder_eth'].min():.5f} and {fixed['paid_to_builder_eth'].max():.5f} ETH each, on a gross profit between {fixed['gross_eth'].min():.1f} and {fixed['gross_eth'].max():.1f} ETH. No other arbitrage of this contract paid between 7.4 and 7.6 ETH.
- After the push in block {missed[0]}, its large trades came one block later, built by {builder(later_builder[0])}. The {later.height} with more than 0.5 ETH gross made {later['gross_eth'].sum():.1f} ETH and paid {later['paid_to_builder_eth'].sum():.1f} ETH, more than they made.

This suggests little competition for second place in those {second.height} blocks. The data cannot show why: a fixed limit on its bids and an arrangement with the builder would both fit.

## Who and where

| Operator (name in Wu et al.) | trades | volume, M USDT | gross | paid to builder | searcher net | trades with a gain | t | most used builder |
|---|---:|---:|---:|---:|---:|---:|---:|---|
{top_rows}

{excl.height} of the {top.filter(pl.col('n') >= 100).height} operators with 100 or more of these trades have at least 90% of them with one builder ({excl['gross_eth'].sum():.1f} ETH gross).

| Builder | trades | gross | paid by these trades | kept by the builder (allocation) |
|---|---:|---:|---:|---:|
{builder_rows}

Share of one trade's gross profit, each trade counted once:

| | 5% | 25% | median | 75% | 95% |
|---|---:|---:|---:|---:|---:|
{q_rows}

The extreme values come from very small gains, where fees are many times the profit.

| Gross profit | trades | gross | searcher | builder | proposer | base fee |
|---|---:|---:|---:|---:|---:|---:|
{size_rows}

Trades with one swap, by venue and pool fee (10 largest):

| Venue | fee | trades | volume, M USDT | gross | paid to builder |
|---|---:|---:|---:|---:|---:|
{venue_rows}

ETH against a dollar token makes {100 * c.filter(eth_usd)['gross_eth'].sum() / gross:.0f}% of the gross profit, pairs with a smaller token {100 * c.filter(~is_major)['gross_eth'].sum() / gross:.0f}%.

## Checks

The placebo rules out chance. It cannot show that an operator hedges on an exchange: trading with the trend, arbitrage between chains or filling
orders for users can also follow Binance.

| Check | Result |
|---|---|
| Operators that pass with the real prices | {pl_real['pass']} of {pl_real['testable']} with enough trades |
| Placebo: operators that pass with prices shifted by 10 minutes to 2 hours, {len(pl_shift)} shifts | {sum(x['pass'] for x in pl_shift)} |
| Tokens really moved outside the pools in the decoded amounts (WETH not checked) | {moved['sides_ok']:,} of {moved['sides_checked']:,}; the {moved['trades_bad']:,} trades that fail hold {moved['trades_bad_eth']:.1f} ETH |
| Sample: gain recomputed with prices from Binance's trade API (the same trades as the candles, so this tests the lookup) | {sum(abs(x['gain_bp'] - x['stored_bp']) < 0.01 for x in checks['sample'])} of {len(checks['sample'])} the same |
| Contracts published by Wu et al. that still trade here | see below |

The published list has {checks['n_published']} contracts from data up to March 2025; {len(checks['published'])} still swap in this window. It was not used to build the detector:

| Name | contract | priced trades | found | t | trades with a gain |
|---|---|---:|---|---:|---:|
{pub_rows}

Jinx is one of four searchers for which the paper reports no such price pattern either, and it left them out of its profit figures.

## Compared with published work

| | Heimbach et al. (2024) | Wu et al. (2025) | here |
|---|---|---|---|
| Swaps | exactly one | any number that nets to two tokens | any number that nets to two tokens |
| Private transaction | required | required | not checked: no mempool data |
| First in its pool and direction | required | at least one swap | not required, see Sensitivity |
| Payment to the builder | direct payment or 1 gwei | dropped, because it misses searchers tied to a builder | not required |
| Token on an exchange | required | required (Binance) | required (Binance), and the price must fit |
| Who trades | not used | known routers and bots excluded | statistical test of each operator |
| Gain against the exchange price | not used to detect | not used to detect | required |
| Value of the hedge | not estimated | middle price, best time per searcher, after exchange fees | last trade at block time, no fees |
| Error rate | none given | none given | none: no true labels exist. The placebo tests chance only |

Wu et al. report 7,203,560 arbitrages worth 233.8 million dollars in 19 months, about 32 dollars each. Here it is {c.height / days:,.0f} a day and
{(c['bought_usdt'] - c['sold_usdt']).sum() / c.height:.2f} dollars each. The two are not like for like: theirs covers 19 large searchers and is after base fees and exchange
fees, and they removed trades that did not cover their base fee. Here all operators count, before any fee.

Papers: L. Heimbach, V. Pahari, E. Schertenleib, *Non-Atomic Arbitrage in Decentralized Finance*, [arXiv:2401.01622](https://arxiv.org/abs/2401.01622).
F. Wu, D. Sui, T. Thiery, M. Pai, *Measuring CEX-DEX Extracted Value and Searcher Profitability: The Darkest of the MEV Dark
Forest*, [arXiv:2507.13023](https://arxiv.org/abs/2507.13023).

## Sample

20 random trades and the 5 largest, seed `{ids['seed']}`. More fields in `reports/milestone_5_sample.json`.

| Group | tx | block | position | sold | bought | gain 12 s earlier, bp | gain, bp | gross | to builder |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
{sample_rows}

## Known doubts

- **Selection:** counting only trades with a gain overstates the profit. The figure for all trades of the followers is given next to it.
- **Hedge:** the price is Binance's last trade. The spread, the effect of a large hedge on the price and exchange fees are not included. For small
  tokens this can be larger than the gain. {stale.height:,} of the trades ({stale['gross_eth'].sum():.1f} ETH) use a price more than a minute old. A trader may also hedge elsewhere, later or never.
- **Not only exchanges:** an operator that follows Binance may hedge on another chain or on-chain venue.
- **Mixed operators:** the test judges operators, not trades. A follower's other business (filling orders for users, for example) counts if it shows a gain.
- **Small operators** with fewer than {cd.MIN_BLOCKS} blocks cannot be tested and are left out, as are tokens without a Binance pair and swaps on exchanges not decoded (Curve,
  Balancer and others).
- **Coverage:** the followers' own contracts sent {n_mine:,} transactions with swaps. {n_priced:,} are priced here, {n_label:,} have a milestone 3 label,
  {n_not_two:,} do not net to two tokens, and the other {n_mine - n_priced - n_label - n_not_two:,} have a token without a usable Binance price or are dollar against dollar.
- **Builder and proposer shares** are the allocation of milestone 4, with its doubts: above all that a searcher and a builder may be one firm.
"""
Path("reports/milestone_5.md").write_text(report)
print("wrote reports/milestone_5.md")
