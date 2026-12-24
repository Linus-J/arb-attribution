"""Collect every number and chart series of the write-up in reports/results.json. Needs data/full and the reports 03 to 06.

reports/results.json is in git, so scripts/07_write_up.py can draw the figures and write the README without the data.
"""

import json
import re
from pathlib import Path

import duckdb
import numpy as np
import polars as pl

from arb_attribution.pools import V4_POOL_MANAGER
from arb_attribution.pricing import WETH

D = Path("data/full")
EUREKA_WALLET = "0xa18fd8b6ff7091b15f9bc1c3876e6529a0f8e7aa"  # see "Searchers" in reports/milestone_4.md
MEMECOIN = "0x498eba8d81f2f9b144a836570f9b4621b0f11e7c"  # the token behind the second jump of atomic profit, on 9 December
JUMP_HOURS = (62, 64)  # hours after the start of the window
PARTS = {"searcher": "searcher_net_eth", "builder": "builder_share_eth", "proposer": "proposer_share_eth", "base_fee": "base_fee_eth"}
SIZES = (("up to 0.0001", 0, 1e-4), ("0.0001 to 0.001", 1e-4, 1e-3), ("0.001 to 0.01", 1e-3, 1e-2), ("0.01 to 0.1", 1e-2, 0.1), ("0.1 to 1", 0.1, 1), ("over 1", 1, 1e9))
VENUES = ("uniswap_v4", "uniswap_v3", "uniswap_v2", "sushiswap_v2", "pancakeswap_v2", "pancakeswap_v3")
TIERS = (("up to 0.01%", 0, 100), ("0.01% to 0.05%", 100, 500), ("0.05% to 0.3%", 500, 3000), ("0.3% to 1%", 3000, 10000), ("over 1%", 10000, 10**7))
g = pl.col("gross")


def etherscan(a: pl.DataFrame) -> dict:
    """Arbs read on Etherscan, from the links in the three reports, and what they hold in the final list."""
    eth = dict(a.select("tx_hash", "gross").iter_rows())
    arbs, random, misses = set(), set(), set()
    for f in ("milestone_3_etherscan.md", "milestone_3_etherscan_2.md", "milestone_3_etherscan_3.md"):
        for part in re.split(r"^## ", Path("reports", f).read_text(), flags=re.MULTILINE)[1:]:
            head = part.split("\n")[0].lower()
            found = set(re.findall(r"^\| \[`?0x[0-9a-f]+…?`?\]\(https://etherscan.io/tx/(0x[0-9a-f]{64})\)", part, re.MULTILINE))
            if "near miss" in head:
                misses |= found
            elif "sandwich" not in head:
                arbs |= found
                if "random" in head:
                    random |= found
    return {"read": len(arbs), "final": len(arbs & eth.keys()), "eth": sum(eth.get(h, 0) for h in arbs), "random": len(random),
            "random_eth": sum(eth.get(h, 0) for h in random), "misses": len(misses), "misses_now_final": len(misses & eth.keys())}


def split(d: pl.DataFrame) -> dict:
    return {"trades": d.height, "gross": d["gross"].sum(), "paid": d["paid_to_builder_eth"].sum(), **{k: d[c].sum() for k, c in PARTS.items()}}


def concentration(d: pl.DataFrame, by: str) -> dict:
    x = d.group_by(by).agg(g.sum()).sort("gross", descending=True)
    share = (x["gross"].cum_sum() / x["gross"].sum()).to_list()
    ranks = sorted({*range(1, 21), *(int(r) for r in np.geomspace(20, len(share), 25)), len(share)} & set(range(1, len(share) + 1)))
    return {"n": len(share), "rank": ranks, "share": [share[r - 1] for r in ranks], "top": x.head(5).rows()}


def by_leg(d: pl.DataFrame) -> dict:
    """Profit of a trade divided equally over its swaps, by exchange and by pool fee."""
    x = d.with_columns(pl.col("venues").list.len().alias("n")).explode("venues", "fees_ppm", empty_as_null=True)
    x = x.with_columns((g / pl.col("n")).alias("part"), (pl.col("searcher_net_eth") / pl.col("n")).alias("kept"), (pl.col("paid_to_builder_eth") / pl.col("n")).alias("paid"),
                       pl.when(pl.col("venues").is_in(VENUES)).then("venues").otherwise(pl.lit("other")).alias("venue"))
    cols = (pl.len().alias("swaps"), pl.col("part").sum(), pl.col("kept").sum(), pl.col("paid").sum())
    known = x.filter(pl.col("venue") != "other")  # fees of the other exchanges are not reliable
    return {"venue": {r[0]: r[1:] for r in x.group_by("venue").agg(*cols).sort("venue").iter_rows()},
            "tier": {lab: known.filter((pl.col("fees_ppm") > lo) & (pl.col("fees_ppm") <= hi) | ((lo == 0) & (pl.col("fees_ppm") == 0))).select(*cols).row(0) for lab, lo, hi in TIERS}}


def describe(d: pl.DataFrame) -> dict:
    p = d.filter(g > 0)
    return {
        "quantiles": {k: [(p[c] / p["gross"]).quantile(q) for q in (0.05, 0.25, 0.5, 0.75, 0.95)] for k, c in PARTS.items()},
        "sizes": [{"size": lab, **split(x := p.filter((g > lo) & (g <= hi))), "median_searcher": (x["searcher_net_eth"] / x["gross"]).median()} for lab, lo, hi in SIZES],
        "searchers": concentration(d, "searcher"), "builders": concentration(d, "fee_recipient"), "legs": by_leg(d)}


if __name__ == "__main__":
    window = json.loads(Path("config/window.json").read_text())
    blocks = pl.read_parquet(D / "block_split.parquet")
    a = pl.read_parquet(D / "arb_split.parquet").rename({"gross_profit_eth": "gross"}).with_columns(
        pl.when((pl.col("tx_to") == V4_POOL_MANAGER) | (pl.col("tx_from") == EUREKA_WALLET)).then("tx_from").otherwise("tx_to").alias("searcher"))
    t = pl.read_parquet(D / "cexdex.parquet").rename({"gross_eth": "gross", "operator": "searcher"})
    c = t.filter(pl.col("class") == "cex_dex")
    cx = json.loads((D / "cexdex_summary.json").read_text())
    cx["push_blocks_n"] = len(cx["push_blocks"])
    eureka = a.filter(pl.col("tx_from") == EUREKA_WALLET)["fee_recipient"].unique().item()
    cx["push_blocks_eureka"] = blocks.filter(pl.col("block_number").is_in(cx["push_blocks"]) & (pl.col("fee_recipient") == eureka)).height
    cx["already_plain_eth"] = c.select((pl.col("sold_usdt") * pl.col("gain_-12") / 1e4 / pl.col("eth_usdt")).sum()).item()
    top3 = c.group_by("searcher").agg(g.sum())["gross"].top_k(3).sum() / c["gross"].sum()
    cx["top_usd_per_trade"] = c.filter(pl.col("searcher") == cx["top_operator"]).select((g * pl.col("eth_usdt")).sum() / pl.len()).item()
    cx["top3_share"] = top3
    cx["published"] = [{"name": x["name"], "found": x["follower"]} for x in json.loads((D / "cexdex_checks.json").read_text())["published"] if x["trades"]]
    near = pl.col("block_number").is_in(cx["push_and_next_blocks"])
    names = dict(blocks.group_by("fee_recipient").agg(pl.col("extra_data").mode().first()).iter_rows())

    def builder(addr: str) -> str:
        s = bytes.fromhex(names[addr][2:]).decode(errors="ignore")
        return "".join(ch for ch in s if ch.isascii() and ch.isprintable() and ch != "|").strip() or addr[:10]

    # ---- time: running total by hour
    token = pl.col("path_out").list.contains(MEMECOIN)
    ts = blocks.select(pl.col("block_number").cast(pl.Int64), "timestamp")
    start = ts["timestamp"].min()
    jump = pl.col("block_number").is_in(ts.filter(((pl.col("timestamp").cast(pl.Int64) - start) // 3600).is_between(*JUMP_HOURS))["block_number"].implode())
    hours = []
    for d in (a, c):
        x = d.select(pl.col("block_number").cast(pl.Int64), "gross").join(ts, on="block_number").group_by(((pl.col("timestamp") - start) // 3600).cast(pl.Int64).alias("h")).agg(g.sum())
        per = dict(x.iter_rows())
        hours.append(np.cumsum([per.get(h, 0.0) for h in range(168)]).tolist())

    # ---- price test: median gain by time of the Binance price
    off = [int(x[5:]) for x in t.columns if x.startswith("gain_")]
    off = sorted(o for o in off if abs(o) <= 60)
    pub = t.filter(~pl.col("follower") & pl.col("public_contract"))
    timing = {"seconds": off, "followers": [t.filter("follower")[f"gain_{o}"].median() for o in off], "public": [pub[f"gain_{o}"].median() for o in off]}

    # ---- best size
    u = pl.read_parquet(D / "sizing/used.parquet")
    left = pl.read_parquet(D / "sizing/left.parquet")
    legs = pl.read_parquet(D / "sizing/legs.parquet")
    balance = json.loads((D / "block_checks.json").read_text())["balance"]
    weth = u.filter(pl.col("start_token") == WETH)
    lo, hi, n = -6, 3, 60
    count, _, _ = np.histogram2d(np.log10(weth["best_in"].to_numpy() / 1e18), np.log10(weth["real_in"].to_numpy() / 1e18), bins=n, range=[[lo, hi]] * 2)
    cells = [[int(i), int(j), int(count[i, j])] for i, j in zip(*np.nonzero(count), strict=True)]
    sizing = {"arbs": u.height, "real": u["real_eth"].sum(), "best": u["best_eth"].sum(), "median": u["share"].median(), "over_99": (u["share"] > 0.99).mean(), "size_within_1": u["size"].is_between(0.99, 1.01).mean(), "p10": u["share"].quantile(0.1), "p01": u["share"].quantile(0.01),
              "left": left["missed"].sum(), "swaps": legs.height, "swaps_ok": legs.filter(pl.col("error").abs() <= 1e-6).height, "left_taken": left.filter("taken_later")["missed"].sum(), "left_top10": left["missed"].top_k(10).sum(), "gross": u["gross_profit_eth"].sum(),
              "hist": {"lo": lo, "hi": hi, "n": n, "cells": cells, "arbs": weth.height, "shown": int(count.sum())}}

    logs = f"read_parquet('{D}/*__transactions__*.parquet')"
    out = {
        "window": {**window, "blocks": blocks.height, "transactions": duckdb.sql(f"select count(*) from {logs}").fetchone()[0], "swaps": pl.scan_parquet(D / "swaps.parquet").select(pl.len()).collect().item(),
                   "balance_checks": len(balance), "balance_exact": sum(int(x["gap_wei"]) == 0 for x in balance), "relay_blocks": blocks.filter(pl.col("payment_source") == "relay").height},
        "atomic": {**split(a), "calm": {**split(a.filter(~near)), **describe(a.filter(~near))}, "without_hooks": a.filter(~pl.col("has_hooked_leg"))["gross"].sum(), **describe(a),
                   "median_gross": a["gross"].median(), "etherscan": etherscan(a), "top10_gross": a["gross"].top_k(10).sum(), "wallet_calm": a.filter(~near & (pl.col("tx_from") == EUREKA_WALLET))["gross"].sum(), "wallet_contracts": a.filter(pl.col("tx_from") == EUREKA_WALLET)["tx_to"].n_unique(), "losses": a.filter(pl.col("searcher_net_eth") < 0).height, "direct": a["coinbase_eth"].sum(),
                   "one_token": split(a.filter(token)), "jump": a.filter(jump)["gross"].sum(), "jump_one_token": a.filter(jump & token)["gross"].sum(),
                   "eureka_wallet": split(a.filter(pl.col("tx_from") == EUREKA_WALLET)), "without_wallet": split(a.filter(pl.col("tx_from") != EUREKA_WALLET))},
        "cexdex": {**split(c), "calm": {**split(c.filter(~near)), **describe(c.filter(~near))}, "operators": c["searcher"].n_unique(), **describe(c), "median_gross": c["gross"].median(), "usd_per_trade": (c["gross"] * c["eth_usdt"]).sum() / c.height},
        "cexdex_checks": cx, "hours": {"atomic": hours[0], "cexdex": hours[1]}, "timing": timing, "sizing": sizing}
    for k in ("atomic", "cexdex"):
        for d in (out[k], out[k]["calm"]):
            d["builders"]["top"] = [[builder(x[0]), *x] for x in d["builders"]["top"]]
    push_ts = ts.filter(pl.col("block_number").is_in(cx["push_blocks"]))["timestamp"]
    out["hours"]["push_hours"] = sorted(((push_ts - start) / 3600).to_list())

    def tidy(x: object) -> object:
        if isinstance(x, dict):
            return {str(k): tidy(v) for k, v in x.items()}
        if isinstance(x, list | tuple):
            return [tidy(v) for v in x]
        return float(f"{x:.7g}") if isinstance(x, float | np.floating) else x

    Path("reports/results.json").write_text(json.dumps(tidy(out), separators=(",", ":")).replace('],"', '],\n"').replace('},"', '},\n"') + "\n")
    print("wrote reports/results.json", Path("reports/results.json").stat().st_size, "bytes")
