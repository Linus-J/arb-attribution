"""Download the delivered payloads of the window from the MEV-Boost relays' public data API.

Writes one file per relay, data/full/relays/<name>.parquet (a relay whose file exists is skipped), with
the fields as published; value stays a decimal string in wei. Relays run in parallel, each with one
request at a time, paging down by slot. RELAY_URLS in .env (comma-separated) overrides the list below.

The list was checked on 2026-12-23: these answered with the schema HANDOFF.md describes. bloXroute's
max-profit, ethical, Eden and SecureRPC host names no longer resolve; wenmerge and BTCS time out. Relays may
drop old records: Flashbots answered with nothing before slot 15849580 (block 26609208), so the script prints
how far back each relay goes. Blocks without a record are told apart by the payment at the end of the block
(arb_attribution.blocks).
"""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import polars as pl
import requests
from dotenv import load_dotenv

GENESIS = 1606824023  # beacon chain genesis; one slot is 12 seconds
PATH = "/relay/v1/data/bidtraces/proposer_payload_delivered"
RELAYS = {  # name: (url, page limit)
    "flashbots": ("https://boost-relay.flashbots.net", 200),
    "ultrasound": ("https://relay-analytics.ultrasound.money", 200),
    "bloxroute_regulated": ("https://bloxroute.regulated.blxrbdn.com", 100),
    "titan": ("https://titanrelay.xyz", 200),
    "titan_regional": ("https://regional.titanrelay.xyz", 200),
    "aestus": ("https://aestus.live", 200),
    "agnostic": ("https://agnostic-relay.net", 200),
    "ethgas": ("https://relay.ethgas.com", 200),
}
OUT = Path("data/full/relays")
FIELDS = ["slot", "block_number", "block_hash", "parent_hash", "builder_pubkey", "proposer_pubkey",
          "proposer_fee_recipient", "gas_limit", "gas_used", "num_tx", "value"]


def page(url: str, cursor: int, limit: int) -> list[dict]:
    for attempt in range(8):
        try:
            r = requests.get(url + PATH, params={"cursor": cursor, "limit": limit}, timeout=30)
            if r.status_code == 200:
                return r.json() or []
        except (requests.RequestException, ValueError):
            pass
        time.sleep(min(2**attempt, 30))
    raise RuntimeError(f"{urlparse(url).netloc}: no answer at slot {cursor}")


def summary(name: str, df: pl.DataFrame, first: int) -> str:
    if df.is_empty():
        return f"{name}: no payloads in the window"
    late = df["slot"].min() - first
    return f"{name}: {df.height:,} payloads" + (f", WARNING: starts {late:,} slots into the window" if late > 300 else "")


def fetch(name: str, url: str, limit: int, first: int, last: int) -> str:
    f = OUT / f"{name}.parquet"
    if f.exists():
        return summary(name, pl.read_parquet(f), first) + " (already on disk)"
    rows, cursor, n = [], last, 0
    while cursor >= first:
        got = page(url, cursor, limit)
        n += 1
        rows += [{k: str(x[k]) for k in FIELDS} for x in got if first <= int(x["slot"]) <= last]
        if not got:  # a short page is not proof of the end; an empty one is
            break
        low = min(int(x["slot"]) for x in got)
        cursor = low if low < cursor else cursor - 1  # keep a slot that a page boundary splits
        time.sleep(0.1)
    df = pl.DataFrame(rows, schema=dict.fromkeys(FIELDS, pl.String)).unique().with_columns(
        pl.col("slot", "block_number", "gas_limit", "gas_used", "num_tx").cast(pl.Int64), pl.lit(name).alias("relay")
    )
    df.sort("slot").write_parquet(f)
    return summary(name, df, first) + f" ({n} requests)"


if __name__ == "__main__":
    load_dotenv(".env")
    w = json.loads(Path("config/window.json").read_text())
    first, last = ((w[k] - GENESIS) // 12 for k in ("first_block_ts", "last_block_ts"))
    urls = [u.strip().rstrip("/") for u in os.environ.get("RELAY_URLS", "").split(",") if u.strip()]
    relays = {urlparse(u).netloc: (u, 100) for u in urls} or RELAYS
    OUT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(len(relays)) as ex:
        for line in ex.map(lambda kv: fetch(kv[0], *kv[1], first, last), relays.items()):
            print(line, flush=True)
