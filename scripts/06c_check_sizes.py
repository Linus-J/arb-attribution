"""Checks of the best sizes, which nobody traded. Needs 06b. Costs a few cents of eth_call.

1. Quoters (writes data/full/sizing/quotes.json): the exchanges' own quoter contracts are asked for the output at the best
   input. They answer for the state at the end of a block. So the check takes loops whose pools were untouched in the
   arb's block before the arb, and asks for the state at the end of the block before. Chosen at random (SEED) from loops
   whose best input is more than 5% away from the realised one, where the simulator works outside what was traded.
2. Funds (writes data/full/sizing/unfunded.parquet): could each V3 pool have paid out what the best size takes from it?
   Tokens whose balances change by themselves (AMPL, for example) can leave a pool with less than its price state implies.
   Asked for every loop whose best input is more than 1% above the realised one. V2 reserves cannot promise more than
   they record, and V4 pools share one contract.
"""

import json
import random
from pathlib import Path

import polars as pl

from arb_attribution import sizing as sz
from arb_attribution.rpc import batch, multicalls

D, OUT = Path("data/full"), Path("data/full/sizing")
SEED, N = 20261231, 60
V3_QUOTER = {"uniswap_v3": "0x61ffe014ba17989e743c5f6cb21bf9697530b21e", "pancakeswap_v3": "0xb048bbc1ee6b733fffcfb9e9cef7375518e25997"}
V4_QUOTER = "0x52f0e24d1c21c8a0cb1e5a5dd6198556bd9e1203"


def quote_call(leg: dict, amount: int, key: dict) -> tuple[str, list]:
    w = sz.word
    if leg["kind"] == "v3":
        data = sz.selector("quoteExactInputSingle((address,address,uint256,uint24,uint160))") + w(leg["token_in"]) + w(leg["token_out"]) + w(amount) + w(leg["fee_ppm"]) + w(0)
        to = V3_QUOTER[leg["venue"]]
    else:
        # ((currency0, currency1, fee, tickSpacing, hooks), zeroForOne, amountIn, hookData): one dynamic struct
        data = (sz.selector("quoteExactInputSingle(((address,address,uint24,int24,address),bool,uint128,bytes))") + w(32) + w(key["currency0"]) + w(key["currency1"])
                + w(key["fee_static"]) + w(key["tick_spacing"]) + w(key["hooks"]) + w(int(leg["zero_for_one"])) + w(amount) + w(256) + w(0))
        to = V4_QUOTER
    return "eth_call", [{"to": to, "data": "0x" + data}, hex(leg["block_number"] - 1)]


if __name__ == "__main__":
    legs = pl.read_parquet(OUT / "loops.parquet")
    sized = pl.read_parquet(OUT / "sized.parquet").filter(pl.col("verified") & pl.col("limit").is_null() & (pl.col("best_profit") > 0))
    off = sized.filter((pl.col("best_in") / pl.col("real_in") - 1).abs() > 0.05).select("tx_hash", "loop", "best_in_exact", "best_out_exact")
    touched = pl.concat([
        pl.read_parquet(D / "swaps.parquet", columns=["block_number", "pool", "tx_index"]).cast({"block_number": pl.Int64, "tx_index": pl.Int64}),
        pl.read_parquet(OUT / "liquidity/*.parquet", columns=["block_number", "pool", "tx_index"]),
    ]).group_by("block_number", "pool").agg(pl.col("tx_index").min().alias("first"))
    x = legs.join(off, on=["tx_hash", "loop"]).cast({"block_number": pl.Int64, "tx_index": pl.Int64}).join(touched, on=["block_number", "pool"], how="left")
    clean = x.group_by("tx_hash", "loop").agg((pl.col("first") >= pl.col("tx_index")).all().alias("clean")).filter("clean").sort("tx_hash", "loop")
    picks = random.Random(SEED).sample(clean.select("tx_hash", "loop").rows(), min(N, clean.height))
    keys = {r["pool"]: r for r in pl.read_parquet(D / "v4_pools.parquet").iter_rows(named=True)}
    states = {}
    wanted = {r[0] for r in x.filter(pl.col("tx_hash").is_in([h for h, _ in picks]))[["block_number"]].iter_rows()}
    for line in (OUT / "state.jsonl").open():
        s = json.loads(line)
        if s["block"] in wanted:
            states[s["block"]] = s["pools"]
    todo = [{"id": p, "legs": x.filter((pl.col("tx_hash") == p[0]) & (pl.col("loop") == p[1])).sort("leg").rows(named=True)} for p in picks]
    for q in todo:
        q["amount"] = int(q["legs"][0]["best_in_exact"])
    for k in range(max(len(q["legs"]) for q in todo)):
        ask, who = [], []
        for q in todo:
            if k >= len(q["legs"]) or q["amount"] is None:
                continue
            leg = q["legs"][k]
            if leg["kind"] == "v2":  # the pair has no quoter; the reserves are from chain, the arithmetic is done here
                s = states[leg["block_number"]][leg["pool"]]
                a, b = int(s["reserve0"]), int(s["reserve1"])
                rin, rout = (a, b) if leg["zero_for_one"] else (b, a)
                f = q["amount"] * (1_000_000 - leg["fee_ppm"])
                q["amount"] = f * rout // (rin * 1_000_000 + f)
            else:
                ask.append(quote_call(leg, q["amount"], keys.get(leg["pool"], {})))
                who.append(q)
        for q, r in zip(who, batch(ask, size=10), strict=True):
            q["amount"] = int(r[2:66], 16) if r else None
    out = [{"tx_hash": q["id"][0], "loop": q["id"][1], "best_in": q["legs"][0]["best_in_exact"], "simulated": q["legs"][0]["best_out_exact"],
            "quoted": None if q["amount"] is None else str(q["amount"]), "kinds": [g["kind"] for g in q["legs"]]} for q in todo]
    same = sum(o["quoted"] == o["simulated"] for o in out)
    close = sum(o["quoted"] is not None and abs(int(o["quoted"]) / int(o["simulated"]) - 1) < 1e-6 for o in out)
    print(f"candidates {clean.height:,}; asked {len(out)}; identical {same}; within 1e-6 {close}; no quote {sum(o['quoted'] is None for o in out)}")
    for o in out:
        if o["quoted"] != o["simulated"]:
            print(o)
    more = pl.read_parquet(OUT / "sized.parquet").filter(pl.col("verified") & (pl.col("best_in") > 1.01 * pl.col("real_in"))).select("tx_hash", "loop", "best_leg_out")
    v3 = legs.filter(pl.col("kind") == "v3").join(more, on=["tx_hash", "loop"]).with_columns(pl.col("best_leg_out").list.get(pl.col("leg")).alias("need")).sort("block_number")
    items = {n: d.select("tx_hash", "loop", "pool", "token_out", "need").rows() for (n,), d in v3.group_by("block_number", maintain_order=True)}
    got, used = multicalls([(n, [(tok, sz.selector("balanceOf(address)") + sz.word(p)) for _, _, p, tok, _ in x]) for n, x in items.items()])
    short = [{"tx_hash": h, "loop": k, "pool": p, "token": tok, "need": need, "has": str(b[0])} for x, ans in zip(items.values(), got, strict=True)
             for (h, k, p, tok, need), b in zip(x, ans, strict=True) if b[0] < int(need)]
    print(f"funds: {v3.height:,} swaps checked with {used:,} eth_call; pool holds too little for {len(short)}")
    pl.DataFrame(short, schema=dict.fromkeys(("tx_hash", "loop", "pool", "token", "need", "has"), pl.String) | {"loop": pl.Int64}).write_parquet(OUT / "unfunded.parquet")
    (OUT / "quotes.json").write_text(json.dumps({"seed": SEED, "candidates": clean.height, "quotes": out}, indent=1))
