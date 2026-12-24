"""Counterfactual sizing (HANDOFF.md milestone 6): which arbs can be modelled, and pool states just before them.

An arb is modelled if its swaps can be read as one or more loops from the start token back to it, where every swap
passes its whole output on to the next. Then one number, the input, decides the size of a loop, and the best input is
well defined. The state of a pool just before the arb is its state at the end of the block before, plus every swap and
liquidity change in the arb's block by earlier transactions.
"""

import tempfile
from pathlib import Path

import duckdb
import polars as pl
from Crypto.Hash import keccak

from arb_attribution import swaps as sw

MODELLED = {"uniswap_v2": "v2", "sushiswap_v2": "v2", "pancakeswap_v2": "v2", "uniswap_v3": "v3", "pancakeswap_v3": "v3", "uniswap_v4": "v4"}
MAX_GAP = 1e-6  # share of a swap's output that may be missing from the next swap's input
MIN_WINDOW = 1000  # ticks known on each side of the price, about 10%
MULTICALL = "0xca11bde05977b3631167028862be2a173976ca11"
STATE_VIEW = "0x7ffe42c4a5deea5b0fec41c94c136cf115597227"  # Uniswap V4 StateView


def topic(sig: str) -> str:
    return "0x" + keccak.new(digest_bits=256, data=sig.encode()).hexdigest()


V3_MINT = topic("Mint(address,address,int24,int24,uint128,uint256,uint256)")
V3_BURN = topic("Burn(address,int24,int24,uint128,uint256,uint256)")
V4_MODIFY = topic("ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)")


# ---------------------------------------------------------------- which arbs
def zero_for_one(swap: dict) -> bool:
    """Is token0 paid in? Native ETH (V4) is currency 0x0 and always token0, but the swap table stores it as WETH."""
    return swap["native_in"] or (not swap["native_out"] and swap["token_in"] < swap["token_out"])


def loops(path: list[tuple[str, str, str]], swaps: list[dict], start: str) -> tuple[str, list[list[dict]]]:
    """(reason, loops). `path` holds (pool, token_in, token_out) in walking order, `swaps` all swaps of the
    transaction. The reason is "ok" or why the arb cannot be modelled (loops is then empty)."""
    if len(path) != len(swaps):
        return "swaps outside the cycle", []
    if any(s["venue"] not in MODELLED for s in swaps):
        return "exchange not modelled", []
    if any(s["has_hooks"] for s in swaps):
        return "pool with hooks", []
    left, legs = list(swaps), []
    for want in path:
        i = next(i for i, s in enumerate(left) if (s["pool"], s["token_in"], s["token_out"]) == want)
        legs.append(left.pop(i))
    k = next((k for k, s in enumerate(legs) if s["token_in"] == start), None)
    if k is None:
        return "profit not in a token of the cycle", []
    legs = legs[k:] + legs[:k]
    out: list[list[dict]] = []
    for s in legs:
        if s["token_in"] == start:
            out.append([])
        elif abs(out[-1][-1]["amount_out"] - s["amount_in"]) > MAX_GAP * out[-1][-1]["amount_out"]:
            return "amounts not passed on in full", []
        out[-1].append(s)
    used = [{s["pool"] for s in loop} for loop in out]
    if sum(map(len, used)) != len(set().union(*used)):
        return "loops share a pool", []
    return "ok", out


# ---------------------------------------------------------------- calls to contracts
def selector(sig: str) -> str:
    return topic(sig)[2:10]


def word(x: int | str) -> str:
    """One ABI word: a number (two's complement if negative) or 0x-hex, left-padded."""
    return f"{x % (1 << 256):064x}" if isinstance(x, int) else x[2:].rjust(64, "0")


def encode_multicall(calls: list[tuple[str, str]]) -> str:
    """tryAggregate(false, (address, bytes)[]) from (target, calldata hex without 0x)."""
    heads, tails, at = "", "", 32 * len(calls)
    for target, data in calls:
        n = len(data) // 2
        tail = word(target) + word(64) + word(n) + data.ljust((n + 31) // 32 * 64, "0")
        heads += word(at)
        tails += tail
        at += len(tail) // 2
    return "0x" + selector("tryAggregate(bool,(address,bytes)[])") + word(0) + word(64) + word(len(calls)) + heads + tails


def decode_multicall(result: str) -> list[list[int] | None]:
    """Return words of each call; None for a call that failed."""
    b = result[2:]

    def at(i: int) -> int:
        return int(b[2 * i : 2 * i + 64], 16)

    base = at(0)
    n, first = at(base), base + 32
    out: list[list[int] | None] = []
    for i in range(n):
        p = first + at(first + 32 * i)
        size = at(p + 64)
        out.append([at(p + 96 + 32 * j) for j in range(size // 32)] if at(p) and size else None)
    return out


def signed(x: int, bits: int = 256) -> int:
    x &= (1 << bits) - 1
    return x - (1 << bits) if x >> (bits - 1) else x


def state_calls(kind: str, pool: str) -> list[tuple[str, str]]:
    if kind == "v2":
        return [(pool, selector("getReserves()"))]
    if kind == "v3":
        return [(pool, selector("slot0()")), (pool, selector("liquidity()"))]
    return [(STATE_VIEW, selector("getSlot0(bytes32)") + word(pool)), (STATE_VIEW, selector("getLiquidity(bytes32)") + word(pool))]


def bitmap_call(kind: str, pool: str, w: int) -> tuple[str, str]:
    if kind == "v3":
        return pool, selector("tickBitmap(int16)") + word(w)
    return STATE_VIEW, selector("getTickBitmap(bytes32,int16)") + word(pool) + word(w)


def tick_call(kind: str, pool: str, tick: int) -> tuple[str, str]:
    """Both answers start with (liquidityGross, liquidityNet)."""
    if kind == "v3":
        return pool, selector("ticks(int24)") + word(tick)
    return STATE_VIEW, selector("getTickLiquidity(bytes32,int24)") + word(pool) + word(tick)


def words_around(ticks: list[int], spacing: int, window: int = MIN_WINDOW) -> list[int]:
    """Bitmap words that cover all of `ticks` and at least `window` ticks on both sides."""
    return list(range((min(ticks) - window) // spacing >> 8, ((max(ticks) + window) // spacing >> 8) + 1))


def ticks_of_word(bitmap: int, w: int, spacing: int) -> list[int]:
    return [(w * 256 + i) * spacing for i in range(256) if bitmap >> i & 1]


# ---------------------------------------------------------------- state just before the arb
def decode_liquidity_event(topics: list[str], data: str) -> dict:
    """pool, lower, upper, delta (signed liquidity) of a V3 Mint or Burn or a V4 ModifyLiquidity log. For V3 the pool
    is the address of the log and is not in here."""
    w = [int(data[2 + 64 * i : 66 + 64 * i], 16) for i in range((len(data) - 2) // 64)]
    if topics[0] == V4_MODIFY:
        return {"pool": topics[1], "lower": signed(w[0], 24), "upper": signed(w[1], 24), "delta": signed(w[2])}
    lower, upper = signed(int(topics[2], 16), 24), signed(int(topics[3], 16), 24)
    return {"pool": None, "lower": lower, "upper": upper, "delta": w[1] if topics[0] == V3_MINT else -w[0]}


def swap_states(data_dir: str | Path, need: pl.DataFrame) -> pl.DataFrame:
    """Price, tick and liquidity after every V3 and V4 style swap, from the raw logs, for the pools in `need` (and only its
    blocks if it has block_number). Unlike the swap table this keeps swaps with a zero amount: they can move the price of
    an empty pool."""
    d, keys = Path(data_dir), [c for c in ("pool", "block_number") if c in need.columns]
    wanted = need.select(keys).unique()
    con = duckdb.connect()
    con.execute("set memory_limit='6GB'")
    with tempfile.TemporaryDirectory() as tmp:
        wanted.write_parquet(f"{tmp}/wanted.parquet")
        con.execute(f"create temp table wanted as select * from read_parquet('{tmp}/wanted.parquet')")
    on = "n.pool = l.pool" + (" and n.block_number = l.block_number" if len(keys) > 1 else "")
    parts = [(f"{d}/*__logs__*.parquet", sw.V3_SWAP_TOPIC, "address", sw.decode_v3), (f"{d}/pancake_v3_swaps/*.parquet", sw.PANCAKE_V3_SWAP_TOPIC, "address", sw.decode_pancake_v3),
             (f"{d}/v4_swaps/*.parquet", sw.V4_SWAP_TOPIC, "topic1", sw.decode_v4)]
    rows = []
    for files, name, pool, decode in parts:
        for n, i, j, p, data in con.execute(f"""select l.block_number, l.transaction_index, l.log_index, l.pool, l.data
                from (select *, lower({pool}) as pool from read_parquet('{files}') where topic0 = '{name}') l join wanted n on {on}""").fetchall():
            x = decode(data)
            rows.append((n, i, j, p, str(x[2]), str(x[3]), x[4]))
    schema = {"block_number": pl.Int64, "tx_index": pl.Int64, "log_index": pl.Int64, "pool": pl.String, "sqrt_price": pl.String, "liquidity": pl.String, "tick": pl.Int32}
    return pl.DataFrame(rows, schema=schema, orient="row").sort("block_number", "log_index")


def earlier(events: list[dict], tx_index: int) -> list[dict]:
    """Events of the block by transactions before this one, in log order. `at` is (tx_index, log_index)."""
    return sorted((e for e in events if e["at"][0] < tx_index), key=lambda e: e["at"])


def replay_v3(state: dict, events: list[dict]) -> dict:
    """State after `events` in log order: swaps give the new sqrt_price, tick and liquidity; liquidity changes give
    lower, upper and delta."""
    s = {**state, "ticks": dict(state["ticks"])}
    for e in events:
        if "delta" not in e:
            s.update(sqrt_price=e["sqrt_price"], tick=e["tick"], liquidity=e["liquidity"])
            continue
        for tick, d in ((e["lower"], e["delta"]), (e["upper"], -e["delta"])):
            s["ticks"][tick] = s["ticks"].get(tick, 0) + d
        if e["lower"] <= s["tick"] < e["upper"]:
            s["liquidity"] += e["delta"]
    return s
