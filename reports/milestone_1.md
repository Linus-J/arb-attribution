# Milestone 1: chain extraction

## Summary
Extracted the full 7-day window from Ethereum mainnet (Alchemy archive RPC, `cryo` 0.3.2).

- Window: 2026-12-07 00:00:00 UTC to 2026-12-13 23:59:59 UTC (`config/window.json`)
- Blocks: **26,574,610 to 26,624,786** (50,177 blocks). Glamsterdam/ePBS is not on mainnet yet
  (testnet only as of 2026-12-21; mainnet target 2027-01-26, unconfirmed), so the window is safe.

| Dataset | Source | Rows | Notes |
|---|---|---:|---|
| blocks | cryo | 50,177 | every block present |
| transactions | cryo | 13,171,543 | 262.5 per block; 1.22% failed; no duplicate hashes; includes `gas_used`, effective `gas_price`, `success` |
| logs | cryo | 30,861,321 | V2 Swap 447,519; V2 Sync 451,335; V3 Swap 938,903; ERC20 Transfer 28,280,513; WETH Deposit 346,242; WETH Withdrawal 396,809 |
| coinbase_payments | `scripts/01b_fetch_coinbase_payments.py` | 366,130 | direct ETH transfers to the block fee recipient, 1,670.24 ETH total; 45,634 blocks have at least one; 18 are selfdestruct refunds |

Size on disk: about 8 GB. `uv run python scripts/check_extract.py data/full` reprints the counts above.

## Changes from HANDOFF.md
- **Traces:** Alchemy's free tier blocks `trace_block`; Pay As You Go was enabled.
- **`cryo native_transfers` replaced.** It stalled repeatedly (idle process, one connection), would have
  produced 20+ GB, and it **counts failed (reverted) transfers**: on a 250-block comparison it reported
  3 more payments than my fetcher, and each was a trace with error "Insufficient balance for transfer"
  (their values sum exactly to the difference, 290,486,980,313,088 wei). The replacement keeps only
  successful `call` traces (callType `call`, value > 0, `to` = block author) not nested under a failed call,
  plus selfdestruct refunds to the author.
- Extraction speed: the one-day sample took 2h17m (target was under 1h). The full window took several
  hours because of stalls and restarts, not steady-state speed.

## Reconciliation checks (milestone 4)
Not applicable yet.

## Verification sample
Not required at milestone 1 (it starts at milestone 3). The fetcher was checked against `cryo` on blocks
26,591,860 to 26,592,109: 2,429 payments (mine) vs 2,432 (cryo), difference fully explained above.

## Known doubts
- **Fee recipient = block `author`.** I assume this equals the builder's payout address. Some builders
  use a fee recipient different from the address that pays the proposer. Check in milestone 4 against relay data.
- **10 blocks have no transactions** (gas used 0); four of them are 26577679, 26577792, 26577958 and
  26579669. Plausibly genuinely empty; not yet confirmed on Etherscan.
- **29 blocks have no logs** because they contain only 1 or 2 plain ETH transfers (21,000 to 50,800 gas). Benign.
- **WETH Deposit topic** also matches non-WETH contracts (64-byte data variants). Filter by WETH address.
- **Event hashes** were checked by data length (V2 Swap 128 B, V3 Swap 160 B, Sync 64 B), not recomputed from the signatures.
- **Alchemy cost** was not measured; check the dashboard.
- **42 leftover cryo `native_transfers` files** sit in `data/full` (gitignored, unused). Safe to delete.
- Coverage: `trace_block` was used, not `debug_trace*`; nested value transfers inside precompile/CREATE
  paths are not covered beyond the `call` and selfdestruct cases.
