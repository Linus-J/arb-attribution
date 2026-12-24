"""Native ETH movements from Parity-style traces (trace_block / trace_transaction).

Kept: successful value-carrying `call` traces (callType "call") and selfdestruct refunds. Dropped:
delegatecall/staticcall/callcode, and every trace at or below a trace that reverted (a failed
transfer moves nothing, even though the trace still lists it).
"""

from pathlib import Path

import polars as pl

from arb_attribution.rpc import batch


def value_transfers(traces: list[dict]) -> list[dict]:
    """Successful native ETH transfers in a list of traces (one block or one transaction)."""
    failed: dict[str, list[tuple]] = {}
    for t in traces:
        if t.get("error"):
            failed.setdefault(t.get("transactionHash"), []).append(tuple(t["traceAddress"]))
    out = []
    for t in traces:
        h = t.get("transactionHash")
        if t.get("error") or h is None:
            continue
        addr = tuple(t["traceAddress"])
        if any(addr[: len(f)] == f for f in failed.get(h, [])):
            continue
        a = t["action"]
        if t["type"] == "call" and a.get("callType") == "call":
            frm, to, value, kind = a["from"], a.get("to"), int(a["value"], 16), "call"
        elif t["type"] == "suicide":
            frm, to, value, kind = a["address"], a["refundAddress"], int(a["balance"], 16), "selfdestruct"
        else:
            continue
        if value > 0 and to:
            out.append(
                {
                    "transaction_hash": h,
                    "transaction_position": t.get("transactionPosition"),
                    "from_address": frm.lower(),
                    "to_address": to.lower(),
                    "value_wei": str(value),
                    "trace_address": ",".join(map(str, addr)),
                    "kind": kind,
                }
            )
    return out


SCHEMA = {
    "transaction_hash": pl.String,
    "transaction_position": pl.UInt32,
    "from_address": pl.String,
    "to_address": pl.String,
    "value_wei": pl.String,
    "trace_address": pl.String,
    "kind": pl.String,
}


TRACE_CU = 40  # compute units per trace_transaction (Alchemy docs, 2026-12-23)
USD_PER_MILLION_CU = 0.525  # pay-as-you-go rate (Alchemy pricing FAQ, 2026-12-23)


def trace_cost_usd(n: int) -> float:
    return n * TRACE_CU * USD_PER_MILLION_CU / 1e6


def native_transfers_for(
    tx_hashes: list[str], cache: Path, fetch: bool = False
) -> tuple[dict[str, list[tuple[str, str, int]]], set[str]]:
    """({tx: native ETH transfers as (from, to, value_wei)}, hashes with no trace). Traces cost money:
    hashes not yet in the cache are fetched with trace_transaction only if `fetch` is set, otherwise
    they are returned as missing. The cache keeps one parquet of transfers and one of the hashes
    already fetched (so transactions without any transfer are not fetched again)."""
    rows_f, done_f = cache.with_suffix(".parquet"), cache.with_name(cache.name + "_done.parquet")
    rows = pl.read_parquet(rows_f) if rows_f.exists() else pl.DataFrame(schema=SCHEMA)
    done = set(pl.read_parquet(done_f)["transaction_hash"]) if done_f.exists() else set()
    todo = sorted(set(tx_hashes) - done)
    if todo and fetch:
        results = batch([("trace_transaction", [h]) for h in todo], size=20, workers=4)
        new = [r for res in results for r in value_transfers(res or [])]
        missing = [h for h, res in zip(todo, results, strict=True) if res is None]
        if missing:
            raise RuntimeError(f"trace_transaction returned nothing for {len(missing)} txs, e.g. {missing[0]}")
        rows = pl.concat([rows, pl.DataFrame(new, schema=SCHEMA)])
        rows.write_parquet(rows_f)
        pl.DataFrame({"transaction_hash": sorted(done | set(todo))}).write_parquet(done_f)
    want = set(tx_hashes)
    out: dict[str, list[tuple[str, str, int]]] = {}
    for h, f, t, v in rows.select(
        "transaction_hash", "from_address", "to_address", "value_wei"
    ).iter_rows():
        if h in want:
            out.setdefault(h, []).append((f, t, int(v)))
    return out, set() if fetch else set(todo)
