"""Write reports/milestone_3.md and reports/milestone_3_sample.json from data/full/atomic.parquet.

Every number in the report comes from this script. The verification sample is 20 random
atomic_arb (seeded, excluding the 5 largest), the 5 largest atomic_arb by gross profit, 20 random
near-misses (every other cycle that is not half of a sandwich), the 5 largest near misses, 10 random
arbs whose profit went to a third address, the 3 largest and 5 random sandwich closing halves, and
every atomic_arb that relies on netting a mirror pair of pool flows. Each sampled transaction is also re-checked
against its receipt fetched fresh from the node (independent of the cryo Parquet files): gas used,
effective gas price, and the start-token pool flow recomputed from the receipt's Swap logs.

Also sampled: 20 random and the 10 largest arbs that the last coverage step added (03e_coverage_steps.py,
which must have been run on the same data). Refuses to write the report while any cycle lacks its trace;
`--draft DIR` writes both files to DIR instead, for checking the script on provisional numbers.
"""

import json
import random
import sys
from datetime import date
from pathlib import Path

import polars as pl

from arb_attribution.atomic import split_path
from arb_attribution.pricing import ANCHORS, WETH, build_price_table, lookup
from arb_attribution.rpc import batch, call
from arb_attribution.swaps import (
    PANCAKE_V3_SWAP_TOPIC,
    V2_SWAP_TOPIC,
    V3_SWAP_TOPIC,
    V4_SWAP_TOPIC,
    decode_pancake_v3,
    decode_v2,
    decode_v3,
    decode_v4,
    normalise,
)

SEED = 20261227  # 20261222 to 20261226 were checked before later detector changes
D = Path("data/full")
V4_POOL_MANAGER = "0x000000000004444c5dc75cb358380d2e3de08a90"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"

OUT = Path(sys.argv[2]) if sys.argv[1:2] == ["--draft"] else Path("reports")
df = pl.read_parquet(D / "atomic.parquet")
n_untraced = df.filter(~pl.col("traced")).height
if n_untraced and OUT == Path("reports"):
    sys.exit(f"{n_untraced:,} cycles have no trace yet: run 03_detect_atomic.py --fetch-traces, or use --draft DIR")
steps = json.loads((D / "coverage_steps.json").read_text())
near_closed = steps["near_closed"]
assert steps["final"]["arbs"] == df.filter(pl.col("classification") == "atomic_arb").height, "rerun 03e"
arb = df.filter(pl.col("classification") == "atomic_arb")
is_sandwich = pl.col("classification").is_in(["sandwich_open", "sandwich_close"])
near = df.filter((pl.col("classification") != "atomic_arb") & ~is_sandwich)
closes = df.filter(pl.col("classification") == "sandwich_close").sort("gross_profit_eth", descending=True)
third = arb.filter(pl.col("profit_to") == "third_party")
window = json.loads(Path("config/window.json").read_text())
forks = pl.read_parquet(D / "fork_pools_all.parquet")
fork_ok = forks.filter(pl.col("status") == "admitted")
pan = pl.read_parquet(D / "pancake_v3_pools_all.parquet")
pan_ok = pan.filter(pl.col("status") == "admitted")
pan_own = pan_ok.filter(pl.col("venue") == "pancakeswap_v3")
missing = pl.read_parquet(D / "missing_venues.parquet")
pools = pl.concat([x.select("pool", "token0", "token1") for x in (pl.read_parquet(D / "pools.parquet"), fork_ok, pan_ok)])
pool_tokens = {r["pool"]: (r["token0"], r["token1"]) for r in pools.iter_rows(named=True)}
v4_tokens = {
    p: (t0, t1)
    for p, t0, t1 in pl.read_parquet(D / "v4_pools.parquet").select("pool", "token0", "token1").iter_rows()
}

# ---------------------------------------------------------------- sample
rng = random.Random(SEED)
largest = arb.sort("gross_profit_eth", descending=True, nulls_last=True).head(5)
rest = arb.filter(~pl.col("tx_hash").is_in(largest["tx_hash"].to_list()))  # no overlap
rand_pos = rng.sample(range(rest.height), 20)
rand_near = rng.sample(range(near.height), 20)
rand_third = rng.sample(range(third.height), 10)
rand_close = rng.sample(range(3, closes.height), 5)
before = pl.read_parquet(D / "steps/before.parquet").filter(pl.col("classification") == "atomic_arb")
previous = pl.read_parquet(D / "steps/step3.parquet").filter(pl.col("classification") == "atomic_arb")
found = arb.join(previous, on="tx_hash", how="anti").sort("gross_profit_eth", descending=True, nulls_last=True)
rand_new = rng.sample(range(10, found.height), 20)  # no overlap with the 10 largest
sample = pl.concat(
    [
        rest[rand_pos].with_columns(pl.lit("random_positive").alias("sample_group")),
        largest.with_columns(pl.lit("largest").alias("sample_group")),
        near[rand_near].with_columns(pl.lit("random_near_miss").alias("sample_group")),
        near.sort("gross_profit_eth", descending=True, nulls_last=True)
        .head(5)
        .with_columns(pl.lit("largest_near_miss").alias("sample_group")),
        third[rand_third].with_columns(pl.lit("third_party").alias("sample_group")),
        closes[[0, 1, 2, *rand_close]].with_columns(pl.lit("sandwich_close").alias("sample_group")),
        arb.filter(pl.col("negative_flow_ratio") > 0.01)
        .sort("gross_profit_eth", descending=True)
        .with_columns(pl.lit("relies_on_netting").alias("sample_group")),
        found[rand_new].with_columns(pl.lit("new_random").alias("sample_group")),
        found[:10].with_columns(pl.lit("new_largest").alias("sample_group")),
    ]
)

# Once a sample has been handed out for checking it is kept: a later label change must not reshuffle it.
pinned = Path(f"reports/milestone_3_sample_{SEED}.json")
if pinned.exists():
    keep = pl.DataFrame(
        [(i, r["sample_group"], r["tx_hash"]) for i, r in enumerate(json.loads(pinned.read_text()))],
        schema=["i", "sample_group", "tx_hash"], orient="row",
    )
    sample = keep.join(df, on="tx_hash", how="left", maintain_order="left").drop("i").select(sample.columns)
    assert sample["classification"].null_count() == 0

# token symbols / decimals for every token in the sampled paths
tokens = sorted({t for k in ("path_in", "path_out") for p in sample[k].to_list() for t in p})
res = batch(
    [("eth_call", [{"to": t, "data": "0x95d89b41"}, "latest"]) for t in tokens]
    + [("eth_call", [{"to": t, "data": "0x313ce567"}, "latest"]) for t in tokens]
)


def decode_symbol(word: str | None) -> str:
    if not word or word == "0x":
        return "?"
    b = bytes.fromhex(word[2:])
    if len(b) > 64:
        n = int.from_bytes(b[32:64], "big")
        return b[64 : 64 + n].decode(errors="replace") or "?"
    return b.rstrip(b"\0").decode(errors="replace") or "?"


sym = {t: decode_symbol(res[i]) for i, t in enumerate(tokens)}
dec = {t: (int(res[len(tokens) + i], 16) if res[len(tokens) + i] else 18) for i, t in enumerate(tokens)}

# ---------------------------------------------------------------- receipt recheck


def recheck(row: dict) -> tuple[str, str]:
    r = call("eth_getTransactionReceipt", [row["tx_hash"]])
    notes = []
    if int(r["gasUsed"], 16) != row["gas_used"]:
        notes.append("gas_used differs")
    if int(r["effectiveGasPrice"], 16) != row["gas_price"]:
        notes.append("gas price differs")
    flow = 0
    for lg in r["logs"]:
        if not lg["topics"]:  # anonymous (LOG0) event
            continue
        addr, topic = lg["address"].lower(), lg["topics"][0]
        if addr == V4_POOL_MANAGER and topic == V4_SWAP_TOPIC:
            pid = lg["topics"][1].lower()
            if pid not in v4_tokens or v4_tokens[pid][0] == v4_tokens[pid][1]:
                continue
            a0, a1, *_ = decode_v4(lg["data"])
            n0, n1, toks = -a0, -a1, v4_tokens[pid]
        elif addr in pool_tokens and topic in (V2_SWAP_TOPIC, V3_SWAP_TOPIC, PANCAKE_V3_SWAP_TOPIC):
            if topic == V2_SWAP_TOPIC:
                a0i, a1i, a0o, a1o = decode_v2(lg["data"])
                n0, n1 = a0i - a0o, a1i - a1o
            elif topic == V3_SWAP_TOPIC:
                n0, n1, *_ = decode_v3(lg["data"])
            else:
                n0, n1, *_ = decode_pancake_v3(lg["data"])
            toks = pool_tokens[addr]
        else:
            continue
        norm = normalise(n0, n1, *toks)
        if norm is None:
            continue
        t_in, t_out, a_in, a_out = norm
        flow += (a_out if t_out == row["start_token"] else 0) - (
            a_in if t_in == row["start_token"] else 0
        )
    if flow != row["pool_flow_start"]:
        notes.append(f"pool flow {flow} != {row['pool_flow_start']}")
    return ("ok" if not notes else "MISMATCH"), "; ".join(notes)


rows = []
for row in sample.iter_rows(named=True):
    status, note = recheck(row)
    st = row["start_token"]
    rows.append(
        {
            "sample_group": row["sample_group"],
            "tx_hash": row["tx_hash"],
            "etherscan": f"https://etherscan.io/tx/{row['tx_hash']}",
            "block_number": row["block_number"],
            "tx_index": row["tx_index"],
            "classification": row["classification"],
            "cycle_test": row["cycle_test"],
            "route": row["route"],
            "path_symbols": [sym[t] for t in row["path_tokens"]],
            "path_tokens": row["path_tokens"],
            "path_cycles": row["path_cycles"],
            "path_in": row["path_in"],
            "path_out": row["path_out"],
            "path_pools": row["path_pools"],
            "venues": row["venues"],
            "fees_ppm": row["fees_ppm"],
            "fork_legs_ignored": row["fork_legs_ignored"],
            "path_complete": not row["uncovered_out"] and not row["fork_legs_ignored"],
            "uncovered_in": row["uncovered_in"],
            "uncovered_out": row["uncovered_out"],
            "start_token": st,
            "start_symbol": sym[st],
            "gross_profit_start_units": int(row["gross_profit_start"]) / 10 ** dec[st],
            "gross_profit_eth": row["gross_profit_eth"],
            "gross_source": row["gross_source"],
            "profit_to": row["profit_to"],
            "profit_recipient": row["profit_recipient"],
            "sandwich_id": row["sandwich_id"],
            "sandwich_net_eth": row["sandwich_net_eth"],
            "executor_net_start_units": int(row["executor_net_start"]) / 10 ** dec[st],
            "priority_fee_eth": row["priority_fee_eth"],
            "coinbase_eth": row["coinbase_eth"],
            "weth_to_builder_eth": row["weth_to_builder_eth"],
            "paid_to_builder_eth": row["paid_to_builder_eth"],
            "base_fee_eth": row["base_fee_eth"],
            "fee_recipient": row["fee_recipient"],
            "tx_from": row["tx_from"],
            "tx_to": row["tx_to"],
            "receipt_recheck": status,
            "receipt_note": note,
        }
    )
(OUT / "milestone_3_sample.json").write_text(json.dumps(rows, indent=1))

# ---------------------------------------------------------------- summary numbers
counts = dict(df.group_by("classification").len().iter_rows())
gross_by_class = dict(
    df.group_by("classification").agg(pl.col("gross_profit_eth").sum()).iter_rows()
)


odd = near.filter(pl.col("classification") == "cycle_other_token_loss").sort(
    "gross_profit_eth", descending=True, nulls_last=True).row(0, named=True)
assert odd["tx_hash"].startswith("0x6e9cf635"), "the text below describes this transaction"
own = steps["own_liquidity"]
elsewhere = near.filter(pl.col("classification") == "cycle_profit_elsewhere")
n_elsewhere_before = steps["before"]["by_class"]["cycle_profit_elsewhere"][0]
n_elsewhere_sandwich = elsewhere.join(
    near.filter(pl.col("classification") == "cycle_loss").select("block_number", "tx_from", pl.col("tx_index").alias("ti")),
    on=["block_number", "tx_from"],
).filter(pl.col("ti") < pl.col("tx_index"))["tx_hash"].n_unique()


def cls(name: str) -> str:
    return f"{counts.get(name, 0):,} | {gross_by_class.get(name, 0.0):,.2f}"


sand = df.filter(is_sandwich)
partly = closes.filter(pl.col("sandwich_rule") == "round_trip")
partly_gain = (partly["gross_profit_eth"] * partly["sandwich_loss_ratio"].clip(0, 1)).sum()
whole = closes.filter(pl.col("sandwich_rule") != "round_trip")
sand_net = sand.filter(pl.col("sandwich_net_eth").is_not_null()).unique("sandwich_id")["sandwich_net_eth"]
burst = arb.filter(pl.col("block_number").is_in([26575458, 26575492, 26575498, 26575502, 26575507])).join(
    before, on="tx_hash", how="anti")
linked = df.filter(
    pl.col("sandwich_loss_ratio").is_not_null()
    & pl.col("classification").is_in(["atomic_arb", "sandwich_close"])
)
sand_sens = "\n".join(
    f"| {'any loss' if t == 0 else f'{100 * t:g}%'}{' (used)' if t == 0.1 else ''} | "
    f"{(x := linked.filter(pl.col('sandwich_loss_ratio') >= t)).height:,} | {x['gross_profit_eth'].sum():.2f} | "
    f"{linked.filter(pl.col('sandwich_loss_ratio') < t)['gross_profit_eth'].sum() + base_g:.2f} |"
    for base_g in [arb.filter(pl.col("sandwich_loss_ratio").is_null())["gross_profit_eth"].sum()]
    for t in (0.0, 0.01, 0.05, 0.1, 0.25, 0.5)
)
# arbs after an earlier opposite trade by the same sender in the same pool that was NOT a losing cycle
_s = pl.read_parquet(D / "swaps.parquet").select(
    "block_number", "tx_index", "tx_hash", "tx_from", "tx_to", "pool", "token_in", "token_out"
)
_l = _s.join(arb.select("tx_hash"), on="tx_hash", how="semi")
follow = pl.concat(
    [
        _l.join(
            _s,
            left_on=["block_number", "pool", k, "token_in", "token_out"],
            right_on=["block_number", "pool", k, "token_out", "token_in"],
            suffix="_e",
        )
        .filter((pl.col("tx_index_e") < pl.col("tx_index")) & (pl.col(k) != V4_POOL_MANAGER))
        .select("tx_hash")
        for k in ("tx_to", "tx_from")
    ]
).unique()
follow = arb.join(follow, on="tx_hash", how="semi")
q = arb.select(
    [pl.col("gross_profit_eth").quantile(x).alias(str(x)) for x in (0.5, 0.9, 0.99)]
).row(0)
gross_sorted = arb["gross_profit_eth"].drop_nulls().sort(descending=True)
total = gross_sorted.sum()
share = arb.with_columns(
    (pl.col("paid_to_builder_eth") / pl.col("gross_profit_eth")).alias("s")
).filter(pl.col("gross_profit_eth") > 0)["s"]
top_exec = (
    arb.group_by("tx_to")
    .agg(pl.len().alias("n"), pl.col("gross_profit_eth").sum().alias("g"))
    .sort("g", descending=True)
    .head(5)
)
n_swap_txs = pl.read_parquet(D / "swaps.parquet")["tx_hash"].n_unique()
multi = pl.read_parquet(D / "swaps.parquet").group_by("tx_hash").agg(pl.col("pool").n_unique())
n_multi = multi.filter(pl.col("pool") >= 2).height
n_ok = sum(r["receipt_recheck"] == "ok" for r in rows)
cand = df.filter(
    (pl.col("classification") == "atomic_arb")
    | (
        (pl.col("classification") == "cycle_other_token_loss")
        & (pl.col("executor_net_start") > 0)
    )
)
sens_rows = []
for tol in (0.0, 0.001, 0.01, 0.05, 0.10, float("inf")):
    sel = cand.filter(pl.col("other_loss_ratio") <= tol)
    sens_rows.append((tol, sel.height, sel["gross_profit_eth"].sum()))
sens_table = "\n".join(
    f"| {'no check' if t == float('inf') else f'{100 * t:g}%'}{' (used)' if t == 0.01 else ''}"
    f" | {n:,} | {g:.2f} |"
    for t, n, g in sens_rows
)
big = [r for r in rows if r["sample_group"] == "largest"]
big_other = sorted({sym[t] for r in big for t in r["path_in"] if t != r["start_token"]})
big_round_trip = sum(
    len(r["path_tokens"]) == 3 and r["path_tokens"][0] == r["path_tokens"][-1] == WETH == r["start_token"]
    for r in big
)
# cycles where the executor's balance overstates the pool flow (the handoff's balance-as-profit)
inflated = df.filter(pl.col("executor_net_eth") - pl.col("gross_profit_eth") > 1)
n_inflated, n_inflated_pool_loss = inflated.height, inflated.filter(pl.col("gross_profit_start") <= 0).height
inflated_excess = (inflated["executor_net_eth"] - inflated["gross_profit_eth"]).sum()
n_inflated_v4 = inflated.filter(pl.col("venues").list.contains("uniswap_v4")).height
n_pm_direct = df.filter(pl.col("tx_to") == V4_POOL_MANAGER).height
# Uniswap V4 contribution
swaps_all = pl.read_parquet(D / "swaps.parquet")
n_v4_swaps = swaps_all.filter(pl.col("venue") == "uniswap_v4").height
has_v4 = pl.col("venues").list.contains("uniswap_v4")
arb_v4 = arb.filter(has_v4)
arb_legacy = arb.filter(~has_v4)
arb_native = arb.filter(pl.col("has_native_eth_leg"))
arb_hooked = arb.filter(pl.col("has_hooked_leg"))
arb_unhooked = arb.filter(~pl.col("has_hooked_leg"))
n_multi_cycle = arb.filter(pl.col("path_cycles").list.len() > 1).height
n_reordered = arb.filter(~pl.col("strict_chain") & (pl.col("route") == "walk")).height
n_incomplete = arb.filter((pl.col("uncovered_out").list.len() > 0) | pl.col("fork_legs_ignored")).height
split = arb.filter(pl.col("route") == "split")
by_amount = arb.filter(pl.col("cycle_test") == "amount")
arb_pan = arb.filter(pl.col("venues").list.contains("pancakeswap_v3"))
lost = previous.join(df, on="tx_hash", how="anti")
relabelled = previous.join(df, on="tx_hash", how="semi").join(arb, on="tx_hash", how="anti").height
to_venue = arb.filter(pl.col("profit_to") == "third_party").join(
    missing.select(pl.col("address").alias("profit_recipient")), on="profit_recipient", how="semi")
passed_on = arb.filter((pl.col("profit_to") == "executor") & (pl.col("gross_source") == "pool_flow")
                       & (pl.col("executor_net_eth") < 0.99 * pl.col("gross_profit_eth")))
passed_eth = (passed_on["gross_profit_eth"] - passed_on["executor_net_eth"]).sum()
arb_fork = arb.filter(pl.col("has_fork_leg"))
n_fork_swaps = swaps_all.filter(pl.col("venue").str.starts_with("fork_")).height
# profit the pools paid out in WETH or a major stablecoin other than the start token (not in gross)
_flow = pl.concat(
    [
        swaps_all.select("tx_hash", pl.col(f"token_{x}").alias("token"), (sign * pl.col(f"amount_{x}").cast(pl.Float64)).alias("v"))
        for x, sign in (("in", -1), ("out", 1))
    ]
).filter(pl.col("token").is_in([WETH, *ANCHORS])).group_by("tx_hash", "token").agg(pl.col("v").sum())
_flow = _flow.join(arb.filter((pl.col("gross_source") == "pool_flow") & ~pl.col("fork_legs_ignored")).select("tx_hash", "block_number", "start_token"), on="tx_hash")
_flow = _flow.filter((pl.col("token") != pl.col("start_token")) & (pl.col("v") > 0))
_px = lookup(build_price_table(swaps_all.filter(~pl.col("venue").str.starts_with("fork_"))), _flow.select("token", "block_number").unique())
left_eth = (_flow.join(_px, on=["token", "block_number"]).select(pl.col("v") * pl.col("price_wei_per_unit") / 1e18).to_series().sum())
n_builder_exec = int(df["builder_is_executor"].sum())
netted = arb.filter(pl.col("negative_flow_ratio") > 0.01)
n_netted, netted_eth = netted.height, netted["gross_profit_eth"].sum()
agree = arb.filter(pl.col("gross_profit_start") == pl.col("executor_net_start")).height
min_total = arb.select(pl.min_horizontal("gross_profit_eth", "executor_net_eth")).to_series().sum()


def fmt(x: float | None, nd: int = 6) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def step_table() -> str:
    names = {"before": "Before (as checked on Etherscan)", "step1": "Step 1: cycles closed by amount (split routes)",
             "step2": "Step 2: also the fork pools",
             "step3": "Step 3: without partly reversed sandwiches",
             "final": "Final: also PancakeSwap V3"}
    out, last = [], None
    for k, label in names.items():
        s = steps[k]
        d = ("", "") if last is None else (f"{s['arbs'] - last['arbs']:+,}", f"{s['gross_eth'] - last['gross_eth']:+.2f}")
        out.append(f"| {label} | {s['cycles']:,} | {s['arbs']:,} | {d[0]} | {s['gross_eth']:.2f} | {d[1]} | {s['gross_eth_unhooked']:.2f} |")
        last = s
    return "\n".join(out)


def path(r: dict) -> str:
    s = " + ".join(" → ".join(c) for c in split_path(r["path_symbols"], r["path_cycles"]))
    if r["route"] == "split":
        hops: dict = {}
        for a, b in zip(r["path_in"], r["path_out"], strict=True):
            hops[a, b] = hops.get((a, b), 0) + 1
        s = "split: " + "; ".join(f"{sym[a]} → {sym[b]}" + (f" ×{n}" if n > 1 else "") for (a, b), n in hops.items())
    if r["fork_legs_ignored"]:
        s += " **(incomplete: fork legs left out)**"
    elif not r["path_complete"]:
        via = [", ".join(sym[t] for t in r[k]) or "?" for k in ("uncovered_in", "uncovered_out")]
        what = "incomplete: unlisted leg" if r["classification"] == "atomic_arb" else "pools do not balance:"
        s += f" **({what} {via[0]} ⇢ {via[1]})**"
    return s


def table(group: str) -> str:
    out = [
        "| # | tx | block | idx | class | path | venues (fee bp) | gross (start token) | gross ETH | paid to builder ETH | recheck |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate([r for r in rows if r["sample_group"] == group], 1):
        venues = ", ".join(v.replace("_", " ") + ("" if f is None else f" {f / 100:g}") for v, f in zip(r["venues"], r["fees_ppm"], strict=True))
        out.append(
            f"| {i} | [`{r['tx_hash'][:12]}…`]({r['etherscan']}) | {r['block_number']} | {r['tx_index']} | "
            f"{r['classification']} | {path(r)} | {venues} | "
            f"{r['gross_profit_start_units']:.6g} {r['start_symbol']} | {fmt(r['gross_profit_eth'])} | "
            f"{fmt(r['paid_to_builder_eth'])} | {r['receipt_recheck']} |"
        )
    return "\n".join(out)


report = f"""# Milestone 3: atomic arbitrage detector

Generated by `scripts/03b_report_atomic.py` on {date.today().isoformat()}. Window: blocks
{window['first_block']:,} to {window['last_block']:,}.

## Summary

**Headline: {counts.get('atomic_arb', 0):,} atomic arbitrages with {total:.2f} ETH gross profit**
(profit before any payment), across Uniswap V2, V3 and V4, SushiSwap V2, PancakeSwap V2 and V3, and
{fork_ok.height + pan_ok.height - pan_own.height:,} V2/V3-style pools of other factories.

| Step | Count |
|---|---:|
| Transactions with at least one in-scope swap | {n_swap_txs:,} |
| ... with swaps in at least 2 distinct pools | {n_multi:,} |
| ... whose swaps form a closed cycle, by count or by amount | {df.height:,} |
| ... of which the log order is itself a strict chain | {df['strict_chain'].sum():,} |

| Class of closed cycle | Count | Pool flow in the start token, ETH |
|---|---:|---:|
| **atomic_arb** | **{counts['atomic_arb']:,}** | **{total:,.2f}** |
| ... profit kept by the executor | {arb.height - third.height:,} | {total - third['gross_profit_eth'].sum():,.2f} |
| ... profit sent to a third address, nobody else lost | {third.height:,} | {third['gross_profit_eth'].sum():,.2f} |
| sandwich_close (looks like an arb, takes back an earlier loss) | {cls('sandwich_close')} |
| sandwich_open (the earlier loss) | {cls('sandwich_open')} |
| cycle_other_token_loss (near miss) | {counts.get('cycle_other_token_loss', 0):,} | not a profit, see below |
| cycle_profit_elsewhere (near miss: somebody outside the pools lost, or we cannot show nobody did) | {cls('cycle_profit_elsewhere')} |
| cycle_loss (near miss) | {cls('cycle_loss')} |
| cycle_external_inflow (near miss: executor gained, pools did not pay) | {cls('cycle_external_inflow')} |

`cycle_other_token_loss` has no ETH figure because its pool flow is one side of a trade. The sum would be
{gross_by_class['cycle_other_token_loss']:,.0f} ETH, of which {odd['gross_profit_eth']:,.0f} is one transaction, `{odd['tx_hash'][:10]}…`. That is not a price
error (the tokens are DAI and USDC): somebody flash-mints DAI, adds it to a fork pool as their own
liquidity, swaps about 100 million USDC against it at a skewed rate and takes the liquidity out again. The
swap is real, but mostly against their own money. For atomic arbs this was checked against the tokens the
V2/V3-style pools really paid out: {own['arbs']} arbs ({own['gross_eth']:.4f} ETH) have swaps that overstate it by more than
1% of the profit.

`cycle_profit_elsewhere` has {len(elsewhere)} rows ({n_elsewhere_before} before the coverage steps). In these the executor kept nothing,
and somebody outside the pools lost value or nobody could be shown to have received the profit.
{n_elsewhere_sandwich} of them follow a losing cycle by the same sender in the same block, so they are probably closing halves
of sandwiches; they are not counted as arbs either way.

There are fewer sandwich openings than closing halves because some openings are not closed cycles, and
because the openings of partly reversed sandwiches (see below) keep their own label.

- Gross profit per arb: median {q[0]:.6f} ETH, 90th percentile {q[1]:.6f}, 99th percentile {q[2]:.6f}.
- **Very heavy tail:** the 10 largest arbs hold {gross_sorted[:10].sum():.2f} ETH
  ({100 * gross_sorted[:10].sum() / total:.0f}% of the total); excluding them leaves {gross_sorted[10:].sum():.2f} ETH.
  {big_round_trip} of the 5 largest are WETH → token → WETH round trips across two pools of the same
  token; the non-start tokens in the 5 largest are {", ".join(big_other)}.
- Start token is WETH in {100 * (arb['start_token'] == WETH).mean():.1f}% of arbs; {arb['gross_profit_eth'].null_count()} arbs have an unpriced start token.
- Preliminary payment to builder (priority fee + direct ETH + WETH to the fee recipient): total
  {arb['paid_to_builder_eth'].sum():.4f} ETH; per arb, median share of gross {share.median():.2f};
  {int((share > 1).sum())} arbs paid more than their gross profit. The full split is milestone 4.
- Top executors (`tx.to`) by gross profit:

| tx.to | arbs | gross ETH |
|---|---:|---:|
""" + "\n".join(f"| `{r[0]}` | {r[1]:,} | {r[2]:.4f} |" for r in top_exec.iter_rows()) + f"""

**Sensitivity to the other-token loss tolerance:** cycles with positive pool flow that the executor
kept (plus the third-address arbs found at 1%), not counting sandwiches, kept as atomic_arb when the other tokens' negative
pool flows, net of their positive pool flows, are worth at most the tolerance times the profit.

| Tolerance | atomic arbs | gross ETH |
|---|---:|---:|
{sens_table}

## Coverage: split routes, fork pools and PancakeSwap V3 (added after the Etherscan checks)

The first versions missed two kinds of arbitrage before any near-miss check could see them. A route that
goes out through two pools and back through one does not have equal numbers of swaps in and out of each
token, and pools of factories outside the five named venues were not decoded.

| Detector | closed cycles | atomic arbs | change | gross ETH | change | gross ETH without hooked pools |
|---|---:|---:|---:|---:|---:|---:|
{step_table()}

{steps['step1']['untraced']} cycles exist only in the step 1 view (a fork leg unbalances them) and have no trace, so who kept their
profit is not confirmed there. They do not affect the later rows.

- **Split routes.** A transaction also counts as a cycle if the pools together took in no token on balance
  and paid out at least one. The test is exact. A 1% tolerance would add {near_closed['txs']} transactions
  ({near_closed['eth']:.2f} ETH), nearly all of it in two that were inspected and are not arbs: a sandwich half
  (`{near_closed['largest'][0][0][:10]}…`, {near_closed['largest'][0][1]:.1f} ETH) and a junk-token price (`{near_closed['largest'][1][0][:10]}…`, {near_closed['largest'][1][1]:.1f} ETH).
  {by_amount.height:,} arbs ({by_amount['gross_profit_eth'].sum():.2f} ETH) are found only this way.
- **Fork pools.** {forks.height:,} pools outside the five named venues (from
  {forks.filter(pl.col('status') != 'impostor')['factory'].drop_nulls().n_unique():,} other factories) made {forks['swap_events'].sum():,} swaps. An unknown
  factory vouches for its own pools, so a pool is admitted on evidence: in at least 95% of its transactions
  its Swap events must match real token transfers. {fork_ok.height:,} pools with {fork_ok['swap_events'].sum():,} events pass;
  {forks.filter(pl.col('status') == 'impostor').height} pools that falsely name Uniswap or another in-scope factory are rejected. Venues are labelled by
  factory address (`fork_…`), because most have no name we could confirm. {arb_fork.height:,} arbs
  ({arb_fork['gross_profit_eth'].sum():.2f} ETH) have a fork leg.
- **PancakeSwap V3 (added after the second Etherscan check).** Its Swap event has two extra fields, so it has
  its own topic and was never downloaded. {pan_own.height} pools confirmed by its factory made {pan_own['swap_events'].sum():,} swaps;
  {pan_ok.height - pan_own.height} pools of other factories use the same event and pass the test above. The step adds {found.height:,} arbs
  ({found['gross_profit_eth'].sum():.2f} ETH) and removes {lost.height} ({lost['gross_profit_eth'].sum():.4f} ETH): with
  the PancakeSwap leg visible, the decoded swaps no longer balance. Code review found that 9 of the 12 are
  probably real arbs with one more leg on a venue that is still missing. {relabelled} more changed class. {arb_pan.height:,} arbs ({arb_pan['gross_profit_eth'].sum():.2f} ETH) have a PancakeSwap V3 leg.
- **What is still missing.** `scripts/02h_find_missing_venues.py` searches the token transfers for contracts
  that take in one ERC20 token and pay out another for at least 20 different senders, in transactions that have
  a decoded swap (venues that pay in native ETH are not seen): {missing.height} remain that are not
  decoded (exchanges, but also routers and market makers). {missing['not_cycle'].sum():,} times one of them appears in a transaction
  with a decoded swap that is not a closed cycle; how many of those are arbs is unknown. {to_venue.height} arbs
  ({to_venue['gross_profit_eth'].sum():.3f} ETH) name one of them as the profit recipient, so their profit was probably traded on there.
- **The gain is concentrated:** {burst.height} of the added arbs, in 5 blocks (26575458 to 26575507), hold {burst['gross_profit_eth'].sum():.2f} ETH.
  Code review found that one contract (`0xc70ad21c…`) bought about 3,300 WETH above market in each of these blocks.
- Fork pools only set the price of tokens that trade nowhere else, so they do not move earlier valuations.
  PancakeSwap V3 trades do feed the price table, but the effect on earlier arbs is below 0.001 ETH in total.

## Sandwiches (fixed after verification)

An earlier version of this report claimed 196.42 ETH. Verification showed that most of it was the
closing half of sandwiches: a bot moves a pool at a loss, a victim trades, and the bot takes the
money back in a later transaction of the same block. Judged alone, the closing half is a closed cycle
with a large profit. These are now a class of their own. {whole.height:,} closing halves show
{whole['gross_profit_eth'].sum():.2f} ETH of pool flow, but together with their openings the bots made
**{sand_net.sum():.2f} ETH**. That is not atomic arbitrage and is not in the headline.

An arb is a closing half if, earlier in the same block, the same bot either made a losing cycle that
traded one of the same pools in the opposite direction, or made swaps that reverse every leg at a loss
smaller than the profit, and the loss is at least 10% of the profit.

**Partly reversed sandwiches (added after code review):** the bot may sell back into the victim's pool but
rebuy elsewhere, as in `0xa7a92a30…`. {partly.height:,} more arbs ({partly['gross_profit_eth'].sum():.2f} ETH) are closing halves because the same
sender traded one of their pools the other way earlier in the block, somebody else traded that pool in
between, and the sender's gain on the volume turned round, over all pools of the arb, is at least 10% of the
profit. What the sender had already sold back does not count again. Their whole profit is left out of the
headline to be cautious, although the turned-round volume explains only {partly_gain:.3f} ETH of it.

| Minimum loss, or round-trip gain | closing halves | their pool flow, ETH | atomic_arb total, ETH |
|---|---:|---:|---:|
{sand_sens}

{follow.height:,} atomic arbs ({follow['gross_profit_eth'].sum():.2f} ETH) follow an earlier opposite trade by the same
bot in the same pool and block that does not meet that test. They are kept. In some of them the earlier
trade was itself a profitable arb.

## Uniswap V4 (added after the first milestone 3 run)

The first run left out Uniswap V4, although {n_v4_swaps:,} of the window's {swaps_all.height:,} decoded swaps
are V4 swaps, more than any other venue. V4 is now in the registry (pool keys from every `Initialize`
event since the PoolManager's deployment) and the swap table. Native ETH is treated as WETH in the
token graph, and the executor's native ETH comes from traces (for every cycle: the PoolManager can
wrap its own ETH to pay a V2/V3 pool in WETH while the executor settles in native ETH). Profit kept as
ERC-6909 claims on the PoolManager counts for the executor (claims are redeemable 1:1), and the
PoolManager paying the fee recipient out of the executor's credit counts as a payment by the executor.
{n_pm_direct:,} cycles are sent straight to the PoolManager (`tx.to`), by EIP-7702 accounts; the
PoolManager is never part of the executor.

| atomic arbs | count | gross ETH |
|---|---:|---:|
| all | {arb.height:,} | {total:.2f} |
| with at least one V4 leg | {arb_v4.height:,} | {arb_v4['gross_profit_eth'].sum():.2f} |
| only V2/V3 venues, forks included | {arb_legacy.height:,} | {arb_legacy['gross_profit_eth'].sum():.2f} |
| with a native-ETH V4 leg | {arb_native.height:,} | {arb_native['gross_profit_eth'].sum():.2f} |
| with a leg in a V4 pool that has hooks | {arb_hooked.height:,} | {arb_hooked['gross_profit_eth'].sum():.2f} |
| **excluding hooked-pool legs** (conservative) | {arb_unhooked.height:,} | {arb_unhooked['gross_profit_eth'].sum():.2f} |

V4 swap amounts were checked against ERC20 Transfer logs in transactions with a single V4 swap
(`scripts/02d_validate_swaps.py`): pools without hooks match as well as V3 (about 99%); pools with
hooks match much less often (hooks can change the settled amounts), so arbs through hooked pools are
less certain. The {multi.filter(pl.col('pool') >= 2).height - df.height:,} multi-pool transactions that still do not close are a
mix of ordinary multi-hop trades and routes through venues that are still missing (Curve, Balancer,
and others with their own event formats); counts and profit remain a lower bound for the market.

## Method

See the docstring of `src/arb_attribution/atomic.py`. In short:

1. At least 2 swaps in at least 2 distinct pools.
2. The swaps form a closed token cycle in any order (balanced and connected), which accepts
   nested flash swaps whose logs appear inner-first; or, for split routes, the pools together lost at
   least one token and gained none. The handoff's literal strict-chain test is
   recorded too ({df['strict_chain'].sum():,} of {df.height:,} cycles pass it).
3. **Gross profit = pool flow** in the start token (what the cycle's pools paid out minus what they
   took in). The handoff's condition 3 (executor net balance change > 0, from ERC20 Transfer logs,
   ERC-6909 claims on the V4 PoolManager, and native ETH from traces for every cycle; executor =
   tx.from and tx.to together, minus the transaction's own pools and the PoolManager) is required as
   a confirmation.

**Deviation from HANDOFF.md:** the handoff measures profit as the executor's balance change. In
{n_inflated} cycles the executor's balance in the start token exceeds the pool flow by more than 1 ETH
(by {inflated_excess:,.1f} ETH in total), and in {n_inflated_pool_loss} of them the pools in the cycle
paid out no profit at all: the executor received the token from outside the swaps (for example a
loan repaid in native ETH). {n_inflated_v4} of them have a V4 leg; in the one inspected
(`0xaa8311f8…`), the PoolManager sends the executor 92.8 ETH that matches no swap and no claim burn,
most likely a V4 liquidity withdrawal in the same transaction. Pool flow cannot be inflated
that way, so it is the gross profit, and executor balance is only the confirmation; the
`executor_net_eth` column should not be read as profit.

**Profit sent to a third address (fix after verification):** when the executor kept nothing, the cycle
is still an arb if a balance sheet of every address (tokens, claims and native ETH) shows that nobody
outside the pools lost more than 1% of the profit. An unpriced loss disqualifies it.

**Out-of-scope legs (fix after code review):** when a route runs one leg through a venue outside
the registry, the in-scope legs either side of it show a large positive pool flow in one token and a
mirror-image negative one in another. The start token is therefore the largest positive pool flow
*that the executor kept*, and the other-token loss is the value of the other tokens' negative pool
flows *net of their positive pool flows*, so a mirror-image pair is not a loss but a one-sided net
trade is, whoever paid for it (solvers and aggregators settle other people's tokens, so the
executor's own balance cannot be used for this test). Only {n_netted} atomic arbs rely on this
netting (other tokens' negative flow above 1% of the profit before netting); they hold
{netted_eth:.2f} ETH. Part of their profit is made on a venue we do not decode, so for these gross profit is
what the executor received before paying the builder, plus what it passed on to addresses that only
gained, in the token worth most (`gross_source`). The
netting can only be fooled by a mispriced token, so these are worth a hand check.

`cycle_other_token_loss` is a mixed class. The small ones are mostly arbs whose uncovered leg cannot
be priced from the covered legs; the large ones are mostly lending positions being changed.

Pool flow and executor balance agree exactly in {agree:,} of {arb.height:,} atomic arbs. Taking the
smaller of the two for every arb gives {min_total:.2f} ETH instead of {total:.2f} ETH: a conservative
alternative, covering the case where a leg outside the registry consumed some of the start token.

Prices for non-WETH start tokens come from WETH swaps in earlier blocks, or for tokens with no WETH
trades (for example USDS) through their trades against USDC, USDT or DAI
(`src/arb_attribution/pricing.py`).

## Reconciliation checks (milestone 4)

Not applicable yet.

## Verification sample

A path marked "split" is a route that divides over several pools; it lists each hop once, with the number
of pools (×2), because no single walk uses every swap once. {split.height:,} arbs have such a route. In the others, "+" separates independent cycles in one transaction, and "incomplete" marks a path
with a leg on a venue we do not decode, so the listed swaps alone do not add up to a cycle. On near misses
"pools do not balance" can mean such a leg or a plain net trade. {n_multi_cycle:,} of the {arb.height:,} arbs have more
than one cycle, and {n_incomplete:,} have an incomplete path. In {n_reordered:,} arbs the swaps were not logged in path
order; until the Etherscan check (`reports/milestone_3_etherscan.md`) their paths were listed wrongly.

Seed `{SEED}`. Full details, including full pool and token addresses, fee recipient and payment
components, are in `reports/milestone_3_sample.json`.

**Automated receipt recheck:** {n_ok} of {len(rows)} sampled transactions match a receipt fetched fresh
from the node (gas used, effective gas price, and start-token pool flow recomputed from the receipt's
Swap logs). This checks the pipeline, not the classification: the classification is for the
verifier.

### 20 random arbs added by PancakeSwap V3

{table('new_random')}

### 10 largest arbs added by PancakeSwap V3

{table('new_largest')}

### 20 random atomic arbitrages

{table('random_positive')}

### 5 largest atomic arbitrages

{table('largest')}

### 10 random arbs whose profit went to a third address

{table('third_party')}

### Sandwich closing halves (3 largest and 5 random; not counted as arbs)

{table('sandwich_close')}

### 20 random near misses (cycles that are neither arbs nor sandwich halves)

{table('random_near_miss')}

### 5 largest near misses by pool flow (may repeat a row above)

{table('largest_near_miss')}

### Atomic arbitrages that rely on netting a mirror pair (all of them; may repeat a row above)

{table('relies_on_netting')}

## Known doubts

- **Coverage:** Curve, Balancer and every venue with its own Swap event format are still missing. The
  detector is only as complete as the registry.
- **Profit in several tokens:** gross profit counts the start token only. The pools paid out another
  {left_eth:.2f} ETH in WETH, USDC, USDT or DAI on arbs that start in a different token.
- **Thin prices:** a token that trades little can be overvalued. Code review found one such arb, `0xe3479860…`,
  recorded at 0.019 ETH when about 0.006 is right.
- **"Executor" is not always who keeps the profit:** in {passed_on.height:,} arbs marked `profit_to = executor` the sender and
  the called contract passed on more than 1% of the gross profit ({passed_eth:.2f} ETH in all) to an address other than
  the fee recipient. Milestone 4 must follow that money rather than read `profit_to`.
- **Payments through an intermediary:** a payment to the builder is recognised only when it goes
  straight to the fee recipient (or from the PoolManager). A bot that pays the builder through
  another contract is still found (nobody lost), but that payment is not counted as one.
- **V4 hooks:** amounts in pools with hooks are less reliable (see the V4 section); the
  conservative total excludes cycles with such a leg.
- **Sandwiches we cannot link:** halves in different blocks or sent from unrelated addresses are not
  recognised.
- **Builder as executor:** {n_builder_exec} cycles have the block's fee recipient as tx.from or tx.to;
  for those, payments to the fee recipient are internal transfers. They are flagged (`builder_is_executor`).
- **Fee recipient payments:** native ETH and WETH sent to the fee recipient are counted. Payments to
  a builder address that is not the block's fee recipient are not seen.
- **Tiny arbs:** the median arb is about {q[0]:.6f} ETH. Some of these may be leftover dust from
  aggregator routes rather than deliberate arbitrage; they barely move the totals.
- **Other-token loss tolerance** is 1% of the profit, not tuned; see the sensitivity table above.
- **Prices** for the {100 * (1 - (arb['start_token'] == WETH).mean()):.1f}% of arbs that do not start in
  WETH carry at least the pool fee in error, and more for thin tokens priced from little volume.
"""
(OUT / "milestone_3.md").write_text(report)
print(f"wrote {OUT}/milestone_3.md; receipt recheck {n_ok}/{len(rows)} ok")
for r in rows:
    if r["receipt_recheck"] != "ok":
        print("  MISMATCH", r["tx_hash"], r["receipt_note"])
