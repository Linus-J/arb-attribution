"""Find the block range for a UTC date window and write config/window.json.

Usage: uv run python scripts/00_find_window.py 2026-12-07 2026-12-13
First block = first block with timestamp >= start 00:00 UTC.
Last block  = last block with timestamp <= end 23:59:59 UTC.
"""

import json
import sys
from datetime import UTC, datetime, timedelta

from arb_attribution.rpc import block_timestamp, call


def first_block_at_or_after(ts: int, lo: int, hi: int) -> int:
    while lo < hi:
        mid = (lo + hi) // 2
        if block_timestamp(mid) >= ts:
            hi = mid
        else:
            lo = mid + 1
    return lo


def main(start: str, end: str) -> None:
    t0 = datetime.fromisoformat(start).replace(tzinfo=UTC)
    t1 = datetime.fromisoformat(end).replace(tzinfo=UTC) + timedelta(days=1)
    head = int(call("eth_blockNumber", []), 16)
    first = first_block_at_or_after(int(t0.timestamp()), 0, head)
    after_last = first_block_at_or_after(int(t1.timestamp()), first, head)
    last = after_last - 1
    out = {
        "start_utc": t0.isoformat(),
        "end_utc": (t1 - timedelta(seconds=1)).isoformat(),
        "first_block": first,
        "last_block": last,
        "n_blocks": last - first + 1,
        "first_block_ts": block_timestamp(first),
        "last_block_ts": block_timestamp(last),
        "note": "Window must end before Glamsterdam/ePBS activates on mainnet.",
    }
    with open("config/window.json", "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
