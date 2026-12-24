"""Binance spot prices (1-second klines) for the tokens in the swap table. Free, no key.

1. data/full/tokens.parquet: symbol and decimals of every token with at least MIN_SWAPS swaps, read from the token
   contracts (two cheap eth_calls each).
2. A token is matched to Binance by its symbol. Symbols are not unique on-chain, so 05b keeps a match only if the
   token's DEX prices agree with the Binance price.
3. data/full/cex/<PAIR>.parquet: ts (unix seconds, start of the second), open, high, low, close, volume, n_trades, for
   the window plus one day after it (needed for later prices). Seconds without a trade are dropped. Every file
   is checked against Binance's SHA-256.

Existing files are kept, so an interrupted run can be repeated.
"""

import hashlib
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import polars as pl
import requests

from arb_attribution.rpc import batch

MIN_SWAPS = 500
D = Path("data/full")
OUT = D / "cex"
SITE = "https://data.binance.vision/data/spot/daily/klines"
ALIAS = {"WETH": "ETH", "CBBTC": "BTC", "XAUT": "XAUT", "RNDR": "RENDER", "MATIC": "POL"}
ALWAYS = ("ETHUSDT", "BTCUSDT", "WBTCBTC", "USDCUSDT", "ETHUSDC")
COLS = ["ts", "open", "high", "low", "close", "volume", "close_time", "quote_volume", "n_trades", "a", "b", "c"]


def text(x: str | None) -> str | None:
    """Decode symbol(): an ABI string, or bytes32 in old tokens."""
    if not x or x == "0x":
        return None
    raw = bytes.fromhex(x[2:])
    try:
        return (raw[64 : 64 + int.from_bytes(raw[32:64])] if len(raw) >= 96 else raw.rstrip(b"\0")).decode()
    except UnicodeDecodeError:
        return None


def tokens() -> pl.DataFrame:
    f = D / "tokens.parquet"
    if f.exists():
        return pl.read_parquet(f)
    rows = duckdb.sql(f"""
        select t, count(*) n from (select unnest([token_in, token_out]) t from '{D}/swaps.parquet')
        group by 1 having n >= {MIN_SWAPS} order by n desc, t""").fetchall()
    got = batch([("eth_call", [{"to": t, "data": d}, "latest"]) for t, _ in rows for d in ("0x95d89b41", "0x313ce567")], size=40)
    out = []
    for i, (t, n) in enumerate(rows):
        dec = got[2 * i + 1]
        out.append({"token": t, "symbol": text(got[2 * i]), "decimals": int(dec, 16) if dec and dec != "0x" else None, "n_swaps": n})
    df = pl.DataFrame(out)
    df.write_parquet(f)
    return df


def day(pair: str, d: str) -> pl.DataFrame | None:
    url = f"{SITE}/{pair}/1s/{pair}-1s-{d}.zip"
    r = requests.get(url, timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    want = requests.get(url + ".CHECKSUM", timeout=60)
    want.raise_for_status()
    if hashlib.sha256(r.content).hexdigest() != want.text.split()[0]:
        raise ValueError(f"checksum differs: {pair} {d}")
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        df = pl.read_csv(z.read(z.namelist()[0]), has_header=False, new_columns=COLS)
    return df.filter(pl.col("n_trades") > 0).select((pl.col("ts") // 1_000_000).alias("ts"), "open", "high", "low", "close", "volume", "n_trades")


def fetch(pair: str) -> str | None:
    f = OUT / f"{pair}.parquet"
    if f.exists():
        return None
    got = [day(pair, d) for d in DAYS]
    if any(x is None for x in got):
        return f"{pair}: {sum(x is None for x in got)} of {len(got)} days missing, skipped"
    tmp = f.with_suffix(".tmp")
    pl.concat(got, how="vertical_relaxed").sort("ts").write_parquet(tmp)
    tmp.rename(f)
    return None


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    w = json.loads(Path("config/window.json").read_text())
    start, end = (datetime.fromtimestamp(w[k], UTC).date() for k in ("first_block_ts", "last_block_ts"))
    DAYS = [str(start + timedelta(i)) for i in range((end - start).days + 2)]
    t = tokens()
    r = requests.get("https://data-api.binance.vision/api/v3/exchangeInfo?permissions=SPOT", timeout=60)
    r.raise_for_status()
    listed = {s["baseAsset"] for s in r.json()["symbols"] if s["quoteAsset"] == "USDT" and s["status"] == "TRADING"}
    bases = {ALIAS.get(s.upper(), s.upper()) for s in t["symbol"].drop_nulls()}
    pairs = sorted({f"{b}USDT" for b in bases & listed} | set(ALWAYS))
    print(f"{t.height} tokens with {MIN_SWAPS}+ swaps, {len(pairs)} Binance pairs, days {DAYS[0]} to {DAYS[-1]}", flush=True)
    with ThreadPoolExecutor(6) as ex:
        for msg in ex.map(fetch, pairs):
            if msg:
                print(msg, flush=True)
    have = sorted(OUT.glob("*.parquet"))
    print(f"{len(have)} pairs on disk, {sum(f.stat().st_size for f in have) / 1e6:.0f} MB")
