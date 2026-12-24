# Method notes

How each step was built, what was measured on the way, and where the work differs from the plan in `HANDOFF.md`.
The [README](../README.md) has the question, the results and the limitations. Paths are relative to the root of the repo.

## Window
2026-12-07 to 2026-12-13 UTC, blocks 26,574,610 to 26,624,786 (50,177 blocks). The window predates
Glamsterdam/ePBS on mainnet. See `reports/milestone_1.md` for the extraction details, including why
`cryo native_transfers` was replaced by `scripts/01b_fetch_coinbase_payments.py`.

## Reproduce extraction
```
cp .env.example .env   # set RPC_URL (archive node with trace_block)
uv sync
uv run python scripts/00_find_window.py 2026-12-07 2026-12-13
scripts/01_extract_chain.sh 26574610 26624786 data/full
uv run python scripts/01b_fetch_coinbase_payments.py
uv run python scripts/check_extract.py data/full
```

## Pool registry and swap table (milestone 2)
Scripts: `01c_extract_v4.sh` and `01d_extract_pancake_v3.sh` (extra logs) → `02a_probe_pools.py` → `02b_build_registry.py` → `02f_build_v4_registry.py` →
`02g_build_fork_registry.py` → `02i_build_pancake_v3_registry.py` → `02c_build_swaps.py` → `02d_validate_swaps.py` (and `02e_check_v2_fees.py`).

- **Deviation from HANDOFF.md:** pools are discovered from the Swap logs in the window and confirmed
  against their factory (`getPair` / `getPool` must return the same address), not by scanning every
  factory `PairCreated`/`PoolCreated` event since deployment. It is far cheaper and covers every pool
  that traded, which is all this study needs.
- **Coverage:** 17,345 contracts emitted a V2/V3-style Swap; 15,716 are verified pools of the four
  in-scope venues (Uniswap V2 8,875; Uniswap V3 6,083; Sushi V2 670; Pancake V2 88). They account for
  1,167,057 of 1,386,422 swap events (84.2%). The rest are pools of other factories (next point).
- **Fork pools (added after the Etherscan check):** the other 1,629 pools made 219,365 swaps. An unknown
  factory would vouch for its own pools, so they are admitted on evidence instead: in at least 95% of a
  pool's transactions its Swap events must match real ERC20 transfers in and out of it. 1,550 pools with
  216,085 events pass (98.5%); 7 pools that falsely name an in-scope factory are rejected. Venues are
  labelled by factory address (`fork_<address>`). Reported fees are labels only, since some forks use
  other units; the detector never uses fees. Admitted: `fork_pools.parquet`; all: `fork_pools_all.parquet`.
- **PancakeSwap V3 (added after the second Etherscan check):** its Swap event carries two extra fields, so it
  has its own topic, which the first extraction did not download. `01d_extract_pancake_v3.sh` fetches it
  (about 1,000 `eth_getLogs` calls). 245 contracts emit it: 206 are confirmed
  by PancakeSwap's factory and 36 more, of other factories, pass the same transfer test as the fork pools;
  3 fail it. Registry: `pancake_v3_pools.parquet`.
- **Swap table (V2/V3 venues):** 1,165,027 swaps. 2,030 were dropped: 1,816 have one side equal to zero (dust whose
  output rounded to 0), 212 have amounts above 2^127 (fake tokens), 2 are not one-way swaps.
- **Uniswap V4 (added later):** 233,174 pools initialised since deployment; 823,648 of the window's
  833,447 V4 swaps decoded (the rest are swaps in the 12 ETH/WETH pools, dropped as self-loops, and
  8,432 non-one-way swaps, mostly hook-settled swaps with zero amounts). Total swap table:
  1,988,675 swaps, 2,204,672 with the fork pools and 2,242,451 with PancakeSwap V3. Single-V4-swap transactions match Transfer logs about 99% for pools without hooks
  and 72-85% for pools with hooks.
- **Fees (measured, not assumed):** implied fee from pool reserves is 0.300% for Uniswap V2 and Sushi V2
  and 0.250% for PancakeSwap V2 (medians and 10th/90th percentiles agree to 5 decimals). V3 uses the
  pool's own fee tier.
- **Independent validation:** every swap is matched against ERC20 `Transfer` logs of the same
  transaction (pool received `amount_in`, sent `amount_out`, exact value). 97.7% match overall;
  V3 99.4%, Sushi V2 99.3%, Pancake V2 99.7%, Uniswap V2 93.8%. The Uniswap V2 misses are concentrated
  in tax / fee-on-transfer meme tokens (for example the Ghost/WETH pool fails 6,122 of 6,122): the pool
  receives less than the amount transferred. These are a token property, not a decoder error.
- **Bug found on the way:** my first batched RPC helper turned throttled calls into "no result"
  (it made 85% of pools look factory-less). It now retries transient errors and only treats a genuine
  revert as `None`.

## Atomic arbitrage detector (milestone 3)
Scripts: `03_detect_atomic.py` (→ `data/full/atomic.parquet`) → `03e_coverage_steps.py` (what each step changes) → `03b_report_atomic.py`
(→ `reports/milestone_3.md`, `reports/milestone_3_sample.json`). Method: `src/arb_attribution/atomic.py`.

- **Cycle:** at least 2 swaps in at least 2 distinct pools whose token flows form one closed loop in
  any order (nested flash swaps log inner-first; the strict log-order chain is recorded as well).
- **Split routes** (added after the Etherscan check): a route that goes out through two pools and back
  through one has unequal swap counts, so a transaction is also a cycle if the pools together gained no
  token and lost at least one. The test is exact, because a 1% tolerance lets in a 61 ETH sandwich half.
  `03e_coverage_steps.py` measures what this, the fork pools and PancakeSwap V3 each add.
- **Traces cost money**, so `03_detect_atomic.py` uses those on disk and prints what the missing ones would
  cost; `--fetch-traces` downloads them. The report refuses to publish while any are missing.
- **Deviation from HANDOFF.md, gross profit:** gross profit is the *pool flow* in the start token
  (what the cycle's pools paid out minus what they took in). The handoff's executor-balance test
  (condition 3) is kept as a required confirmation. Using executor balance as the profit counted WETH
  that reached the bot from outside the swaps (for example a loan repaid in native ETH) as arbitrage
  profit.
- **Start token and other-token check:** the start token is the largest positive pool flow the
  executor kept. A cycle is rejected as a net trade (`cycle_other_token_loss`) when the other tokens'
  negative pool flows, net of their positive pool flows, exceed 1% of the profit. Netting matters
  because a leg on an unseen venue (for example Curve or Balancer) leaves a mirror-image pair of pool flows
  in the in-scope legs; the result is insensitive to the 1% (see the report's sensitivity table).
- **Near misses are kept and labelled:** `cycle_other_token_loss` (a net trade of one token for
  another, or an arb with a leg on an uncovered venue), `cycle_profit_elsewhere` (somebody outside the
  pools lost), `cycle_external_inflow`, `cycle_loss`.
- **Sandwiches are not arbs** (found in verification): the closing half of a sandwich is a closed cycle
  with a large profit that only takes back an earlier loss. Cycles by the same bot in the same block
  are linked and labelled `sandwich_open` / `sandwich_close`. Before this, the headline was 196.42 ETH,
  most of it false.
- **Profit sent to a third address** is still an arb if nobody outside the pools came out behind. This
  relaxes the handoff's condition 3.
- **Paths** are listed in the order the tokens moved, not log order. `path_cycles` separates several cycles in
  one transaction; `uncovered_in` / `uncovered_out` mark a path with a leg on a venue we do not decode.
- **Verification:** `03c_verify_sample.py` (balance sheets from public nodes, no detector code) and
  `03d_check_sandwiches.py`; results in `reports/milestone_3_verification.md`. Independent check on
  Etherscan: `reports/milestone_3_etherscan.md`.
- **Prices** use each token's larger market, WETH or stablecoins, over the window.
- **Uniswap V4** (added after the first run, which missed it although V4 has more swaps in the window
  than any other venue): pools come from every `Initialize` event since the PoolManager's deployment
  (`scripts/01c_extract_v4.sh`, `02f_build_v4_registry.py`). V4 Swap amounts are from the swapper's
  side (the opposite sign to V3; checked on the data). Native ETH is treated as WETH in the token graph
  and the executor's native ETH comes from traces for every cycle (`src/arb_attribution/traces.py`).
  ERC-6909 claim mints and burns on the PoolManager (`v4_claims`) count in the executor's balance, the
  PoolManager is never part of the executor (EIP-7702 accounts call it directly), and its transfers
  to the fee recipient count as payments by the executor (found in code review). V4 pools with
  hooks validate less well against Transfer logs, so totals are also reported without them.
- **Coverage limitation:** Curve, Balancer and other venues with their own Swap event are still missing, so counts
  and profit are a lower bound. `02h_find_missing_venues.py` (run after the detector) lists contracts that behave
  like exchanges in the token transfers but are not decoded.

## Relay data and profit split (milestone 4)
Scripts: `04a_fetch_relays.py` → `04b_split.py` → `04c_check_blocks.py` → `04d_report_split.py`
(→ `reports/milestone_4.md`, `reports/milestone_4_sample.json`). Method: docstrings of
`src/arb_attribution/blocks.py` and `split.py`.

- **Relays:** seven relays returned data, but Flashbots only from block 26,609,208 on (it no longer serves older
  records); all use the schema in HANDOFF.md. They match 46,229 of
  50,177 blocks by block hash and never disagree on a value. bloXroute's max-profit relay is gone (its host name no
  longer resolves).
- **Blocks without a relay record** are told apart by the payment at the end of the block: 724 were built by a
  builder that paid somebody there (437 of them probably delivered by Flashbots), 3,224 by the validator itself.
- **Difference from HANDOFF.md, relay value:** the relay `value` is the growth of the proposer's balance, not
  strictly the builder's payment. In 9,267 blocks it is larger, by 3.42 ETH in total, mostly tiny amounts. The relay
  value is used as the handoff says; the report gives the result with on-chain payments too (almost the same).
- **How builders pay:** mostly through the contract `0xfeeeeee4…`, whose calldata names the recipient. The
  payment is often not the block's last transaction.
- **Builder revenue** leaves out the priority fees a builder pays to itself. Checked against the real change of
  the fee recipient's balance: exact to the wei in all 467 blocks tested.
- **Allocation, not observation:** a block has one bid, so each arb's payment is divided between builder and
  proposer in the proportion of the whole block.

## CEX-DEX detector (milestone 5)
Scripts: `05a_fetch_cex.py` → `05b_detect_cexdex.py` → `05c_check_cexdex.py` → `05d_report_cexdex.py`
(→ `reports/milestone_5.md`, `reports/milestone_5_sample.json`). Method: docstring of `src/arb_attribution/cexdex.py`.

This is a heuristic: the trade on the exchange is never seen, and the profit is an estimate at Binance prices.

- **Prices:** Binance 1-second candles from `data.binance.vision`, checked against Binance's checksums. Tokens are
  matched by symbol and kept only if DEX and Binance prices agree. Dollar tokens must be worth about a dollar on
  Binance (FRAX there is another asset than the old FRAX dollar).
- **Difference from HANDOFF.md, who trades:** instead of the position in the block and an unusually large payment, each
  operator is tested statistically for trading when Binance has just moved. Only 7% of the trades found are among the
  first 10 transactions of a block (with a third of the gross profit), and many pay the builder very little.
- **Placebo:** with Binance prices shifted by 10 minutes to 2 hours, no operator passes the test. This rules out chance, not other strategies that follow prices.
- **Published searchers:** `config/published_cexdex_searchers.json` holds the contracts listed by Wu et al. (2025).
  It is used only as a check.

## Counterfactual sizing (milestone 6)
Scripts: `06a_fetch_pool_state.py` → `cargo build --release --manifest-path sizing/Cargo.toml` → `06b_size_arbs.py` →
`06c_check_sizes.py` and `06e_check_states.py` → `06d_report_sizing.py` (→ `reports/milestone_6.md`, figures in `reports/figures/`).
After the first `06b`, run `06a --wide --yes` and `06b` again: it fetches more ticks for the few arbs that need them.

For each atomic arb, the pools are rebuilt as they were just before it, and a simulator in Rust (`sizing/`) finds the
input with the largest profit on the same route.

- **Paid RPC:** `06a` costs about 0.40 dollars on Alchemy; it prints an estimate and stops unless `--yes` is given.
  `06c` costs a few cents and starts at once, without asking.
- **Old code:** the V3 maths is ported from DEX-Arb-Analysis with the two tick bugs of HANDOFF.md section 7 fixed; the
  tests show the old behaviour next to the new one. A third difference was found: Uniswap also stops at the edge of each
  bitmap word (256 tick spacings), which changes the rounding.
- **Coverage:** only arbs whose swaps form loops that pass each output on in full, through Uniswap V2, V3, V4 without
  hooks, SushiSwap V2, PancakeSwap V2 and V3.
- **Native ETH in Uniswap V4** is always token0, although the swap table shows it as WETH.

## Write-up (milestone 7)
Scripts: `05d_report_cexdex.py` and `06d_report_sizing.py` (they save the numbers that the write-up needs) → `07a_collect_results.py`
(→ `reports/results.json`) → `07_write_up.py` (→ `README.md`, `reports/figures/`). Only the last one runs without the data.

- **Text:** `src/arb_attribution/writeup.py`. Do not edit `README.md` by hand; a test compares it with `reports/results.json`.
- **"Without the pushed blocks"** leaves out the 9 blocks and the block right after each.
