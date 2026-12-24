# Brief: check milestone 3 on Etherscan

For a separate session with a browser. Only read public pages. Do not sign in, connect a
wallet or submit anything. If Etherscan shows a check you cannot pass normally, stop and tell Linus.

Please form your own view before reading `reports/milestone_3_verification.md`, which holds the
results of the session that wrote the detector.

## What to check

`reports/milestone_3_sample.json` lists the sampled transactions. Each has an `etherscan` link, a
`sample_group` and the values the pipeline computed. Check, in this order:

1. all 5 `largest`
2. all 8 `sandwich_close`, together with the transaction in `sandwich_id` (the opening half)
3. the 20 `random_positive`
4. the 20 `random_near_miss`
5. if there is time, `third_party` and `relies_on_netting`

## For each transaction

- **Facts:** block, position in block, gas and priority fee, and ETH sent to `fee_recipient` (internal
  transactions tab) match `block_number`, `tx_index`, `priority_fee_eth`, `coinbase_eth`.
- **Swaps:** the ERC-20 transfers follow `path_symbols` through `path_pools`. Uniswap V4 pools are ids,
  not addresses: their transfers go to and from the PoolManager
  `0x000000000004444c5dc75cb358380d2e3de08a90`.
- **Label:** `atomic_arb` means the pools paid out `gross_profit_start_units` of `start_symbol`, only the
  trader's side and the builder gained, and no user paid for it.
- **Sandwich:** for the 5 largest, open the block and look for an earlier transaction with the same From
  or To that made the opposite trade in the same pool. For `sandwich_close`, confirm the opening half
  does that at a loss close to the later gain.

## Output

Write `reports/milestone_3_etherscan.md`: one row per transaction (match / mismatch / unclear, with a
short note), then the share of `atomic_arb` rows that are correct. Do not edit other files.
