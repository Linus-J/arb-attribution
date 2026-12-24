"""Fetch direct ETH payments to each block's fee recipient (builder) via trace_block.

Replaces `cryo native_transfers`, which stalled and would store every internal transfer
(~20+ GB) when only transfers to the fee recipient are needed.

Kept: successful native ETH transfers to the block author (see arb_attribution.traces:
value-carrying `call` traces and selfdestruct refunds, nothing at or below a reverted trace). Output: one Parquet file per 1000 blocks in
<out>/coinbase_payments_<first>_<last>.parquet; existing files are skipped, so reruns resume.

Usage: uv run python scripts/01b_fetch_coinbase_payments.py [out_dir] [first] [last]
Defaults: data/full, window from config/window.json. Reads author from the cryo blocks files.
"""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb
import polars as pl

from arb_attribution.rpc import call
from arb_attribution.traces import value_transfers

CHUNK = 1000
WORKERS = 8
SCHEMA = {
    "block_number": pl.UInt32,
    "transaction_position": pl.UInt32,
    "transaction_hash": pl.String,
    "from_address": pl.String,
    "to_address": pl.String,
    "value_wei": pl.String,
    "trace_address": pl.String,
    "kind": pl.String,
}


def payments_in_block(block: int, author: str) -> list[dict]:
    for attempt in range(6):
        try:
            traces = call("trace_block", [hex(block)])
            break
        except Exception:
            if attempt == 5:
                raise
            time.sleep(2**attempt)
    return [
        {**t, "block_number": block}
        for t in value_transfers(traces)
        if t["to_address"] == author
    ]


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/full")
    w = json.loads(Path("config/window.json").read_text())
    first = int(sys.argv[2]) if len(sys.argv) > 2 else w["first_block"]
    last = int(sys.argv[3]) if len(sys.argv) > 3 else w["last_block"]
    dest = out / "coinbase"
    dest.mkdir(parents=True, exist_ok=True)
    authors = dict(
        duckdb.sql(
            f"select block_number, lower(author) from read_parquet('{out}/*__blocks__*.parquet') "
            f"where block_number between {first} and {last}"
        ).fetchall()
    )
    assert len(authors) == last - first + 1, f"blocks file has {len(authors)} rows"
    for lo in range(first, last + 1, CHUNK):
        hi = min(lo + CHUNK - 1, last)
        f = dest / f"coinbase_payments_{lo}_{hi}.parquet"
        if f.exists():
            continue
        t0 = time.time()
        with ThreadPoolExecutor(WORKERS) as ex:
            per_block = list(ex.map(lambda b: payments_in_block(b, authors[b]), range(lo, hi + 1)))
        rows = [r for rs in per_block for r in rs]
        pl.DataFrame(rows, schema=SCHEMA).write_parquet(f.with_suffix(".tmp"))
        f.with_suffix(".tmp").rename(f)  # atomic: a file's existence means the chunk is complete
        print(f"{lo}-{hi}: {len(rows)} payments, {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
