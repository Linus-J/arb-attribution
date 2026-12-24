#!/usr/bin/env bash
# PancakeSwap V3 Swap logs for the window. Its Swap event has two extra fields (protocol fees), so it has
# its own topic and 01_extract_chain.sh does not catch it. cryo skips chunks that already exist.
# About 1,000 eth_getLogs calls for the full window.
# Usage: scripts/01d_extract_pancake_v3.sh <first_block> <last_block> <out_dir>
# The topic hash is checked against keccak of the event signature in tests/test_topics.py.
set -euo pipefail
first=$1; last=$2; out=$3
set -a; . ./.env; set +a
export ETH_RPC_URL="$RPC_URL"
PANCAKE_V3_SWAP=0x19b47279256b2a23a1665c810c8d55a1758940ee09377d4f8d26497a3577dc83
mkdir -p "$out/pancake_v3_swaps" "$out/logs"
cryo logs --topic0 $PANCAKE_V3_SWAP --blocks "${first}:$((last + 1))" \
  --chunk-size 1000 --inner-request-size 50 --output-dir "$out/pancake_v3_swaps" --hex \
  --max-concurrent-requests 10 --requests-per-second 30 > "$out/logs/pancake_v3_swaps.log" 2>&1
