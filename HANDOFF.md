# Hand-off: MEV Arbitrage Attribution

**Working title:** `arb-attribution` (new repo; link back to `Linus-J/DEX-Arb-Analysis` in the README)
**Owner:** Linus Jeary
**Goal in one sentence:** For a fixed window of Ethereum mainnet blocks, find every DEX arbitrage that actually happened, classify it as *atomic* or *CEX–DEX*, and measure how its profit was split between the **searcher**, the **builder** and the **proposer** (validator).

This is a research project. Correctness, clear methodology and an honest write-up matter more than speed or coverage.

---

## 1. Background the agent needs

The previous project (`DEX-Arb-Analysis`) scanned reserves *after* each block to find arbitrage. It found almost nothing, and that is expected: arbitrage is captured *inside* blocks.

- **Atomic arbitrage:** one transaction that swaps through two or more pools in a cycle (for example WETH → X → WETH) and ends with more of the starting token. Usually a backrun placed right after the swap that moved the price, delivered to a builder as a bundle.
- **CEX–DEX arbitrage:** usually one swap at or near the top of a block that moves a DEX pool towards the current centralised-exchange price. The trader hedges on a CEX off-chain, so on-chain it does not look profitable by itself. This is the on-chain trace of what the literature calls LVR (loss-versus-rebalancing).

How the profit flows (today, before enshrined PBS / EIP-7732 reaches mainnet):

```
searcher --(priority fee and/or direct ETH transfer to block fee recipient)--> builder
builder  --(bid paid to proposer, usually via a final tx in the block)-------> proposer
relays publish the bid value of each delivered block (MEV-Boost relay data API)
```

Do **not** assume this structure holds after the Glamsterdam upgrade. Restrict the analysis window to blocks before ePBS activates on mainnet, and record the window in the README.

---

## 2. Scope

### In scope (v1)
- Ethereum mainnet only.
- One analysis window: **7 consecutive days** (about 50,000 blocks). Choose a recent window and record its first and last block numbers.
- Venues: Uniswap V2, Uniswap V3, SushiSwap V2, PancakeSwap V2 (Ethereum). Add others only after v1 works.
- Atomic arbitrage detection and profit split.
- CEX–DEX arbitrage detection (heuristic) using Binance historical prices.
- Relay bid data join for the proposer's share.
- A write-up with charts.

### Out of scope (v1)
- Live trading, bundle submission or any transaction signing. **No private keys anywhere in this repo.**
- Sandwich attacks, liquidations, JIT liquidity (can be v2 extensions; note them if they show up).
- L2s and other chains.

---

## 3. Suggested stack and layout

- **Extraction:** [`cryo`](https://github.com/paradigmxyz/cryo) (Paradigm's Rust CLI) to pull blocks, transactions, logs and traces to Parquet. Check which datasets it supports for traces and native ETH transfers before relying on them.
- **Analysis:** Python 3.11+, `polars` and/or `duckdb` over Parquet, `matplotlib` for charts. Pin versions in `pyproject.toml`.
- **Counterfactual simulator (milestone 6):** reuse the Rust V2/V3 swap maths from `DEX-Arb-Analysis` (`v3_pool.rs`, `crossed_pair.rs`) after applying the fixes in section 7. Expose it to Python via a small CLI or PyO3, whichever is simpler.
- **RPC:** an archive node endpoint with trace support (Alchemy, QuickNode or similar). Read it from `.env`; commit only `.env.example`.

```
arb-attribution/
  README.md              # question, method, window, results, limitations
  .env.example           # RPC_URL=, RELAY_URLS=, no keys committed
  pyproject.toml
  data/                  # gitignored; Parquet outputs
  scripts/
    01_extract_chain.sh  # cryo commands for the window
    02_fetch_relays.py   # relay bid traces for the window
    03_fetch_cex.py      # Binance historical data
  src/arb_attribution/
    pools.py             # pool registry: address, venue, tokens, fee
    swaps.py             # decode Swap events into a uniform table
    atomic.py            # atomic arb detector
    cexdex.py            # CEX-DEX heuristic detector
    split.py             # searcher / builder / proposer accounting
    pricing.py           # token -> ETH valuation at each block
  notebooks/             # exploration only; final figures come from scripts
  tests/
  report/                # figures + write-up
```

---

## 4. Data sources

| Data | Source | Notes |
|---|---|---|
| Blocks, txs, receipts, logs | Archive RPC via `cryo` | Logs: V2 `Swap`, V3 `Swap`, `Sync`. Keep `transaction_index` and `log_index` for ordering. |
| Internal ETH transfers (coinbase payments) | Traces via `cryo` or `trace_block` | Needed to see direct payments to the block's fee recipient. |
| Pool metadata | Factory `PairCreated` / `PoolCreated` events | Token addresses, decimals, fee tier. Cache once. |
| Proposer payments | MEV-Boost relay data API: `/relay/v1/data/bidtraces/proposer_payload_delivered` on each major relay | Gives `value` (bid paid to proposer), `builder_pubkey`, `block_number`. Query several relays; deduplicate by block. Respect rate limits. Blocks with no relay record were probably built locally by the validator: flag them, don't drop them silently. |
| CEX prices | Binance public historical data (`data.binance.vision`), ETHUSDT and the main token pairs | 1-second klines or trades if available for the window. |
| Token prices in ETH | WETH pools in the chain data | For valuing non-WETH profits at each block. |

Before building on any endpoint, make one manual request and confirm the response schema matches what this document says. If it doesn't, follow the real schema and note the difference in the README.

---

## 5. Methodology

### 5.1 Swap table
One row per decoded swap: `block_number, tx_index, log_index, tx_hash, tx_from, tx_to, pool, venue, token_in, token_out, amount_in, amount_out, fee`. Normalise V2 (`amount0In/1In/0Out/1Out`) and V3 (signed `amount0/amount1`) into the same shape. Unit-test the decoding on a few hand-checked transactions.

### 5.2 Atomic arbitrage detector
A transaction is an atomic arb candidate if:
1. It contains ≥ 2 swaps.
2. The swaps form a cycle: the first `token_in` equals the last `token_out`, and each hop's output token feeds the next hop's input token.
3. The net balance change of the executing address (usually `tx.to`, a bot contract) in the start token is positive, once token transfers in and out are summed.

Record `gross_profit` in the start token and in ETH. Flag (don't discard) transactions that fail condition 3 but pass 1–2. They may be sandwiches, liquidations or arbs that lost money, and they're worth a count in the write-up.

Validate: hand-check at least 20 random positives and 20 random near-misses on Etherscan, and report the precision you find.

### 5.3 CEX–DEX arbitrage detector (heuristic, label it as such)
A swap is a CEX–DEX candidate if:
1. It is the only swap in its transaction (or the transaction is one leg of a simple pattern).
2. It sits near the top of the block (for example within the first N transactions; tune and report N).
3. It moves the pool's price **towards** the Binance mid-price at the block timestamp, and the pre-trade gap between pool and CEX exceeds the pool fee plus a margin.
4. The sender pays the builder an unusually large amount relative to gas used.

Estimate profit as `(CEX price − DEX execution price) × size − pool fee − payment to builder`, using the CEX price at block time. State clearly that the hedge leg is unobserved and the profit is an estimate. Look up the academic work on non-atomic (CEX–DEX) arbitrage on Ethereum and compare the method with it in the write-up.

### 5.4 Profit split
For each arb (atomic or CEX–DEX), in ETH:

- `searcher_gross` = profit before any payments (5.2 / 5.3).
- `paid_to_builder` = `priority_fee_per_gas × gas_used` + any direct ETH transfers from the transaction to the block's fee recipient (from traces).
- `searcher_net` = `searcher_gross − paid_to_builder − base_fee × gas_used`.

At block level:
- `builder_revenue` = sum of priority fees + direct transfers to the fee recipient.
- `proposer_payment` = relay `value` for that block.
- `builder_margin` = `builder_revenue − proposer_payment`. This can be negative; builders sometimes subsidise blocks to win them. Report it, don't clip it.

Attribute the proposer's share of an individual arb in proportion to that arb's share of the block's builder revenue, and say this is an allocation choice, not an observed quantity.

### 5.5 Questions the write-up should answer
1. How much arbitrage profit was there in the window, split into atomic vs CEX–DEX?
2. What share of each arb's gross profit went to searcher, builder and proposer? Show the distribution, not just the mean.
3. How concentrated is it? Top searchers (by executing address) and top builders by share.
4. Is there a relationship between arb size and the share the searcher keeps?
5. How does it vary by venue and pool fee tier?
6. (Milestone 6) How close did realised atomic arbs get to the optimal size given the pre-arb pool state?

---

## 6. Milestones and acceptance criteria

| # | Milestone | Done when |
|---|---|---|
| 0 | Repo skeleton | Layout above, `.env.example`, `pyproject.toml`, CI running `pytest` and a linter. No secrets in history. |
| 1 | Chain extraction | Parquet files for the full window; row counts and block range printed by a check script; one-day sample runs in under an hour. |
| 2 | Swap table + pool registry | Decoding tests pass on hand-checked V2 and V3 transactions; table covers all four venues. |
| 3 | Atomic arb detector | Precision from the manual check reported; counts and total profit for the window. |
| 4 | Relay join + profit split | Every block marked relay-delivered or not; split computed for every atomic arb; totals reconcile (searcher + builder + proposer + base fee = gross, within rounding). |
| 5 | CEX–DEX detector | Heuristic documented, thresholds justified, sensitivity table for the main thresholds. |
| 6 | Counterfactual sizing | Rust simulator (with fixes from section 7) gives the optimal input for a sample of atomic arbs; realised vs optimal plotted. |
| 7 | Write-up | README with question, data, method, results (5–8 figures), limitations and next steps. Figures regenerate from one command. |

Stop and report back to Linus after milestones 1, 3 and 4 with a short summary, numbers and anything surprising, before continuing. Write that report to a file as described in section 6.2 so it can be checked automatically.

### 6.2 Checkpoint reports and automatic verification

At milestones 1, 3 and 4 (and optionally 5), the implementation session writes `reports/milestone_<N>.md` and then stops. Each report must contain:

1. **Summary:** what was built, block range covered, row counts, headline numbers.
2. **Reconciliation checks** (milestone 4): totals for searcher, builder, proposer and base fee vs gross, and the largest discrepancy.
3. **Verification sample:** a table of 20 transaction hashes chosen at random (seeded, seed recorded) plus the 5 largest by profit, each with the values the pipeline computed: block number, tx index, classification, tokens and pools in the path, gross profit, payment to builder, and (milestone 4) the relay `value` for the block.
4. **Known doubts:** anything the session is unsure about.

Verification is done separately, in a browser:

- Open each sampled transaction on Etherscan (`https://etherscan.io/tx/<hash>`) and compare the swaps, token transfers, gas, priority fee and any ETH sent to the block's fee recipient with the report's values.
- For milestone 4, open the block on Etherscan and a relay explorer (for example the Flashbots relay's data page or a public MEV-Boost dashboard) to confirm the builder and the bid value.
- Write the results to `reports/milestone_<N>_verification.md`: one row per transaction (match / mismatch / unclear, with a note), plus overall precision.

Do not start the next milestone until the verification file exists and Linus has read it. If precision on the sample is below 90% for a detector, fix the detector first.

The verifier only reads public pages. It never signs in, connects a wallet or submits anything.

---

## 7. Known bugs to fix before reusing code from `DEX-Arb-Analysis`

1. `v3_pool.rs::simulate_swap`: when moving down (`zero_for_one`), the next-tick search uses `range(..tick_current)` and skips the current tick. Uniswap's search includes it. Use `..=tick_current`.
2. `v3_pool.rs`: ticks outside the scanned bitmap window are treated as constant liquidity out to MIN/MAX tick. Return `None` or cap the input at the edge of the scanned window.
3. `crossed_pair.rs`: the 0.3% fee is hard-coded for every V2 fork. Store the fee per venue and check each fork's actual fee.
4. Gas is subtracted from the input rather than from profit. Not needed here, but don't carry the pattern over.
5. All pool state used for one simulation must come from the same block.

Add unit tests for 1 and 2 that fail on the old code and pass on the new.

---

## 8. Ground rules

- No private keys, no transaction signing, no bundle submission.
- Never commit `.env` or any RPC URL that contains a key.
- Every number in the write-up must come from a script in the repo, not a notebook cell.
- Prefer a smaller window done correctly over a larger one done roughly.
- When a heuristic involves a threshold, report how the results change when it moves.
- If something in this document turns out to be wrong (an endpoint, a schema, a protocol detail), follow the evidence, fix it, and note the change in the README.

---

## 9. References to read first

- Daian et al., "Flash Boys 2.0" (2019): origin of MEV.
- Milionis, Moallemi, Roughgarden, Zhang, "Automated Market Making and Loss-Versus-Rebalancing" (2022).
- Flashbots docs: MEV-Boost, relays and the relay data API.
- Academic work on non-atomic / CEX–DEX arbitrage on Ethereum (search for recent papers; compare the method in 5.3).
- EIP-7732 (enshrined PBS): to understand why the window must predate it.
