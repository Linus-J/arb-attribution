"""Checks of the CEX-DEX detector; writes data/full/cexdex_checks.json and the pinned sample ids.

1. Placebo: the operator test with Binance prices shifted in time. Nobody can follow prices that are 10 minutes
   to 2 hours off, so every operator that passes there does so by chance. This says nothing about other strategies. (Shifts of a minute or two are not placebos: prices are
   correlated over such times.)
2. Published searchers: the contracts listed by Wu et al. (2025) that are still active, and how they are classed.
   The list was not used to build the detector.
3. Tokens moved: do Transfer events show an address outside the pools that received the bought token and one that
   paid the sold token, in the amounts decoded from Swap events? WETH is left out (it can be paid as ETH).
4. Sample (20 random, 5 largest, seed SEED): block time and the two prices are asked for again, the prices from
   Binance's trade API (aggTrades), which is another product than the downloaded candles.
"""

import json
import random
import time
from pathlib import Path

import duckdb
import polars as pl
import requests

from arb_attribution import cexdex as cd
from arb_attribution.pools import V4_POOL_MANAGER
from arb_attribution.pricing import WETH
from arb_attribution.rpc import batch

SEED = 20261230
D = Path("data/full")
IDS = Path("reports/milestone_5_sample_ids.json")
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
SHIFTS = (-7200, -3600, -1800, -600, 600, 1800, 3600, 7200)
t = pl.read_parquet(D / "cexdex.parquet")
c = t.filter(pl.col("class") == "cex_dex")
out: dict = {}

# 1. placebo
tokens = cd.match_tokens(pl.read_parquet(D / "tokens.parquet"), D / "cex")
prices = cd.Prices(D / "cex")
base = t.select("tx_hash", "block_number", "tx_index", "tx_from", "sold", "sold_raw", "bought", "bought_raw", "timestamp", "operator")
out["placebo"] = []
for shift in (0, *SHIFTS):
    s = cd.operator_stats(cd.add_gains(base, tokens, prices, (-cd.FOLLOW_SECONDS, 0), shift)).filter(pl.col("n_blocks") >= cd.MIN_BLOCKS)
    out["placebo"].append({"shift": shift, "testable": s.height, "follow": s.filter(pl.col("t") >= cd.MIN_T).height,
                           "max_t": s["t"].max(), "pass": s.filter((pl.col("t") >= cd.MIN_T) & (pl.col("median_gain_bp") > 0)).height})
    print(out["placebo"][-1], flush=True)

# 2. published searchers
known = json.loads(Path("config/published_cexdex_searchers.json").read_text())["searchers"]
swaps = pl.read_parquet(D / "swaps.parquet", columns=["tx_hash", "tx_to"])
out["published"], out["n_published"] = [], sum(map(len, known.values()))
for name, addresses in known.items():
    for a in addresses:
        n = swaps.filter(pl.col("tx_to") == a)["tx_hash"].n_unique()
        x = t.filter(pl.col("operator") == a)
        if n:
            r = x.row(0, named=True) if x.height else {}
            out["published"].append({"name": name, "contract": a, "swap_txs": n, "trades": x.height, "follower": r.get("follower"), "t": r.get("t"), "win": r.get("win")})
            print(out["published"][-1])

# 3. tokens moved
tmp = D / "_cexdex_check.parquet"
c.select("tx_hash", "sold", "sold_raw", "bought", "bought_raw", "gross_eth", "pools").write_parquet(tmp)
con = duckdb.connect()
con.execute("set memory_limit='6GB'")
try:
    con.execute(f"""create table net as with tr as (
        select transaction_hash h, lower(address) tok, '0x' || right(topic1, 40) f, '0x' || right(topic2, 40) t,
               ('0x' || substr(right(data, 32), 1, 16))::ubigint::double * 18446744073709551616.0 + ('0x' || right(data, 16))::ubigint::double v
        from read_parquet('{D}/*__logs__*.parquet')
        where topic0 = '{TRANSFER}' and length(data) = 66 and transaction_hash in (select tx_hash from '{tmp}'))
        select h, tok, a, sum(v) v from (select h, tok, t a, v from tr union all select h, tok, f, -v from tr) group by 1, 2, 3""")
    out["moved"] = dict(zip(("sides_checked", "sides_ok", "trades_bad", "trades_bad_eth"), con.execute(f"""
        with side as (select tx_hash, gross_eth, pools, bought tok, bought_raw raw, 1 sgn from '{tmp}' union all
                      select tx_hash, gross_eth, pools, sold, sold_raw, -1 from '{tmp}'),
             got as (select tx_hash, side.tok, max(v * sgn) v from side join net on h = tx_hash and net.tok = side.tok
                     where not list_contains(pools, a) and a <> '{V4_POOL_MANAGER}' group by 1, 2),
             r as (select side.tx_hash, side.tok, gross_eth g, coalesce(v, 0) / raw ratio
                   from side left join got on got.tx_hash = side.tx_hash and got.tok = side.tok where side.tok <> '{WETH}'),
             bad as (select tx_hash, any_value(g) g from r where abs(ratio - 1) >= 0.001 group by 1)
        select (select count(*) from r), (select count(*) from r where abs(ratio - 1) < 0.001), (select count(*) from bad), (select sum(g) from bad)
    """).fetchone(), strict=True))
finally:
    tmp.unlink(missing_ok=True)
print(out["moved"])

# 4. sample
c = c.sort("block_number", "tx_index")
if not IDS.exists():
    top = c.sort("gross_eth", descending=True).head(5)["tx_hash"].to_list()
    IDS.write_text(json.dumps({"seed": SEED, "random": random.Random(SEED).sample([h for h in c["tx_hash"] if h not in top], 20), "largest": top}, indent=1))
ids = json.loads(IDS.read_text())
rows = [c.filter(pl.col("tx_hash") == h).row(0, named=True) for h in ids["random"] + ids["largest"]]
stamps = [int(b["timestamp"], 16) for b in batch([("eth_getBlockByNumber", [hex(r["block_number"]), False]) for r in rows])]


def last_trade(pair: str, at: int) -> float:
    """Price of the last trade before `at` (unix seconds), looking back up to 30 minutes."""
    for back in (10, 120, 1800):
        r = requests.get("https://data-api.binance.vision/api/v3/aggTrades", timeout=30,
                         params={"symbol": pair, "startTime": (at - back) * 1000, "endTime": at * 1000 - 1, "limit": 1000})
        r.raise_for_status()
        got = r.json()
        while got and len(got) % 1000 == 0:  # a full page: continue from the last id
            r = requests.get("https://data-api.binance.vision/api/v3/aggTrades", params={"symbol": pair, "fromId": got[-1]["a"] + 1, "limit": 1000}, timeout=30)
            r.raise_for_status()
            more = [x for x in r.json() if x["T"] < at * 1000]
            got += more
            if len(more) < 1000:
                break
        if got:
            return float(got[-1]["p"])
        time.sleep(0.05)
    raise ValueError(f"no {pair} trade before {at}")


def usdt(base: str, at: int) -> float:
    if base == "USDT":
        return 1.0
    return last_trade("WBTCBTC", at) * last_trade("BTCUSDT", at) if base == "WBTC" else last_trade(f"{base}USDT", at)


out["sample"] = []
for r, ts in zip(rows, stamps, strict=True):
    sold = r["sold_raw"] / 10 ** r["sold_decimals"] * usdt(r["sold_base"], ts)
    bought = r["bought_raw"] / 10 ** r["bought_decimals"] * usdt(r["bought_base"], ts)
    out["sample"].append({"tx_hash": r["tx_hash"], "time_ok": ts == r["timestamp"], "gain_bp": (bought / sold - 1) * 1e4, "stored_bp": r["gain_0"]})
diff = [abs(x["gain_bp"] - x["stored_bp"]) for x in out["sample"]]
print("sample: block times ok", all(x["time_ok"] for x in out["sample"]), "largest difference in gain, bp:", max(diff))
(D / "cexdex_checks.json").write_text(json.dumps(out, indent=1))
