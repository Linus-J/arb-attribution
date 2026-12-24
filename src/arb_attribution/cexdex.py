"""CEX-DEX arbitrage detector (HANDOFF.md section 5.3). A HEURISTIC: the trade on the exchange is never seen.

1. Net trades. A transaction counts if its decoded swaps net to one token sold and one token bought, both with a
   Binance price, not both US dollar stablecoins, and milestone 3 gave it no label (atomic cycle, sandwich).
2. Gain = Binance value of what was bought / Binance value of what was sold - 1, in basis points (bp), at a chosen time
   relative to the block timestamp. Binance's last trade is used however old it is; price_age_s says how old. The pool fee and price impact are inside the amounts. A gain above 0 at block
   time means that the pool's price was off by more than its fee, and that the trade pushed it towards Binance: that
   is condition 3 of the handoff.
3. Who trades. One trade with a gain proves little: an ordinary user gains by luck when the price has just moved.
   So trades are grouped by operator (the called contract, or the sender if the contract is public, i.e. used by
   PUBLIC_SENDERS or more addresses), and each operator is tested for following Binance: over its trades, was the
   same trade worse at the prices FOLLOW_SECONDS before the block? Somebody who trades because Binance has just moved
   shows a clear rise. Ordinary users show almost none. The test does not prove a hedge on an exchange: trend traders
   and arbitrage between chains can show a rise too. The test is a
   t-statistic over blocks (trades in one block share the price move). An operator is a follower if it has at least
   MIN_BLOCKS blocks, t >= MIN_T and a median gain above 0.

Classes: cex_dex (follower, gain > margin), follower_loss (follower, no gain at block time), consistent (gain by an
operator that does not follow Binance but gains reliably, e.g. by trading back what somebody else pushed),
unexplained_gain (any other gain: luck, or an operator with too few trades to test), other.
"""

from collections.abc import Callable
from pathlib import Path

import numpy as np
import polars as pl

from arb_attribution.pools import V4_POOL_MANAGER

USDT = "0xdac17f958d2ee523a2206206994597c13d831ec7"
STABLES = {"USDC", "USDT", "DAI", "USDS", "USDE", "USD1", "RLUSD", "FDUSD", "TUSD", "PYUSD", "FRAX", "USDP"}
ALIAS = {"WETH": "ETH", "CBBTC": "BTC", "RNDR": "RENDER", "MATIC": "POL"}
OFFSETS = (-300, -60, -24, -12, -6, -4, -2, -1, 0, 1, 2, 3, 4, 5, 8, 12, 30, 60, 300)  # seconds from the block timestamp
PUBLIC_SENDERS = 1000
FOLLOW_SECONDS = 12
MIN_BLOCKS = 20
MIN_T = 5.0
CLIP_BP = 200.0  # one broken price must not decide the test
MAX_OFFSET_BP = 25.0
MIN_WIN = 0.6
MAX_STABLE_GAP = 0.02


class Prices:
    """Last Binance trade price at a time. A second's close is known only when that second is over."""

    def __init__(self, folder: str | Path):
        self.folder, self.cache = Path(folder), {}

    def _load(self, name: str) -> tuple[np.ndarray, np.ndarray]:
        if name not in self.cache:
            d = pl.read_parquet(self.folder / f"{name}.parquet", columns=["ts", "close"]).sort("ts")
            self.cache[name] = (d["ts"].to_numpy() + 1, d["close"].to_numpy())
        return self.cache[name]

    def _last(self, name: str, t: np.ndarray) -> np.ndarray:
        known, close = self._load(name)
        i = np.searchsorted(known, t, side="right") - 1
        return np.where(i >= 0, close[np.maximum(i, 0)], np.nan)

    def age(self, base: str, t: np.ndarray) -> np.ndarray:
        """Seconds since the end of the last second with a trade, the older one if two pairs are used."""
        names = {"USDT": [], "WBTC": ["WBTCBTC", "BTCUSDT"]}.get(base, [f"{base}USDT"])
        out = np.zeros(len(t))
        for name in names:
            known, _ = self._load(name)
            out = np.maximum(out, t - known[np.maximum(np.searchsorted(known, t, side="right") - 1, 0)])
        return out

    def usdt(self, base: str, t: np.ndarray) -> np.ndarray:
        """USDT price of one unit of `base`. WBTC trades rarely against USDT, so it is priced through BTC."""
        if base == "USDT":
            return np.ones(len(t))
        if base == "WBTC":
            return self._last("WBTCBTC", t) * self._last("BTCUSDT", t)
        return self._last(f"{base}USDT", t)


def match_tokens(tokens: pl.DataFrame, folder: str | Path) -> pl.DataFrame:
    """token, symbol, decimals, base (Binance asset), stable. By symbol only: see drop_offsets(). A dollar token must
    also be worth about a dollar on Binance: FRAX there is another asset than the old FRAX dollar on chain."""
    have = {f.stem for f in Path(folder).glob("*.parquet")}
    rows = []
    for r in tokens.iter_rows(named=True):
        if not r["symbol"] or r["decimals"] is None:
            continue
        up = r["symbol"].upper()
        base = ALIAS.get(up, up)
        if up in STABLES and base != "USDT" and f"{base}USDT" in have:
            median = pl.read_parquet(Path(folder) / f"{base}USDT.parquet", columns=["close"])["close"].median()
            if abs(median - 1) > MAX_STABLE_GAP:
                continue
        if r["token"] == USDT or (base != "USDT" and (f"{base}USDT" in have or base == "WBTC")):
            rows.append({**{k: r[k] for k in ("token", "symbol", "decimals")}, "base": base, "stable": up in STABLES})
    return pl.DataFrame(rows)


def net_trades(swaps: pl.DataFrame) -> pl.DataFrame:
    """One row per transaction whose swaps net to exactly one token sold and one bought. Net amounts below a
    millionth of the token's turnover are rounding left over between legs."""
    keys = ["tx_hash", "block_number", "tx_index", "tx_from", "tx_to"]
    legs = pl.concat([
        swaps.select(*keys, pl.col("token_in").alias("token"), (-pl.col("amount_in").cast(pl.Float64)).alias("amount")),
        swaps.select(*keys, pl.col("token_out").alias("token"), pl.col("amount_out").cast(pl.Float64).alias("amount")),
    ])
    net = legs.group_by("tx_hash", "token").agg(pl.col("amount").sum(), pl.col("amount").abs().sum().alias("turnover"))
    net = net.filter(pl.col("amount").abs() > 1e-6 * pl.col("turnover"))
    two = net.group_by("tx_hash").agg(
        pl.len().alias("n"),
        pl.col("token").sort_by("amount").first().alias("sold"), (-pl.col("amount").min()).alias("sold_raw"),
        pl.col("token").sort_by("amount").last().alias("bought"), pl.col("amount").max().alias("bought_raw"),
    ).filter((pl.col("n") == 2) & (pl.col("sold_raw") > 0) & (pl.col("bought_raw") > 0)).drop("n")
    order = pl.col("tx_index").rank("dense").over("block_number", "pool", "token_in")
    info = swaps.with_columns((order == 1).alias("_first")).group_by("tx_hash").agg(
        *[pl.col(k).first() for k in keys[1:]], pl.len().alias("n_swaps"), pl.col("_first").any().alias("first_in_pool"),
        pl.col("venue").sort_by("log_index").alias("venues"), pl.col("pool").sort_by("log_index").alias("pools"),
        pl.col("fee_ppm").sort_by("log_index").alias("fees_ppm"),
    )
    return two.join(info, on="tx_hash")


def add_gains(trades: pl.DataFrame, tokens: pl.DataFrame, prices: Prices, offsets: tuple = OFFSETS, shift: int = 0) -> pl.DataFrame:
    """Needs `timestamp`. Adds sold_usdt, bought_usdt, eth_usdt (block time) and gain_<offset> in bp.
    `shift` moves all price times and is used only for the placebo test."""
    side = tokens.select("token", "symbol", "decimals", "base", "stable")
    t = trades.join(side.rename({c: f"sold_{c}" for c in side.columns if c != "token"}), left_on="sold", right_on="token")
    t = t.join(side.rename({c: f"bought_{c}" for c in side.columns if c != "token"}), left_on="bought", right_on="token")
    t = t.filter(~(pl.col("sold_stable") & pl.col("bought_stable"))).drop("sold_stable", "bought_stable").sort("block_number", "tx_index")
    x = (t["sold_raw"] / 10.0 ** t["sold_decimals"]).to_numpy()
    y = (t["bought_raw"] / 10.0 ** t["bought_decimals"]).to_numpy()
    ts = t["timestamp"].cast(pl.Int64).to_numpy() + shift
    rows = t.with_row_index("_i")
    where = {side: {b[0]: g["_i"].to_numpy() for b, g in rows.select("_i", f"{side}_base").group_by(f"{side}_base")} for side in ("sold", "bought")}

    def value(side: str, amount: np.ndarray, at: np.ndarray) -> np.ndarray:
        out = np.empty(len(at))
        for base, i in where[side].items():
            out[i] = amount[i] * prices.usdt(base, at[i])
        return out

    cols = {}
    for o in offsets:
        sold, bought = value("sold", x, ts + o), value("bought", y, ts + o)
        cols[f"gain_{o}"] = (bought / sold - 1) * 1e4
        if o == 0:
            age = np.zeros(len(ts))
            for groups in where.values():
                for base, i in groups.items():
                    age[i] = np.maximum(age[i], prices.age(base, ts[i]))
            cols |= {"sold_usdt": sold, "bought_usdt": bought, "eth_usdt": prices.usdt("ETH", ts), "price_age_s": age}
    t = t.with_columns([pl.Series(k, v) for k, v in cols.items()])
    return t.filter(pl.col("gain_0").is_finite() & pl.col(f"gain_{min(offsets)}").is_finite())


def token_offsets(trades: pl.DataFrame, tokens: pl.DataFrame) -> pl.DataFrame:
    """Lasting gap between DEX and Binance price per token, in bp, from trades against ETH or a stablecoin. Fees make
    buyers and sellers lose alike, so half the difference of their median gains is the gap. A large one means the
    symbol belongs to another asset, or the token cannot be moved to Binance: such gains are not real. A token never
    traded against ETH or a stablecoin gets a row without a gap."""
    quote = tokens.filter(pl.col("stable") | (pl.col("base") == "ETH"))["token"].implode()
    buy = trades.filter(pl.col("sold").is_in(quote) & ~pl.col("bought").is_in(quote)).group_by(pl.col("bought").alias("token")).agg(
        pl.len().alias("n_buy"), pl.col("gain_0").median().alias("buy_bp"))
    sell = trades.filter(pl.col("bought").is_in(quote) & ~pl.col("sold").is_in(quote)).group_by(pl.col("sold").alias("token")).agg(
        pl.len().alias("n_sell"), pl.col("gain_0").median().alias("sell_bp"))
    seen = pl.concat([trades["sold"], trades["bought"]]).unique().alias("token").to_frame().filter(~pl.col("token").is_in(quote))
    return seen.join(buy, on="token", how="left").join(sell, on="token", how="left").with_columns(((pl.col("buy_bp") - pl.col("sell_bp")) / 2).alias("offset_bp"))


def drop_offsets(trades: pl.DataFrame, offsets: pl.DataFrame, limit: float = MAX_OFFSET_BP) -> pl.DataFrame:
    """Remove tokens with a large lasting gap, or whose gap cannot be measured (traded one way only)."""
    bad = offsets.filter(pl.col("offset_bp").is_null() | (pl.col("offset_bp").abs() > limit))["token"].implode()
    return trades.filter(~pl.col("sold").is_in(bad) & ~pl.col("bought").is_in(bad))


def add_operator(trades: pl.DataFrame, swaps: pl.DataFrame, public: int = PUBLIC_SENDERS) -> pl.DataFrame:
    many = swaps.group_by("tx_to").agg(pl.col("tx_from").n_unique().alias("n")).filter(pl.col("n") >= public)["tx_to"].implode()
    is_public = pl.col("tx_to").is_in(many) | (pl.col("tx_to") == V4_POOL_MANAGER)  # the pool contract itself is nobody's bot
    return trades.with_columns(is_public.alias("public_contract"), pl.when(is_public).then("tx_from").otherwise("tx_to").alias("operator"))


def operator_stats(trades: pl.DataFrame, seconds: int = FOLLOW_SECONDS) -> pl.DataFrame:
    rise = (pl.col("gain_0") - pl.col(f"gain_{-seconds}")).clip(-CLIP_BP, CLIP_BP)
    blocks = trades.group_by("operator", "block_number").agg(rise.mean().alias("rise"))
    t = blocks.group_by("operator").agg(
        pl.len().alias("n_blocks"), pl.col("rise").mean().alias("rise_bp"),
        (pl.col("rise").mean() / pl.col("rise").std() * pl.len().sqrt()).alias("t"))
    s = trades.group_by("operator").agg(
        pl.len().alias("n_trades"), pl.col("tx_from").n_unique().alias("n_senders"), (pl.col("gain_0") > 0).mean().alias("win"),
        pl.col("gain_0").median().alias("median_gain_bp"), pl.col("sold_usdt").sum().alias("volume_usdt"))
    n, w, z = pl.col("n_trades"), pl.col("win"), 1.96
    low = (w + z * z / (2 * n) - z * (w * (1 - w) / n + z * z / (4 * n * n)).sqrt()) / (1 + z * z / n)  # Wilson lower bound
    return s.join(t, on="operator").with_columns(low.alias("win_low"))


def classify(trades: pl.DataFrame, *, margin_bp: float = 0.0, min_t: float = MIN_T, seconds: int = FOLLOW_SECONDS,
             gain: str = "gain_0", stats: Callable = operator_stats) -> pl.DataFrame:
    """Adds the operator statistics, follower, and class."""
    s = stats(trades, seconds).with_columns(
        ((pl.col("n_blocks") >= MIN_BLOCKS) & (pl.col("t") >= min_t) & (pl.col("median_gain_bp") > 0)).fill_null(False).alias("follower"))
    s = s.with_columns((~pl.col("follower") & (pl.col("n_blocks") >= MIN_BLOCKS) & (pl.col("win_low") >= MIN_WIN)).alias("consistent"))
    wins = pl.col(gain) > margin_bp
    return trades.join(s, on="operator").with_columns(
        pl.when(pl.col("follower") & wins).then(pl.lit("cex_dex"))
        .when(pl.col("follower")).then(pl.lit("follower_loss"))
        .when(pl.col("consistent") & wins).then(pl.lit("consistent"))
        .when(wins).then(pl.lit("unexplained_gain"))
        .otherwise(pl.lit("other")).alias("class"))


def milestone3_labels(folder: Path) -> pl.DataFrame:
    """tx_hash of everything milestone 3 explained: labelled transactions and the openings linked to a sandwich."""
    a = pl.read_parquet(folder / "atomic.parquet", columns=["tx_hash", "sandwich_id"])
    s = pl.read_parquet(folder / "sandwich.parquet", columns=["earlier"])["earlier"].explode(empty_as_null=True)
    return pl.concat([a["tx_hash"], a["sandwich_id"].drop_nulls(), s.drop_nulls()]).unique().alias("tx_hash").to_frame()


def split_profit(t: pl.DataFrame) -> pl.DataFrame:
    """Gross profit and its division. Needs the payments of the transaction and block_revenue_eth, block_proposer_eth.
    What the builder passes on to the proposer is known per block only; each payment gets the block's proportion."""
    return t.with_columns(
        ((pl.col("bought_usdt") - pl.col("sold_usdt")) / pl.col("eth_usdt")).alias("gross_eth"),
        (pl.col("priority_fee_eth") + pl.col("coinbase_eth")).alias("paid_to_builder_eth"),
    ).with_columns(
        (pl.col("gross_eth") - pl.col("paid_to_builder_eth") - pl.col("base_fee_eth")).alias("searcher_net_eth"),
        pl.when(pl.col("block_revenue_eth") > 0).then(pl.col("paid_to_builder_eth") * pl.col("block_proposer_eth") / pl.col("block_revenue_eth"))
        .otherwise(0.0).alias("proposer_share_eth"),
    ).with_columns((pl.col("paid_to_builder_eth") - pl.col("proposer_share_eth")).alias("builder_share_eth"))
