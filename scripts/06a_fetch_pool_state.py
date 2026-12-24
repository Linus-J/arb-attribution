"""Pool states needed to simulate the atomic arbs (milestone 6). PAID RPC: prints an estimate and stops unless --yes.

Writes to data/full/sizing/:
  loops.parquet      one row per swap of every arb that can be modelled, with its loop and position in the loop
  reasons.parquet    every atomic arb and why it can or cannot be modelled
  liquidity/*.parquet  V3 Mint/Burn and V4 ModifyLiquidity logs of the whole window (one file per CHUNK blocks)
  state.jsonl        one line per arb block: state of each pool at the end of the block before, ticks around the price
  state_wide.jsonl   the same with WIDE ticks on each side, for arbs whose real or best size
                     lies outside the first window; also covers the price at the end of the block before
Files that exist are kept, so an interrupted run continues.  --blocks N takes only N random blocks (pilot).
--wide fetches state_wide.jsonl; run it after 06b, then run 06b again.
"""

import argparse
import json
import math
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl

from arb_attribution import sizing as sz
from arb_attribution.rpc import batch, multicalls

D, OUT = Path("data/full"), Path("data/full/sizing")
CHUNK = 250  # blocks per eth_getLogs
CU = {"eth_call": 26, "eth_getLogs": 60}  # Alchemy compute units; 0.45 dollars per million
SPACING = {100: 1, 500: 10, 2500: 50, 3000: 60, 10000: 200}
SEED = 20261231
WIDE = 20_000  # ticks, a factor of about 7 in price


def build_loops() -> pl.DataFrame:
    arbs = pl.read_parquet(D / "arb_split.parquet")
    swaps = pl.read_parquet(D / "swaps.parquet").join(arbs.select("tx_hash"), on="tx_hash", how="semi").sort("tx_hash", "log_index")
    by_tx = {h: d.rows(named=True) for (h,), d in swaps.partition_by("tx_hash", as_dict=True).items()}
    rows, reasons = [], []
    for r in arbs.iter_rows(named=True):
        if r["route"] != "walk":
            why, found = "split route", []
        else:
            why, found = sz.loops(list(zip(r["path_pools"], r["path_in"], r["path_out"], strict=True)), by_tx[r["tx_hash"]], r["start_token"])
        reasons.append({"tx_hash": r["tx_hash"], "reason": why, "gross_profit_eth": r["gross_profit_eth"]})
        for i, loop in enumerate(found):
            for j, s in enumerate(loop):
                rows.append({"tx_hash": r["tx_hash"], "block_number": s["block_number"], "tx_index": s["tx_index"], "loop": i, "leg": j, "log_index": s["log_index"],
                             "pool": s["pool"], "venue": s["venue"], "kind": sz.MODELLED[s["venue"]], "fee_ppm": s["fee_ppm"], "zero_for_one": sz.zero_for_one(s),
                             "token_in": s["token_in"], "token_out": s["token_out"], "amount_in": str(s["amount_in"]), "amount_out": str(s["amount_out"]), "tick": s["tick"]})
    pl.DataFrame(reasons).write_parquet(OUT / "reasons.parquet")
    d = pl.DataFrame(rows)
    d.write_parquet(OUT / "loops.parquet")
    print(pl.DataFrame(reasons).group_by("reason").agg(pl.len(), pl.col("gross_profit_eth").sum()).sort("len", descending=True))
    return d


def fetch_liquidity(first: int, last: int) -> None:
    folder = OUT / "liquidity"
    folder.mkdir(exist_ok=True)
    todo = [n for n in range(first, last + 1, CHUNK) if not (folder / f"{n}.parquet").exists()]
    schema = {"block_number": pl.Int64, "tx_index": pl.Int64, "log_index": pl.Int64, "pool": pl.String, "lower": pl.Int32, "upper": pl.Int32, "delta": pl.String}

    def get(n: int) -> None:
        q = [{"fromBlock": hex(n), "toBlock": hex(min(n + CHUNK - 1, last)), "topics": [[sz.V3_MINT, sz.V3_BURN, sz.V4_MODIFY]]}]
        rows = []
        for g in batch([("eth_getLogs", q)])[0]:
            if len(g["topics"]) != (3 if g["topics"][0] == sz.V4_MODIFY else 4):
                continue  # another contract with the same event signature but other indexed fields
            e = sz.decode_liquidity_event(g["topics"], g["data"])
            rows.append({"block_number": int(g["blockNumber"], 16), "tx_index": int(g["transactionIndex"], 16), "log_index": int(g["logIndex"], 16),
                         "pool": e["pool"] or g["address"].lower(), "lower": e["lower"], "upper": e["upper"], "delta": str(e["delta"])})
        pl.DataFrame(rows, schema=schema).write_parquet(folder / f"{n}.parquet")

    with ThreadPoolExecutor(6) as ex:
        list(ex.map(get, todo))


def plan(legs: pl.DataFrame, chosen: list[int], window: int, start: dict[tuple[int, str], int]) -> dict[int, dict[str, dict]]:
    """block -> pool -> kind, spacing, bitmap words. The price at the start of the block is not known in the first run, so the
    words cover the ticks of the pool's swaps in the block and of the last swap before it. `start` adds the tick at the
    end of the block before, for a second run."""
    need = legs.filter(pl.col("block_number").is_in(chosen)).unique(["block_number", "pool"])
    spacing = dict(pl.read_parquet(D / "v4_pools.parquet").select("pool", "tick_spacing").iter_rows())
    seen = pl.read_parquet(D / "swaps.parquet", columns=["block_number", "tx_index", "log_index", "pool", "tick"]).join(need.select("pool").unique(), on="pool", how="semi")
    seen = seen.filter(pl.col("tick").is_not_null()).sort("pool", "block_number", "tx_index", "log_index").with_columns(pl.col("tick").shift(1).over("pool").alias("before"))
    ticks = {(n, p): [x for x in {*a, b[0]} if x is not None] for n, p, a, b in seen.group_by("block_number", "pool", maintain_order=True).agg("tick", "before").iter_rows()}
    out: dict[int, dict[str, dict]] = {}
    for n, p, kind, fee in need.select("block_number", "pool", "kind", "fee_ppm").iter_rows():
        x = {"kind": kind}
        if kind != "v2":
            x["spacing"] = spacing[p] if kind == "v4" else SPACING[fee]
            x["words"] = sz.words_around(ticks[n, p] + [start[n, p]] * ((n, p) in start), x["spacing"], window)
        out.setdefault(n, {})[p] = x
    return out


def fetch_states(jobs: list[tuple[int, dict[str, dict]]]) -> tuple[list[str], int]:
    first = [(n, [c for p, x in pools.items() for c in sz.state_calls(x["kind"], p) + [sz.bitmap_call(x["kind"], p, w) for w in x.get("words", [])]]) for n, pools in jobs]
    got, used = multicalls(first)
    second, keep = [], []
    for (n, pools), ans in zip(jobs, got, strict=True):
        it, state, calls = iter(ans), {}, []
        for p, x in pools.items():
            if x["kind"] == "v2":
                r = next(it)
                state[p] = {"kind": "v2", "reserve0": str(r[0]), "reserve1": str(r[1])} if r else None
                continue
            slot, liq, maps = next(it), next(it), [next(it) for _ in x["words"]]
            if not slot or not liq or None in maps or slot[0] == 0:
                state[p] = None  # the pool did not exist yet
                continue
            ticks = [t for w, m in zip(x["words"], maps, strict=True) for t in sz.ticks_of_word(m[0], w, x["spacing"])]
            state[p] = {"kind": "v3", "sqrt_price": str(slot[0]), "tick": sz.signed(slot[1], 24), "liquidity": str(liq[0]), "spacing": x["spacing"],
                        "lo": x["words"][0] * 256 * x["spacing"], "hi": (x["words"][-1] + 1) * 256 * x["spacing"] - 1, "ticks": ticks}
            calls += [sz.tick_call(x["kind"], p, t) for t in ticks]
        second.append((n, calls))
        keep.append((n, state))
    got, more = multicalls(second)
    lines = []
    for (n, state), ans in zip(keep, got, strict=True):
        it = iter(ans)
        for s in state.values():
            if s and s["kind"] == "v3":
                s["ticks"] = [[t, str(sz.signed(next(it)[1], 128))] for t in s["ticks"]]
        lines.append(json.dumps({"block": n, "pools": state}))
    return lines, used + more


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--blocks", type=int)
    ap.add_argument("--wide", action="store_true")
    ap.add_argument("--yes", action="store_true", help="the cost has been approved")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    legs = pl.read_parquet(OUT / "loops.parquet") if (OUT / "loops.parquet").exists() else build_loops()
    window = json.loads(Path("config/window.json").read_text())
    start: dict[tuple[int, str], int] = {}
    if a.wide:
        edge = pl.read_parquet(OUT / "sized.parquet").filter(pl.col("limit").is_not_null() | pl.col("failed").is_not_null()).select("tx_hash").unique()
        legs = legs.join(edge, on="tx_hash", how="semi")
        start = {(x["block"], p): s["tick"] for x in map(json.loads, (OUT / "state.jsonl").open()) for p, s in x["pools"].items() if s and s["kind"] == "v3"}
    blocks = sorted(legs["block_number"].unique())
    if a.blocks:
        blocks = sorted(random.Random(SEED).sample(blocks, a.blocks))
    path = OUT / ("state_wide.jsonl" if a.wide else "state.jsonl")
    # a pool is done if it was fetched and its own price lies inside the fetched ticks
    done = {(x["block"], p) for x in map(json.loads, path.open()) for p, s in x["pools"].items() if not a.wide or not s or s["kind"] == "v2" or s["lo"] <= s["tick"] <= s["hi"]} if path.exists() else set()
    missing = {n for n, p in legs.select("block_number", "pool").unique().iter_rows() if (n, p) not in done}
    todo = [n for n in blocks if n in missing]
    n_logs = 0 if a.blocks or a.wide else sum(not (OUT / "liquidity" / f"{n}.parquet").exists() for n in range(window["first_block"], window["last_block"] + 1, CHUNK))
    cu = 2.1 * len(todo) * CU["eth_call"] + n_logs * CU["eth_getLogs"]
    print(f"blocks to fetch {len(todo):,} (about {math.ceil(2.1 * len(todo)):,} eth_call), log requests {n_logs}: about {cu:,.0f} compute units, {cu * 0.45e-6:.2f} dollars")
    if not a.yes:
        raise SystemExit("not started: add --yes once the cost is approved")
    if n_logs:
        fetch_liquidity(window["first_block"], window["last_block"])
    need = plan(legs, todo, WIDE if a.wide else sz.MIN_WINDOW, start)
    calls = 0
    with path.open("a") as f:
        for i in range(0, len(todo), 120):
            lines, used = fetch_states([(n, need[n]) for n in todo[i : i + 120]])
            f.write("".join(x + "\n" for x in lines))
            f.flush()
            calls += used
            if i % 2400 == 0:
                print(f"{i + len(lines):,} blocks, {calls:,} eth_call", flush=True)
    print(f"done: {calls:,} eth_call, about {calls * CU['eth_call'] * 0.45e-6:.3f} dollars")
