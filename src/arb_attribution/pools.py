"""Pool registry: which pools exist in the window, their venue, tokens and fee.

Pools are discovered from the Swap logs in the window and probed with eth_call (factory, tokens,
fee), then confirmed by asking the factory for the pool again (getPair / getPool). Fee is in
parts per million (3000 = 0.30%), the Uniswap V3 convention, for every venue.
"""

from collections import Counter

# factory address (lowercase) -> (venue, kind, fixed fee in ppm; None = read from pool)
FACTORIES: dict[str, tuple[str, str, int | None]] = {
    "0x5c69bee701ef814a2b6a3edd4b1652cb9cc5aa6f": ("uniswap_v2", "v2", 3000),
    "0xc0aee478e3658e2610c5f7a4a2e1777ce9e4f2ac": ("sushiswap_v2", "v2", 3000),
    "0x1097053fd2ea711dad45caccc45eff7548fcb362": ("pancakeswap_v2", "v2", 2500),
    "0x1f98431c8ad98523631ae4a59f267346ea31f984": ("uniswap_v3", "v3", None),
}


def word_to_address(word: str | None) -> str | None:
    """Last 20 bytes of a 32-byte eth_call result, lowercase 0x-hex; None for empty/zero."""
    if not word or len(word) < 66:
        return None
    addr = "0x" + word[-40:].lower()
    return None if addr == "0x" + "0" * 40 else addr


def word_to_int(word: str | None) -> int | None:
    return int(word, 16) if word and len(word) >= 3 else None


# ---------------------------------------------------------------------------- Uniswap V4
V4_POOL_MANAGER = "0x000000000004444c5dc75cb358380d2e3de08a90"
V4_INITIALIZE_TOPIC = "0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438"
NATIVE_ETH = "0x" + "0" * 40
DYNAMIC_FEE_FLAG = 0x800000


def decode_v4_initialize(topics: list[str], data: str) -> dict:
    """Initialize(bytes32 indexed id, address indexed currency0, address indexed currency1,
    uint24 fee, int24 tickSpacing, address hooks, uint160 sqrtPriceX96, int24 tick).
    Returns the pool key. fee may carry DYNAMIC_FEE_FLAG (the fee is then set per swap; the actual
    fee is in each Swap event)."""
    body = data[2:]
    w = [body[i * 64 : (i + 1) * 64] for i in range(5)]
    spacing = int(w[1], 16)
    if spacing >= 1 << 255:
        spacing -= 1 << 256
    return {
        "pool": topics[1].lower(),
        "currency0": "0x" + topics[2][-40:].lower(),
        "currency1": "0x" + topics[3][-40:].lower(),
        "fee_static": int(w[0], 16),
        "tick_spacing": spacing,
        "hooks": "0x" + w[2][-40:].lower(),
    }

# ERC-6909 Transfer(address caller, address indexed from, address indexed to, uint256 indexed id,
# uint256 amount), emitted by the PoolManager for claim mint (from 0), burn (to 0) and transfer;
# id is the currency address as a uint256
ERC6909_TRANSFER_TOPIC = "0x1b3d7edb2e9c0b0e7c525b20aaaef0f5940d2ed71663c7d39266ecafac728859"


# ---------------------------------------------------------------------------- fork pools
FORK_MIN_MATCH = 0.95
PANCAKE_V3_FACTORY = "0x0bfbcf9fa4f9c56b0f40a671ad40e0805a091865"


def fork_venue(factory: str | None) -> str:
    """Forks are labelled by factory address: most have no name we could confirm."""
    return "fork_" + (factory[2:10] if factory else "nofactory")


def infer_tokens(moved: dict[str, int]) -> tuple[str, str] | None:
    """(token0, token1) of a pool that does not answer token0()/token1(): the two tokens it moved most
    often, in address order (the order every V2/V3-style factory uses). None if there are not two."""
    top = sorted(moved, key=lambda t: (-moved[t], t))[:2]
    return (min(top), max(top)) if len(top) == 2 else None


def transfer_match(
    events: dict[str, list[tuple[int, int]]],
    moved: dict[str, list[tuple[str, int]]],
    token0: str,
    token1: str,
) -> float:
    """Share of the pool's transactions in which its Swap events are backed by real token transfers.
    events: {tx: [(net0, net1) per Swap log]}, positive = into the pool; moved: {tx: [(token, signed
    amount)]} from the tokens' Transfer logs. A pool can log anything, but it cannot fake a transfer of
    a real token. A transaction is backed if every leg of every swap has a transfer of exactly that
    amount (liquidity added in the same transaction, or a protocol fee sent out with each swap, moves
    extra tokens but does not make the swap wrong), or if the totals agree (a transfer tax splits one
    leg over several transfers)."""

    def backed(tx: str) -> bool:
        got = moved.get(tx, [])
        legs = [(t, v) for n0, n1 in events[tx] for t, v in ((token0, n0), (token1, n1)) if v]
        if not (missing := Counter(legs) - Counter(got)):
            return bool(legs)
        total: Counter = Counter()
        for sign, moves in ((1, legs), (-1, got)):
            for t, v in moves:
                total[t] += sign * v
        return bool(missing) and not (total[token0] or total[token1])

    return sum(map(backed, events)) / len(events) if events else 0.0
