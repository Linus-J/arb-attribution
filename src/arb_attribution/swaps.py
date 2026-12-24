"""Decode Uniswap V2-style and V3-style Swap events into one uniform table.

Row = one swap: block_number, tx_index, log_index, tx_hash, tx_from, tx_to, pool, venue,
token_in, token_out, amount_in, amount_out, fee_ppm (+ V3 extras: sqrt_price_x96, liquidity, tick).
amount_in / amount_out are raw integer token units (Int128), always positive: what the pool
received and what it paid out.
"""

from pathlib import Path

import duckdb
import polars as pl

V2_SWAP_TOPIC = "0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822"
V3_SWAP_TOPIC = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
PANCAKE_V3_SWAP_TOPIC = "0x19b47279256b2a23a1665c810c8d55a1758940ee09377d4f8d26497a3577dc83"
V4_SWAP_TOPIC = "0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f"
NATIVE_ETH = "0x" + "0" * 40
INT128_MAX = 2**127 - 1


def _words(data: str, n: int) -> list[str]:
    body = data.removeprefix("0x")
    if len(body) != 64 * n:
        raise ValueError(f"expected {n} words, got {len(body) / 64}")
    return [body[i * 64 : (i + 1) * 64] for i in range(n)]


def _signed(word: str, bits: int = 256) -> int:
    v = int(word, 16)
    return v - (1 << bits) if v >= 1 << (bits - 1) else v


def decode_v2(data: str) -> tuple[int, int, int, int]:
    """V2 Swap data: amount0In, amount1In, amount0Out, amount1Out (all uint256)."""
    a0i, a1i, a0o, a1o = (int(w, 16) for w in _words(data, 4))
    return a0i, a1i, a0o, a1o


def decode_v3(data: str) -> tuple[int, int, int, int, int]:
    """V3 Swap data: amount0 (int256), amount1 (int256), sqrtPriceX96 (uint160),
    liquidity (uint128), tick (int24, sign-extended to 256 bits)."""
    w = _words(data, 5)
    return _signed(w[0]), _signed(w[1]), int(w[2], 16), int(w[3], 16), _signed(w[4])


def decode_pancake_v3(data: str) -> tuple[int, int, int, int, int]:
    """PancakeSwap V3 Swap data: the five Uniswap V3 fields (same signs: positive = into the pool), then
    protocolFeesToken0 and protocolFeesToken1 (uint128), which stay in the pool and are not needed."""
    w = _words(data, 7)
    return _signed(w[0]), _signed(w[1]), int(w[2], 16), int(w[3], 16), _signed(w[4])


def decode_v4(data: str) -> tuple[int, int, int, int, int, int]:
    """V4 Swap data: amount0 (int128), amount1 (int128), sqrtPriceX96 (uint160), liquidity
    (uint128), tick (int24), fee (uint24, pips). V4 amounts are from the *swapper's* side: negative
    means the swapper paid the pool (checked on the data: when the price falls, i.e. token0 is sold
    into the pool, amount0 is negative in 200,581 of 200,590 cases). This is the opposite of V3, so
    the pool's change is (-amount0, -amount1)."""
    w = _words(data, 6)
    return _signed(w[0]), _signed(w[1]), int(w[2], 16), int(w[3], 16), _signed(w[4]), int(w[5], 16)


def normalise(net0: int, net1: int, token0: str, token1: str):
    """net0/net1 = change in the pool's balance of token0/token1 caused by the swap.
    Returns (token_in, token_out, amount_in, amount_out) or None if not a one-way swap."""
    if net0 > 0 > net1:
        return token0, token1, net0, -net1
    if net1 > 0 > net0:
        return token1, token0, net1, -net0
    return None


COLUMNS = (
    "block_number", "tx_index", "log_index", "tx_hash", "tx_from", "tx_to", "pool", "venue",
    "token_in", "token_out", "amount_in", "amount_out", "fee_ppm",
    "sqrt_price_x96", "liquidity", "tick", "native_in", "native_out", "has_hooks",
)


def build_swaps(data_dir: str = "data/full") -> pl.DataFrame:
    """Uniform swap table for Uniswap V2 / Sushi V2 / Pancake V2 / Uniswap V3 (pools.parquet), the
    V2/V3-style pools of other factories (fork_pools.parquet, venue "fork_<factory>"), PancakeSwap V3
    (pancake_v3_pools.parquet) and Uniswap V4 (v4_pools.parquet; pool = 32-byte pool id). In V4, native ETH is mapped to WETH in
    token_in / token_out, with native_in / native_out flags; swaps in ETH/WETH pools are dropped
    (they would be a WETH -> WETH self-loop)."""
    d = Path(data_dir)
    tx_join = f"""join read_parquet('{d}/*__transactions__*.parquet') t
          on t.block_number = l.block_number and t.transaction_index = l.transaction_index"""
    legacy = duckdb.sql(f"""
        select l.block_number, l.transaction_index, l.log_index, l.transaction_hash,
               t.from_address, t.to_address, l.address, l.topic0, l.data,
               p.venue, p.token0, p.token1, p.fee_ppm,
               false, false, false
        from read_parquet('{d}/*__logs__*.parquet') l
        join (select pool, venue, token0, token1, fee_ppm from read_parquet('{d}/pools.parquet')
              union all
              select pool, venue, token0, token1, fee_ppm from read_parquet('{d}/fork_pools.parquet')
             ) p on p.pool = l.address
        {tx_join}
        where l.topic0 in ('{V2_SWAP_TOPIC}', '{V3_SWAP_TOPIC}')
    """).fetchall()
    legacy += duckdb.sql(f"""
        select l.block_number, l.transaction_index, l.log_index, l.transaction_hash,
               t.from_address, t.to_address, l.address, l.topic0, l.data,
               p.venue, p.token0, p.token1, p.fee_ppm,
               false, false, false
        from read_parquet('{d}/pancake_v3_swaps/*.parquet') l
        join read_parquet('{d}/pancake_v3_pools.parquet') p on p.pool = l.address
        {tx_join}
    """).fetchall()
    v4 = duckdb.sql(f"""
        select l.block_number, l.transaction_index, l.log_index, l.transaction_hash,
               t.from_address, t.to_address, l.topic1, l.topic0, l.data,
               'uniswap_v4', p.token0, p.token1, null,
               p.currency0 = '{NATIVE_ETH}', p.currency1 = '{NATIVE_ETH}', p.has_hooks
        from read_parquet('{d}/v4_swaps/*.parquet') l
        join read_parquet('{d}/v4_pools.parquet') p on p.pool = l.topic1
        {tx_join}
        where l.topic0 = '{V4_SWAP_TOPIC}' and p.token0 <> p.token1
    """).fetchall()
    cols: dict[str, list] = {k: [] for k in COLUMNS}
    dropped: dict[str, int] = {"legacy": 0, "v4": 0}
    for (bn, ti, li, th, fr, to, pool, topic, data, venue, t0, t1, fee, nat0, nat1, hooks) in (
        legacy + v4
    ):
        if topic == V2_SWAP_TOPIC:
            a0i, a1i, a0o, a1o = decode_v2(data)
            net0, net1, extra = a0i - a0o, a1i - a1o, (None, None, None)
        elif topic in (V3_SWAP_TOPIC, PANCAKE_V3_SWAP_TOPIC):
            net0, net1, sqrt_p, liq, tick = (
                decode_v3(data) if topic == V3_SWAP_TOPIC else decode_pancake_v3(data)
            )
            extra = (str(sqrt_p), str(liq), tick)
        else:
            a0, a1, sqrt_p, liq, tick, fee = decode_v4(data)
            net0, net1, extra = -a0, -a1, (str(sqrt_p), str(liq), tick)
        norm = normalise(net0, net1, t0, t1)
        if norm is None or max(norm[2], norm[3]) > INT128_MAX:
            dropped["v4" if topic == V4_SWAP_TOPIC else "legacy"] += 1
            continue
        token_in = norm[0]
        native_in = (nat0 if token_in == t0 else nat1) if topic == V4_SWAP_TOPIC else False
        native_out = (nat1 if token_in == t0 else nat0) if topic == V4_SWAP_TOPIC else False
        values = (bn, ti, li, th, fr, to, pool, venue, *norm, fee, *extra, native_in, native_out,
                  hooks)
        for k, v in zip(cols, values, strict=True):
            cols[k].append(v)
    schema = {"block_number": pl.UInt32, "tx_index": pl.UInt32, "log_index": pl.UInt32,
              "amount_in": pl.Int128, "amount_out": pl.Int128, "fee_ppm": pl.UInt32,
              "tick": pl.Int32}
    df = pl.DataFrame(cols, schema_overrides=schema).sort("block_number", "log_index")
    print(f"decoded {df.height:,} swaps; dropped (non-one-way/oversized): {dropped}")
    return df
