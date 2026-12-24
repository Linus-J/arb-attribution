"""Simulate every modelled arb and find its best size. Needs 06a and the Rust program:
    cargo build --release --manifest-path sizing/Cargo.toml

Writes data/full/sizing/legs.parquet (each swap: realised and simulated output) and data/full/sizing/sized.parquet (each
loop: realised and best input and profit, in units of the start token).

A loop counts as verified if the simulator, starting from the rebuilt pool states, gives the realised output of every
swap within MATCH. Only verified loops are used in the report.
"""

import json
import subprocess
from pathlib import Path

import duckdb
import polars as pl

from arb_attribution import sizing as sz

D, OUT = Path("data/full"), Path("data/full/sizing")
BIN = Path("sizing/target/release/sizing")
SYNC = sz.topic("Sync(uint112,uint112)")
MATCH = 1e-6


def in_block_events(legs: pl.DataFrame) -> tuple[dict, dict]:
    """((block, pool) -> events with tx_index, log_index), for swaps and liquidity changes, and for V2 reserves."""
    need = legs.select("block_number", "pool").unique().with_columns(pl.col("block_number").cast(pl.Int64))
    v3: dict = {}
    for r in sz.swap_states(D, need).iter_rows(named=True):
        v3.setdefault((r["block_number"], r["pool"]), []).append(
            {"at": (r["tx_index"], r["log_index"]), "sqrt_price": int(r["sqrt_price"]), "tick": r["tick"], "liquidity": int(r["liquidity"])})
    files = sorted((OUT / "liquidity").glob("*.parquet")) if (OUT / "liquidity").exists() else []
    if files:
        for r in pl.read_parquet(files).join(need, on=["block_number", "pool"], how="semi").iter_rows(named=True):
            v3.setdefault((r["block_number"], r["pool"]), []).append(
                {"at": (r["tx_index"], r["log_index"]), "lower": r["lower"], "upper": r["upper"], "delta": int(r["delta"])})
    else:
        print("no liquidity events on disk: changes within the block are ignored (pilot)")
    tmp = OUT / "_need.parquet"
    legs.filter(pl.col("kind") == "v2").select(pl.col("block_number").cast(pl.Int64).alias("b"), pl.col("pool").alias("p")).unique().write_parquet(tmp)
    con = duckdb.connect()
    con.execute("set memory_limit='6GB'")
    v2: dict = {}
    for b, p, i, j, data in con.execute(f"""select block_number, lower(address), transaction_index, log_index, data from read_parquet('{D}/*__logs__*.parquet') l
            join '{tmp}' n on n.b = l.block_number and n.p = lower(l.address) where topic0 = '{SYNC}'""").fetchall():
        v2.setdefault((b, p), []).append({"at": (i, j), "reserve0": int(data[2:66], 16), "reserve1": int(data[66:130], 16)})
    tmp.unlink()
    return v3, v2


if __name__ == "__main__":
    legs = pl.read_parquet(OUT / "loops.parquet")
    states = {x["block"]: x["pools"] for x in map(json.loads, (OUT / "state.jsonl").open())}
    if (OUT / "state_wide.jsonl").exists():
        for x in map(json.loads, (OUT / "state_wide.jsonl").open()):
            states[x["block"]] = states[x["block"]] | x["pools"]
    legs = legs.filter(pl.col("block_number").is_in(list(states))).sort("tx_hash", "loop", "leg")
    v3, v2 = in_block_events(legs)
    problems, meta, own = [], [], 0
    for (h, k), d in legs.group_by("tx_hash", "loop", maintain_order=True):
        rows = d.rows(named=True)
        n, i = rows[0]["block_number"], rows[0]["tx_index"]
        pools, index, why = [], {}, None
        for r in rows:
            p = r["pool"]
            if p in index:
                continue
            index[p] = len(pools)
            s = states[n].get(p)
            before = sz.earlier((v2 if r["kind"] == "v2" else v3).get((n, p), []), i)
            if any(e["at"][0] == i and "delta" in e for e in v3.get((n, p), [])):
                why = "own liquidity change"
            if s is None:
                why = why or "pool state missing"
                break
            if r["kind"] == "v2":
                x = before[-1] if before else s
                pools.append({"kind": "v2", "fee": r["fee_ppm"], "reserve0": str(x["reserve0"]), "reserve1": str(x["reserve1"])})
            else:
                x = sz.replay_v3({"sqrt_price": int(s["sqrt_price"]), "tick": s["tick"], "liquidity": int(s["liquidity"]), "ticks": {t: int(v) for t, v in s["ticks"]}}, before)
                pools.append({"kind": "v3", "fee": r["fee_ppm"], "sqrt_price": str(x["sqrt_price"]), "tick": x["tick"], "liquidity": str(x["liquidity"]),
                              "tick_spacing": s["spacing"], "ticks": [[t, str(v)] for t, v in x["ticks"].items() if v and s["lo"] <= t <= s["hi"]], "lo": s["lo"], "hi": s["hi"]})
        meta.append({"tx_hash": h, "loop": k, "block_number": n, "tx_index": i, "start_token": rows[0]["token_in"], "n_legs": len(rows), "excluded": why,
                     "real_in": int(rows[0]["amount_in"]), "real_out": int(rows[-1]["amount_out"])})
        problems.append(None if why else json.dumps({"id": f"{h}/{k}", "pools": pools, "legs": [[index[r["pool"]], r["zero_for_one"]] for r in rows], "amounts": [r["amount_in"] for r in rows]}))
    run = subprocess.run([str(BIN)], check=False, input="".join(p + "\n" for p in problems if p), capture_output=True, text=True)
    assert run.returncode == 0, run.stderr[-2000:]
    answers = iter(map(json.loads, run.stdout.splitlines()))
    by_loop = {(h, k): d["amount_out"].to_list() for (h, k), d in legs.group_by("tx_hash", "loop", maintain_order=True)}
    leg_rows = []
    for m, p in zip(meta, problems, strict=True):
        a = next(answers) if p else {"leg_out": [], "failed": None, "cycle_out": None, "best_in": None, "best_out": None, "best_leg_out": [], "limit": None}
        real = by_loop[m["tx_hash"], m["loop"]]
        errors = [None if s is None else (int(s) - int(r)) / int(r) for r, s in zip(real, a["leg_out"], strict=False)]
        leg_rows += [{"tx_hash": m["tx_hash"], "loop": m["loop"], "leg": j, "real_out": real[j], "sim_out": a["leg_out"][j], "error": e} for j, e in enumerate(errors)]
        m["worst_error"] = max((abs(e) for e in errors if e is not None), default=None)
        m["verified"] = bool(p) and None not in errors and m["worst_error"] <= MATCH
        m |= {"best_in": int(a["best_in"]) if a["best_in"] else None, "best_out": int(a["best_out"]) if a["best_out"] else None, "limit": a["limit"]}
        m |= {"best_in_exact": a["best_in"], "best_out_exact": a["best_out"], "best_leg_out": a["best_leg_out"], "failed": a["failed"]}
        m["real_profit"], m["best_profit"] = m["real_out"] - m["real_in"], max(0, m["best_out"] - m["best_in"]) if a["best_in"] else None  # 0: better not done
    big = {c: pl.Float64 for c in ("real_in", "real_out", "best_in", "best_out", "real_profit", "best_profit")}
    out = pl.DataFrame(meta, schema_overrides=big | {"excluded": pl.String, "best_in_exact": pl.String, "best_out_exact": pl.String, "best_leg_out": pl.List(pl.String), "limit": pl.String, "failed": pl.String, "worst_error": pl.Float64}, infer_schema_length=None, strict=False)
    out.write_parquet(OUT / "sized.parquet")
    pl.DataFrame(leg_rows, infer_schema_length=None).join(legs.select("tx_hash", pl.col("loop"), "leg", "venue", "kind"), on=["tx_hash", "loop", "leg"]).write_parquet(OUT / "legs.parquet")
    print(out.group_by("excluded", "verified", "failed", "limit").agg(pl.len()).sort("len", descending=True))
    v = out.filter("verified")
    print("verified loops:", v.height, "| best below realised:", v.filter(pl.col("best_profit") < pl.col("real_profit")).height)
