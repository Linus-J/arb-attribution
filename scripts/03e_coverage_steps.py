"""What each step changes: run the detector five ways and compare. Never downloads traces.

  before  named venues only, cycles by swap count (the detector as verified on Etherscan, 7f9cbe7)
  step1   named venues only, cycles by swap count or by amount (split routes)
  step2   as step 1, plus the V2/V3-style fork pools
  step3   as step 2, without partly reversed sandwiches
  final   as step 3, plus the pools with PancakeSwap V3's Swap event (what 03_detect_atomic.py runs)

Writes data/full/steps/<name>.parquet and data/full/coverage_steps.json (read by 03b_report_atomic.py).
"""

import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import duckdb
import polars as pl

from arb_attribution.atomic import IS_FORK, OTHER_LOSS_TOLERANCE, TRANSFER_TOPIC, build_atomic
from arb_attribution.pricing import build_price_table, extend_prices, lookup

OUT = Path("data/full/steps")
STEPS = {
    "before": {"forks": False, "amounts": False, "partly_reversed": False, "pancake": False},
    "step1": {"forks": False, "amounts": True, "partly_reversed": False, "pancake": False},
    "step2": {"forks": True, "amounts": True, "partly_reversed": False, "pancake": False},
    "step3": {"forks": True, "amounts": True, "partly_reversed": True, "pancake": False},
    "final": {"forks": True, "amounts": True, "partly_reversed": True, "pancake": True},
}


def run(name: str) -> dict:
    df, stats = build_atomic("data/full", **STEPS[name])
    df.write_parquet(OUT / f"{name}.parquet")
    by = {
        c: (n, round(g or 0, 6))
        for c, n, g in df.group_by("classification").agg(pl.len(), pl.col("gross_profit_eth").sum()).iter_rows()
    }
    arb = df.filter(pl.col("classification") == "atomic_arb")
    return {
        "cycles": df.height, "untraced": stats["cycles_without_trace"], "by_class": by,
        "arbs": arb.height, "gross_eth": arb["gross_profit_eth"].sum(),
        "arbs_split": arb.filter(pl.col("route") == "split").height,
        "arbs_unhooked": arb.filter(~pl.col("has_hooked_leg")).height,
        "gross_eth_unhooked": arb.filter(~pl.col("has_hooked_leg"))["gross_profit_eth"].sum(),
        "arbs_unpriced": arb["gross_profit_eth"].null_count(),
    }


def near_closed() -> dict:
    """Transactions the exact amount test rejects but a tolerance would accept: every token goes in and
    out, and what the pools gained is worth at most OTHER_LOSS_TOLERANCE of what they paid out."""
    s = pl.read_parquet("data/full/swaps.parquet")
    prices = extend_prices(build_price_table(s.filter(~IS_FORK)), build_price_table(s))
    cycles = pl.read_parquet(OUT / "final.parquet").select("tx_hash")
    multi = s.group_by("tx_hash").agg(pl.col("pool").n_unique().alias("n")).filter(pl.col("n") >= 2)
    s = s.join(multi, on="tx_hash", how="semi").join(cycles, on="tx_hash", how="anti")
    flow = (
        pl.concat(
            [
                s.select("tx_hash", "block_number", pl.col(f"token_{x}").alias("token"),
                         (sign * pl.col(f"amount_{x}").cast(pl.Float64)).alias("v"))
                for x, sign in (("in", -1), ("out", 1))
            ]
        )
        .group_by("tx_hash", "block_number", "token")
        .agg(pl.col("v").sum(), ((pl.col("v") < 0).any() & (pl.col("v") > 0).any()).alias("both"))
    )
    px = lookup(prices, flow.select("token", "block_number").unique())
    flow = flow.join(px, on=["token", "block_number"]).with_columns(
        (pl.col("v") * pl.col("price_wei_per_unit") / 1e18).alias("eth")
    )
    t = (
        flow.group_by("tx_hash")
        .agg(
            pl.col("both").all(),
            pl.col("eth").filter(pl.col("v") > 0).sum().alias("paid"),
            (-pl.col("eth").filter(pl.col("v") < 0).sum()).alias("took"),
            (pl.col("eth").is_null() & (pl.col("v") < 0)).any().alias("unpriced"),
        )
        .filter(pl.col("both") & ~pl.col("unpriced") & (pl.col("paid") > 0)
                & (pl.col("took") <= OTHER_LOSS_TOLERANCE * pl.col("paid")))
        .with_columns((pl.col("paid") - pl.col("took")).alias("eth"))
        .sort("eth", descending=True)
    )
    return {"txs": t.height, "eth": t["eth"].sum(), "largest": t.select("tx_hash", "eth").head(3).rows()}


def own_liquidity() -> dict:
    """Atomic arbs where a V2/V3-style pool of the cycle really paid out less of the start token (ERC20
    transfers) than its swaps say, by more than 1% of the profit. That happens when somebody trades
    against liquidity added in the same transaction, so that the swaps overstate what was taken. Also
    counts the opposite: more than 1 ETH really paid out beyond the swaps, a liquidity withdrawal."""
    arb = pl.read_parquet(OUT / "final.parquet").filter(
        (pl.col("classification") == "atomic_arb") & ~pl.col("fork_legs_ignored")
    ).select("tx_hash", "start_token", "gross_profit_eth", "price_start_wei")
    f = OUT / "_arb.parquet"
    arb.write_parquet(f)
    try:
        moved = duckdb.sql(f"""
            select l.transaction_hash, '0x' || right(topic1, 40), '0x' || right(topic2, 40), l.data
            from read_parquet('data/full/*__logs__*.parquet') l
            join read_parquet('{f}') a on a.tx_hash = l.transaction_hash and a.start_token = l.address
            where l.topic0 = '{TRANSFER_TOPIC}' and length(l.data) = 66
        """).fetchall()
    finally:
        f.unlink()
    start = dict(arb.select("tx_hash", "start_token").iter_rows())
    left: dict = defaultdict(int)  # (tx, pool) -> start token out by swaps minus really out
    s = pl.read_parquet("data/full/swaps.parquet").filter(pl.col("venue") != "uniswap_v4")
    for h, pool, a, b, x, y in s.join(arb, on="tx_hash", how="semi").select(
        "tx_hash", "pool", "token_in", "token_out", "amount_in", "amount_out"
    ).iter_rows():
        left[h, pool] += (y if b == start[h] else 0) - (x if a == start[h] else 0)
    for h, frm, to, data in moved:
        for pool, sign in ((frm, -1), (to, 1)):
            if (h, pool) in left:
                left[h, pool] += sign * int(data, 16)
    short: dict = defaultdict(int)
    for (h, _), v in left.items():
        short[h] += v
    bad = [
        g for h, g, p in arb.select("tx_hash", "gross_profit_eth", "price_start_wei").iter_rows()
        if p and short.get(h, 0) * p / 1e18 > 0.01 * g
    ]
    out = [
        g for h, g, p in arb.select("tx_hash", "gross_profit_eth", "price_start_wei").iter_rows()
        if p and short.get(h, 0) * p / 1e18 < -1
    ]
    return {"arbs": len(bad), "gross_eth": sum(bad), "withdrawals": len(out), "withdrawals_gross_eth": sum(out)}


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(1, max_tasks_per_child=1) as ex:
        res = dict(zip(STEPS, ex.map(run, STEPS), strict=True))
    res["near_closed"] = near_closed()
    res["own_liquidity"] = own_liquidity()
    Path("data/full/coverage_steps.json").write_text(json.dumps(res, indent=1))
    for k, v in res.items():
        print(k, json.dumps(v))
