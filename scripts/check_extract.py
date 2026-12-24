"""Print block range and row counts for an extraction directory.
Usage: uv run python scripts/check_extract.py data/sample
"""

import sys
from pathlib import Path

import duckdb

d = Path(sys.argv[1])
con = duckdb.connect()
for ds in ["blocks", "transactions", "logs"]:
    files = list(d.glob(f"*__{ds}__*.parquet"))
    if not files:
        print(f"{ds:18s} MISSING")
        continue
    g = str(d / f"*__{ds}__*.parquet")
    n = con.sql(f"select count(*) from read_parquet('{g}')").fetchone()[0]
    col = "block_number"
    lo, hi, nb = con.sql(
        f"select min({col}), max({col}), count(distinct {col}) from read_parquet('{g}')"
    ).fetchone()
    print(f"{ds:18s} files={len(files):3d} rows={n:>12,} blocks {lo}..{hi} distinct={nb}")

cb = list((d / "coinbase").glob("coinbase_payments_*.parquet"))
if cb:
    g = str(d / "coinbase" / "coinbase_payments_*.parquet")
    n, nb = con.sql(f"select count(*), count(distinct block_number) from read_parquet('{g}')").fetchone()
    print(f"{'coinbase_payments':18s} files={len(cb):3d} rows={n:>12,} blocks_with_payment={nb}")
else:
    print(f"{'coinbase_payments':18s} MISSING")
