#!/usr/bin/env bash
# Extract chain data for a block range to Parquet with cryo; blocks/transactions/logs run in parallel.
# Usage: scripts/01_extract_chain.sh <first_block> <last_block> <out_dir>
#   full window: scripts/01_extract_chain.sh $(jq -r '.first_block,.last_block' config/window.json) data/full
# Env: CONC/RPS (concurrent requests / requests per second, default 20/60).
# Fee-recipient payments come from scripts/01b_fetch_coinbase_payments.py, not cryo: cryo
# native_transfers stalled on this window and counts failed (reverted) transfers.
# RPC URL is read from .env (RPC_URL) and passed to cryo via ETH_RPC_URL, not argv.
set -euo pipefail
first=$1; last=$2; out=$3
set -a; . ./.env; set +a
export ETH_RPC_URL="$RPC_URL"
mkdir -p "$out" "$out/logs"
common=(--blocks "${first}:$((last + 1))" --output-dir "$out" --hex)
fast=(--max-concurrent-requests "${CONC:-20}" --requests-per-second "${RPS:-60}")

# Event topic0 hashes (verified against the data: expected data lengths match)
V2_SWAP=0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822
V2_SYNC=0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1
V3_SWAP=0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67
ERC20_TRANSFER=0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef
WETH_DEPOSIT=0xe1fffcc4923d04b559f4d29a8bfc6cda04eb5b0d3c460751c2402c5c5cc9109c
WETH_WITHDRAWAL=0x7fcf532c15f0a6db0bd6d0e038bea71d30d808c7d98cb3bf7268a95bf5081b65

cryo blocks "${common[@]}" "${fast[@]}" --chunk-size 1000 > "$out/logs/blocks.log" 2>&1 &
pids=($!)
cryo transactions "${common[@]}" "${fast[@]}" --chunk-size 1000 > "$out/logs/transactions.log" 2>&1 &
pids+=($!)
cryo logs "${common[@]}" "${fast[@]}" --chunk-size 1000 --topic0 $V2_SWAP $V2_SYNC $V3_SWAP $ERC20_TRANSFER \
  $WETH_DEPOSIT $WETH_WITHDRAWAL > "$out/logs/logs.log" 2>&1 &
pids+=($!)
fail=0
for pid in "${pids[@]}"; do wait "$pid" || { echo "job $pid failed rc=$?" >&2; fail=1; }; done
exit $fail
