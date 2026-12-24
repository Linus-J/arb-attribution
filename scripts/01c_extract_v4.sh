#!/usr/bin/env bash
# Uniswap V4 PoolManager logs: Swap and ERC-6909 Transfer (claim mint/burn/transfer) events in the
# window, and every Initialize event from the PoolManager's deployment (block 21,688,329) to the end
# of the window (pool registry). cryo skips chunks that already exist.
# Usage: scripts/01c_extract_v4.sh <first_block> <last_block> <out_dir>
# Topic hashes are checked against keccak of the event signatures in tests/test_topics.py.
set -euo pipefail
first=$1; last=$2; out=$3
set -a; . ./.env; set +a
export ETH_RPC_URL="$RPC_URL"
PM=0x000000000004444c5dc75cb358380d2e3de08a90
V4_DEPLOY=21688329
V4_SWAP=0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f
V4_INITIALIZE=0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438
ERC6909_TRANSFER=0x1b3d7edb2e9c0b0e7c525b20aaaef0f5940d2ed71663c7d39266ecafac728859
mkdir -p "$out/v4_swaps" "$out/v4_claims" "$out/v4_initialize" "$out/logs"
cryo logs --address $PM --topic0 $V4_SWAP --blocks "${first}:$((last + 1))" \
  --chunk-size 1000 --inner-request-size 50 --output-dir "$out/v4_swaps" --hex \
  --max-concurrent-requests 10 --requests-per-second 30 > "$out/logs/v4_swaps.log" 2>&1
cryo logs --address $PM --topic0 $V4_INITIALIZE --blocks "${V4_DEPLOY}:$((last + 1))" \
  --chunk-size 100000 --inner-request-size 5000 --output-dir "$out/v4_initialize" --hex \
  --max-concurrent-requests 10 --requests-per-second 30 > "$out/logs/v4_initialize.log" 2>&1
cryo logs --address $PM --topic0 $ERC6909_TRANSFER --blocks "${first}:$((last + 1))" \
  --chunk-size 1000 --inner-request-size 100 --output-dir "$out/v4_claims" --hex \
  --max-concurrent-requests 10 --requests-per-second 30 > "$out/logs/v4_claims.log" 2>&1
