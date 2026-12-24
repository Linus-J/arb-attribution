"""Write reports/milestone_6.md, its two figures, reports/milestone_6_sample.json, and used.parquet and left.parquet for 07a. Run 06a, 06b, 06c and 06e first."""

import json
from datetime import date
from pathlib import Path

import matplotlib
import numpy as np
import polars as pl

from arb_attribution.pools import V4_POOL_MANAGER
from arb_attribution.pricing import WETH

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, LogNorm

D, OUT, FIG = Path("data/full"), Path("data/full/sizing"), Path("reports/figures")
SEED = 20261231
INK, SOFT, GRID, BLUE, ORANGE = "#191919", "#666666", "#e6e6e6", "#257de0", "#f47230"
real, best = pl.col("real_eth"), pl.col("best_eth")

arbs = pl.read_parquet(D / "arb_split.parquet")
reasons = pl.read_parquet(OUT / "reasons.parquet")
loops = pl.read_parquet(OUT / "sized.parquet")
legs = pl.read_parquet(OUT / "legs.parquet")
path = pl.read_parquet(OUT / "loops.parquet")
quotes = json.loads((OUT / "quotes.json").read_text())
states = json.loads((OUT / "states.json").read_text())
quotes_ok = sum(q["quoted"] == q["simulated"] for q in quotes["quotes"])
unfunded = pl.read_parquet(OUT / "unfunded.parquet")["tx_hash"].unique()
total, total_eth = arbs.height, arbs["gross_profit_eth"].sum()

quotes_diff = max(abs(int(q["quoted"]) - int(q["simulated"])) for q in quotes["quotes"])

# ---------------------------------------------------------------- one row per arb
a = loops.group_by("tx_hash").agg(
    pl.col("block_number", "tx_index", "start_token").first(), pl.len().alias("n_loops"), pl.col("n_legs").sum(), pl.col("excluded").drop_nulls().first(),
    pl.col("verified").all(), pl.col("worst_error").max(), (pl.col("limit") == "window").any().fill_null(False).alias("at_edge"), (pl.col("limit") == "empty").any().fill_null(False).alias("empties"), pl.col("real_in", "best_in", "real_profit", "best_profit").sum())
a = a.join(arbs.select("tx_hash", "tx_to", "tx_from", "gross_profit_eth", pl.col("gross_profit_start").cast(pl.Float64), "gross_source", "venues"), on="tx_hash")
status = pl.when(pl.col("excluded").is_not_null()).then("excluded").when(~pl.col("verified")).then(pl.lit("not reproduced")).when(pl.col("tx_hash").is_in(unfunded.implode())).then(
    pl.lit("a pool held too few tokens for the best size")).when(pl.col("at_edge")).then(
    pl.lit("best size outside the known state")).when((pl.col("real_profit") <= 0) | ((pl.col("real_profit") / pl.col("gross_profit_start") - 1).abs() > 0.01)).then(
    pl.lit("profit of the swaps differs from the arb's gross profit")).otherwise(pl.lit("used")).alias("status")
a = a.with_columns(status).with_columns((pl.col("gross_profit_eth") / pl.col("gross_profit_start")).alias("eth_per_unit"))
u = a.filter(pl.col("status") == "used").with_columns(
    (pl.col("real_profit") * pl.col("eth_per_unit")).alias("real_eth"), (pl.max_horizontal("best_profit", "real_profit") * pl.col("eth_per_unit")).alias("best_eth"),
    (pl.col("real_in") / pl.col("best_in")).alias("size")).with_columns((real / best).alias("share"), (best - real).alias("missed"))
modelled = reasons.filter(pl.col("reason") == "ok")
assert a.height == modelled.height, "06a has not fetched every block"
edge_low = a.filter(pl.col("status") == "best size outside the known state")

# ---------------------------------------------------------------- repeated trades on one opportunity
route = path.sort("tx_hash", "pool").group_by("tx_hash").agg((pl.col("pool") + pl.col("zero_for_one").cast(pl.String)).sort().str.join("|").alias("route"))
u = u.join(route, on="tx_hash").sort("block_number", "tx_index")
u = u.with_columns(pl.len().over("block_number", "route").alias("n_same"), (pl.col("tx_index") == pl.col("tx_index").max().over("block_number", "route")).alias("last"))
left = u.filter("last")
pools = {h: set(zip(p, t, strict=True)) for h, p, t in path.group_by("tx_hash").agg("pool", "token_in").iter_rows()}
later: dict[int, list[tuple[int, set]]] = {}  # (pool, token paid in) of every atomic arb, modelled or not
for n, i, p, t in arbs.filter(pl.col("path_pools").list.len() == pl.col("path_in").list.len()).select("block_number", "tx_index", "path_pools", "path_in").iter_rows():
    later.setdefault(n, []).append((i, set(zip(p, t, strict=True))))
touch = [any(j > i and p & pools[h] for j, p in later[n]) for h, n, i in left.select("tx_hash", "block_number", "tx_index").iter_rows()]
left = left.with_columns(pl.Series("taken_later", touch))
rep = u.filter(pl.col("n_same") > 1)

u.drop("excluded").write_parquet(OUT / "used.parquet")  # for 07a
left.select("tx_hash", "missed", "taken_later").write_parquet(OUT / "left.parquet")

# ---------------------------------------------------------------- tables
r_rows = "\n".join(f"| {r} | {n:,} | {e:.1f} |" for r, n, e in reasons.group_by("reason").agg(pl.len(), pl.col("gross_profit_eth").sum()).sort("len", "reason", descending=[True, False]).iter_rows() if r != "ok")
s_rows = "\n".join(f"| {r} | {n:,} | {e:.1f} |" for r, n, e in a.group_by("status").agg(pl.len(), pl.col("gross_profit_eth").sum()).sort("len", "status", descending=[True, False]).iter_rows())
e = pl.col("error")
v_rows = "\n".join(f"| {v} | {n:,} | {100 * x:.1f}% | {100 * y:.2f}% | {100 * z:.2f}% |" for v, n, x, y, z in legs.group_by("venue").agg(
    pl.len(), (e == 0).fill_null(False).mean(), (e.abs() <= 1e-6).fill_null(False).mean().alias("b"), (e.abs() <= 1e-3).fill_null(False).mean().alias("c")).sort("len", "venue", descending=[True, False]).iter_rows())
n_exact, n_close = legs.filter(e == 0).height, legs.filter(e.abs() <= 1e-6).height


def group(label: str, d: pl.DataFrame) -> str:
    return (f"| {label} | {d.height:,} | {d['real_eth'].sum():.2f} | {100 * d['share'].median():.2f}% | {100 * d['share'].quantile(0.1):.1f}% | "
            f"{100 * (d['share'] > 0.99).mean():.0f}% | {100 * d['real_eth'].sum() / d['best_eth'].sum():.1f}% |")


SIZES = (("up to 0.0001", 0, 1e-4), ("0.0001 to 0.001", 1e-4, 1e-3), ("0.001 to 0.01", 1e-3, 1e-2), ("0.01 to 0.1", 1e-2, 0.1), ("over 0.1", 0.1, 1e9))
size_rows = "\n".join(group(lab, u.filter((best > lo) & (best <= hi))) for lab, lo, hi in SIZES)
v2 = {"uniswap_v2", "sushiswap_v2", "pancakeswap_v2"}
only_v2 = pl.col("venues").list.eval(pl.element().is_in(list(v2))).list.all()
kind_rows = "\n".join([group("only V2 style pools", u.filter(only_v2)), group("at least one V3 or V4 pool", u.filter(~only_v2)),
                       group("2 swaps", u.filter(pl.col("n_legs") == 2)), group("3 swaps", u.filter(pl.col("n_legs") == 3)), group("4 or more swaps", u.filter(pl.col("n_legs") >= 4))])
s = pl.col("size")
fit_rows = "\n".join(f"| {lab} | {(d := u.filter(c)).height:,} | {100 * d.height / u.height:.1f}% | {100 * d['share'].median():.2f}% | {d['missed'].sum():.2f} |" for lab, c in (
    ("less than half", s < 0.5), ("50% to 90%", (s >= 0.5) & (s < 0.9)), ("90% to 99%", (s >= 0.9) & (s < 0.99)), ("within 1%", (s >= 0.99) & (s <= 1.01)),
    ("1% to 10% too much", (s > 1.01) & (s <= 1.1)), ("over 10% too much", s > 1.1)))
who = u.with_columns(pl.when(pl.col("tx_to") == V4_POOL_MANAGER).then("tx_from").otherwise("tx_to").alias("tx_to")).group_by("tx_to").agg(pl.len().alias("n"), real.sum(), best.sum(), pl.col("share").median().alias("med"), pl.col("share").quantile(0.1).alias("p10"),
                              pl.col("size").median().alias("size")).sort("real_eth", descending=True)
who_rows = "\n".join(f"| `{r['tx_to']}` | {r['n']:,} | {r['real_eth']:.2f} | {100 * r['med']:.2f}% | {100 * r['p10']:.1f}% | {100 * r['real_eth'] / r['best_eth']:.1f}% | {100 * r['size']:.1f}% |" for r in who.head(10).iter_rows(named=True))
missed_top = left.sort("missed", descending=True)
miss_rows = "\n".join(
    f"| [`{r['tx_hash'][:12]}…`](https://etherscan.io/tx/{r['tx_hash']}) | {r['block_number']} | {r['tx_index']} | {r['real_eth']:.4f} | {r['best_eth']:.4f} | {r['missed']:.4f} | {100 * r['size']:.0f}% | "
    f"{'yes' if r['taken_later'] else 'no'} |" for r in missed_top.head(10).iter_rows(named=True))
tol = []
broken = legs.filter(pl.col("error").is_null())["tx_hash"].unique().implode()
for m in (0, 1e-9, 1e-6, 1e-4, 1e-2, np.inf):
    d = a.filter(pl.col("excluded").is_null() & ~pl.col("tx_hash").is_in(broken) & (pl.col("worst_error") <= m) & ~pl.col("at_edge") & ~pl.col("tx_hash").is_in(unfunded.implode())
                 & (pl.col("real_profit") > 0) & ((pl.col("real_profit") / pl.col("gross_profit_start") - 1).abs() <= 0.01))
    b = pl.max_horizontal("best_profit", "real_profit")
    x = d.with_columns((pl.col("real_profit") / b).alias("sh"), (pl.col("real_profit") * pl.col("eth_per_unit")).alias("r"), (b * pl.col("eth_per_unit")).alias("b"))
    tol.append(f"| {'no limit' if m == np.inf else f'{m:g}'} | {d.height:,} | {100 * x['sh'].median():.2f}% | {100 * x['sh'].quantile(0.1):.1f}% | {100 * x['r'].sum() / x['b'].sum():.1f}% |")
big = missed_top.row(0, named=True)
round_in = big["real_in"] / 1e18 if big["start_token"] == WETH else 0.0
round_text = f"The largest miss used exactly {round_in:g} ETH, a round number, which suggests a limit set by the trader.\n\n" if round_in and round_in == round(round_in) else ""
bp = pl.max_horizontal("best_profit", "real_profit")
nr = a.filter((pl.col("status") == "not reproduced") & (pl.col("real_profit") > 0) & (pl.col("best_profit") > 0)).with_columns((pl.col("real_profit") / bp).alias("sh"))
nr_legs = legs.join(a.filter(pl.col("status") == "not reproduced").select("tx_hash"), on="tx_hash", how="semi")
under, over = nr_legs.filter(e > 1e-6).height, nr_legs.filter(e < -1e-6).height
rnd = u.sample(20, seed=SEED).sort("block_number", "tx_index")
sample = pl.concat([rnd.with_columns(pl.lit("random").alias("group")), u.sort("best_eth", descending=True).head(5).with_columns(pl.lit("largest").alias("group"))])
units = {r[0]: r[1:] for r in pl.read_parquet(D / "tokens.parquet").select("token", "symbol", "decimals").iter_rows()}


def amount(x: float, token: str) -> str:
    sym, dec = units.get(token, (token[:8], 0))
    return f"{x / 10 ** dec:.6g} {sym}"


sample_rows = "\n".join(f"| {r['group']} | [`{r['tx_hash'][:12]}…`](https://etherscan.io/tx/{r['tx_hash']}) | {r['block_number']} | {amount(r['real_in'], r['start_token'])} | {amount(r['best_in'], r['start_token'])} | "
                        f"{r['real_eth']:.6f} | {r['best_eth']:.6f} | {100 * r['share']:.2f}% |" for r in sample.iter_rows(named=True))
Path("reports/milestone_6_sample.json").write_text(json.dumps([{**r, "etherscan": f"https://etherscan.io/tx/{r['tx_hash']}"} for r in sample.drop("route", "excluded").iter_rows(named=True)], indent=1))

# ---------------------------------------------------------------- figures
FIG.mkdir(exist_ok=True)
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": INK, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT,
                     "axes.edgecolor": GRID, "axes.spines.top": False, "axes.spines.right": False, "savefig.dpi": 160})


def title(ax: plt.Axes, main: str, sub: str) -> None:
    ax.set_title(main, loc="left", fontsize=12, fontweight="bold", color=INK, pad=26)
    ax.text(0, 1.03, sub, transform=ax.transAxes, fontsize=9, color=SOFT)


weth = u.filter(pl.col("start_token") == WETH)
x, y = np.log10(weth["best_in"].to_numpy() / 1e18), np.log10(weth["real_in"].to_numpy() / 1e18)
fig, ax = plt.subplots(figsize=(6.4, 6))
lim = (np.floor(min(x.min(), y.min())), np.ceil(max(x.max(), y.max())))
lim = (max(lim[0], -6), lim[1])
n_below = int((x < lim[0]).sum())
hb = ax.hexbin(x, y, gridsize=70, extent=(*lim, *lim), mincnt=1, norm=LogNorm(), cmap=LinearSegmentedColormap.from_list("blue", ["#cfe2f9", BLUE, "#0b2f5e"]), linewidths=0.2)
ax.plot(lim, lim, color=ORANGE, lw=1, zorder=0)
ax.text(lim[1] - 0.15, lim[1] - 0.75, "real = best", color=SOFT, ha="right", rotation=45, rotation_mode="anchor", fontsize=9)
ticks = np.arange(lim[0], lim[1] + 1, 2)
for f in (ax.set_xticks, ax.set_yticks):
    f(ticks, [f"{10.0 ** t:.{max(0, int(-t))}f}" for t in ticks])
ax.set(xlim=lim, ylim=lim, xlabel="Best input, ETH", ylabel="Real input, ETH")
ax.grid(color=GRID, lw=0.6)
ax.set_axisbelow(True)
ax.set_aspect("equal")
cb = fig.colorbar(hb, ax=ax, shrink=0.6, pad=0.02)
cb.outline.set_visible(False)
cb.set_label("Arbs per cell", color=SOFT)
cb.set_ticks([1, 10, 100], labels=["1", "10", "100"])
cb.ax.minorticks_off()
title(ax, "Most arbs are traded at almost the best size", f"{weth.height:,} atomic arbs that start and end in WETH, one week, log scales" + (f" ({n_below} smaller ones not shown)" if n_below else ""))
fig.savefig(FIG / "milestone_6_size.png", bbox_inches="tight")

fig, ax = plt.subplots(figsize=(7.2, 4.4))
FLOOR = 1e-6
miss = np.clip(1 - u["share"].to_numpy(), FLOOR, 1)
order = np.argsort(miss)
for w, col, lab in ((np.ones(u.height), BLUE, "each arb counted once"), (u["best_eth"].to_numpy(), ORANGE, "weighted by best profit")):
    cum = np.cumsum(w[order]) / w.sum()
    ax.step(miss[order], cum, where="post", color=col, lw=2, label=lab)
ax.set_xscale("log")
ax.set_xlim(FLOOR, 1)
ax.set_ylim(0, 1.01)
ax.set_xticks([1e-6, 1e-5, 1e-4, 1e-3, 1e-2, 1e-1, 1], ["0.0001%\nor less", "0.001%", "0.01%", "0.1%", "1%", "10%", "100%"])
ax.set_yticks([0, 0.25, 0.5, 0.75, 1], ["0%", "25%", "50%", "75%", "100%"])
ax.set(xlabel="Profit missed because of the size, share of the best possible profit", ylabel="Share of arbs (or of profit) missing at most this")
ax.grid(color=GRID, lw=0.6)
ax.legend(frameon=False, loc="lower right", labelcolor=INK)
title(ax, "How much profit was missed by trading the wrong size", f"{u.height:,} atomic arbs, one week")
fig.savefig(FIG / "milestone_6_missed.png", bbox_inches="tight")

# ---------------------------------------------------------------- report
share_all = u["real_eth"].sum() / u["best_eth"].sum()
report = f"""# Milestone 6: how close were atomic arbs to the best size?

Generated by `scripts/06d_report_sizing.py` on {date.today().isoformat()}. Same window as before. Amounts are in ETH unless marked.

For each arb, the pools are rebuilt as they were just before it. A simulator then finds the input that gives the largest profit on the same route.

## Summary

- **The typical arb is traded at the best size.** Half of all arbs make at least {np.floor(1e4 * 100 * u['share'].median()) / 1e4:.4f}% of the best possible profit, and {100 * (u['share'] > 0.99).mean():.0f}% of arbs make more than 99%.
- **One in ten makes less than {100 * u['share'].quantile(0.1):.1f}%**, one in a hundred less than {100 * u['share'].quantile(0.01):.0f}%.
- **By value, arbs made {100 * share_all:.1f}% of the best possible profit**: {u['real_eth'].sum():.1f} of {u['best_eth'].sum():.1f} ETH, each arb taken by itself. Counting only the last arb on each route, it is {100 * left['real_eth'].sum() / left['best_eth'].sum():.1f}%.
- **Little was really left.** Some of what one arb misses, the next one on the same route takes. After the last arb on each route, {left['missed'].sum():.2f} ETH remained, and
  {100 * left.filter('taken_later')['missed'].sum() / left['missed'].sum():.0f}% of that was in pools that a later atomic arb in the same block used in the same direction.
- **This covers {u.height:,} of {total:,} arbs**, with {u['gross_profit_eth'].sum():.1f} of {total_eth:.1f} ETH gross profit. The others cannot be modelled exactly (see "Coverage"), and may differ.

![Real against best input](figures/milestone_6_size.png)

![Profit missed because of the size](figures/milestone_6_missed.png)

## Results

| Real input as a share of the best | arbs | share of arbs | median share of best profit | profit missed |
|---|---:|---:|---:|---:|
{fit_rows}

Profit is flat around the best size, so a small error in size costs very little.

| Best possible profit | arbs | real profit | median share made | lowest tenth below | arbs making over 99% | share made, all together |
|---|---:|---:|---:|---:|---:|---:|
{size_rows}
| **Route** | | | | | | |
{kind_rows}

The ten contracts with the most profit here:

| Contract | arbs | real profit | median share made | lowest tenth below | share made, all together | median real/best input |
|---|---:|---:|---:|---:|---:|---:|
{who_rows}

## What was missed

Missed profit must not be added up over all arbs ({u['missed'].sum():.2f} ETH), because some opportunities are taken in several trades: {rep.height:,} arbs share block, pools and direction with
another one. The table therefore shows the last arb of each route. "Later arb" says whether a later atomic arb in the block used one of the same pools in the same direction.

| tx | block | position | real profit | best profit | missed | real/best input | later arb |
|---|---:|---:|---:|---:|---:|---:|---|
{miss_rows}

{round_text}The ten together make {100 * missed_top.head(10)['missed'].sum() / left['missed'].sum():.0f}% of the {left['missed'].sum():.2f} ETH left.

## Coverage

| Atomic arbs not modelled | arbs | gross profit |
|---|---:|---:|
{r_rows}
| **modelled** | **{modelled.height:,}** | **{modelled['gross_profit_eth'].sum():.1f}** |

| Of the modelled arbs | arbs | gross profit |
|---|---:|---:|
{s_rows}

An arb is modelled if it consists of loops from the start token back to it, where each swap passes its whole output on. Then one number, the input, sets the size. In {u['empties'].sum()} arbs the best
size takes everything a pool has left. Arbs with several
loops are used if the loops share no pool. Each loop is then sized on its own.
Profits in other tokens are turned into ETH at the price milestone 3 used for the same arb.

## Is the simulator right?

**Real trades.** Starting from the rebuilt pools, it is given the real input of every swap. Of {legs.height:,} swaps, it gives the real output exactly for {n_exact:,} ({100 * n_exact / legs.height:.1f}%) and within a millionth for
{n_close:,} ({100 * n_close / legs.height:.2f}%). Some traders ask for slightly less than the pool would give, which explains part of the rest.

| Exchange | swaps | exact | within a millionth | within a thousandth |
|---|---:|---:|---:|---:|
{v_rows}

**Pool states.** Matching outputs say little about liquidity beyond the traded prices. So each V3 and V4 style pool state was carried forward with the logged swaps and liquidity changes to the next
block for which the chain was asked about the same pool. {states['result'].get('same', 0):,} of {states['pairs']:,} comparisons agree exactly in price, liquidity and all ticks known in both
({states['pairs_without_common_ticks']} pairs have no such range, so only price and liquidity were compared). {states['pools_with_one_state']:,} of {states['pools']:,} pools were
needed in one block only and could not be compared.

**Sizes nobody traded.** For {len(quotes['quotes'])} random loops whose best input is more than 5% from the real one, the exchanges' own quoter contracts were asked for the output at the best input (for V2 pools: their
reserves and the fee formula). {quotes_ok} of {len(quotes['quotes'])} gave exactly the simulator's result{'' if not quotes_diff else f', the largest difference is {quotes_diff} of the smallest unit'}.

**Funds.** A few tokens change balances by themselves, so a V3 pool can hold less than its price implies. Pools were asked for their balance wherever the best size is more than 1% larger than
the real one. {unfunded.len()} arbs failed and are left out.

**How strict must the match be?** An arb is used if all its swaps are within a millionth. With other limits:

| Largest error allowed | arbs | median share made | lowest tenth below | share made, all together |
|---:|---:|---:|---:|---:|
{chr(10).join(tol)}

The {nr.height:,} arbs that were not reproduced are sized worse: their median share made is {100 * nr['sh'].median():.1f}%. In {under} of their {over + under} swaps outside the limit the trader received less than the pool would have
given. On V2 pools that can be a real loss, because the trader states the output, and not an error of the simulator. Leaving these arbs out makes the result look slightly better.

## Changes from the old code

`sizing/src/v3_pool.rs` is ported from [DEX-Arb-Analysis](https://github.com/Linus-J/DEX-Arb-Analysis). Fixed, with tests that show the old behaviour: the search for the next tick skipped the
current tick when moving down, and ticks outside the scanned window counted as constant liquidity. Also changed: the fee is stored per pool, all pool states come from the block before plus the
earlier transactions of the same block, and a swap stops at the same internal boundaries as Uniswap's own code, which matters for exact rounding.

## Known doubts

- **Same route only.** Splitting the trade over more pools, or another route, could have made more. "Best" means the best input for the route that was used.
- **Selection.** The arbs that are not modelled hold {100 * (1 - modelled['gross_profit_eth'].sum() / total_eth):.0f}% of the gross profit. They may be sized better or worse.
- **Successful arbs only.** Opportunities that nobody took, or that failed, do not show up.
- **Before costs.** Gas and the payment to the builder are not in the profit. Gas hardly depends on the size, so the best size stays almost the same.
- **The best size is known only afterwards.** A searcher may not know the exact pool state when sending the trade, for example if others trade first.

## Sample

20 random arbs and the 5 with the largest best profit, seed `{SEED}`. For arbs with several loops, inputs are added up. More fields in `reports/milestone_6_sample.json`.

| Group | tx | block | real input | best input | real profit | best profit | share made |
|---|---|---:|---:|---:|---:|---:|---:|
{sample_rows}
"""
Path("reports/milestone_6.md").write_text(report)
print("wrote reports/milestone_6.md")
