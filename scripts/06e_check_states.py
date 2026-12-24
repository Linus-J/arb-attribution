"""Are the rebuilt pool states right, also where nobody traded? No network. Needs 06a; run before 06d.

The check in 06b compares outputs, which says little about ticks beyond the traded range. Here every V3 and V4 style pool
state is carried forward with the logged swaps and liquidity changes to the next block for which the chain was asked for
the same pool, and the two are compared: price, tick, liquidity and every tick both of them know. The replay is the one
that 06b uses within a block. Writes data/full/sizing/states.json.
"""

import itertools
import json
from bisect import bisect_left
from collections import Counter
from pathlib import Path

import polars as pl

from arb_attribution import sizing as sz

D, OUT = Path("data/full"), Path("data/full/sizing")
SMALL = 1e-9  # relative price difference that counts as rounding


def load(s: dict) -> dict:
    return {"sqrt_price": int(s["sqrt_price"]), "tick": s["tick"], "liquidity": int(s["liquidity"]), "ticks": {t: int(v) for t, v in s["ticks"]}}


def compare(a: dict, b: dict, lo: int, hi: int) -> str:
    known = [{t: v for t, v in x["ticks"].items() if v and lo <= t <= hi} for x in (a, b)]
    if known[0] != known[1] or a["liquidity"] != b["liquidity"]:
        return "different"
    if a["sqrt_price"] == b["sqrt_price"] and a["tick"] == b["tick"]:
        return "same"
    return "price differs by rounding" if abs(a["sqrt_price"] / b["sqrt_price"] - 1) < SMALL else "different"


if __name__ == "__main__":
    states: dict[str, dict[int, dict]] = {}
    for name in ("state.jsonl", "state_wide.jsonl"):  # the wide state replaces the narrow one of the same block
        for x in map(json.loads, (OUT / name).open()):
            for p, s in x["pools"].items():
                if s and s["kind"] == "v3":
                    states.setdefault(p, {})[x["block"]] = s
    need = pl.DataFrame({"pool": list(states)})
    events: dict[str, list] = {p: [] for p in states}
    for r in sz.swap_states(D, need).iter_rows(named=True):
        events[r["pool"]].append(((r["block_number"], r["tx_index"], r["log_index"]), {"sqrt_price": int(r["sqrt_price"]), "tick": r["tick"], "liquidity": int(r["liquidity"])}))
    for r in pl.read_parquet(OUT / "liquidity" / "*.parquet").join(need, on="pool", how="semi").iter_rows(named=True):
        events[r["pool"]].append(((r["block_number"], r["tx_index"], r["log_index"]), {"lower": r["lower"], "upper": r["upper"], "delta": int(r["delta"])}))
    result, bad, apart = Counter(), [], 0
    for p, by_block in states.items():
        ev = sorted(events[p], key=lambda e: e[0])
        at = [e[0] for e in ev]
        order = sorted(by_block)
        for n, m in itertools.pairwise(order):  # a state is the one at the end of the block before
            a, b = by_block[n], by_block[m]
            now = sz.replay_v3(load(a), [e[1] for e in ev[bisect_left(at, (n,)) : bisect_left(at, (m,))]])
            apart += max(a["lo"], b["lo"]) > min(a["hi"], b["hi"])
            r = compare(now, load(b), max(a["lo"], b["lo"]), min(a["hi"], b["hi"]))
            result[r] += 1
            if r == "different":
                bad.append({"pool": p, "from": n, "to": m})
    out = {"pools": len(states), "pools_with_one_state": sum(len(x) == 1 for x in states.values()), "pairs": sum(result.values()), "pairs_without_common_ticks": apart, "result": dict(result), "different": bad}
    (OUT / "states.json").write_text(json.dumps(out, indent=1))
    print({k: v for k, v in out.items() if k != "different"}, bad[:5])
