# Brief: check the newly found arbs on Etherscan

For a separate session with a browser. Same rules as `reports/milestone_3_etherscan_brief.md`: only
read public pages, do not sign in, connect a wallet or submit anything, and stop if Etherscan shows a check
you cannot pass normally. Please form your own view before reading `reports/milestone_3_verification.md`.

The detector now also finds arbs whose route splits over several pools, and arbs that use V2/V3-style pools
of factories outside the five named venues. The rows to check are in `reports/milestone_3_sample.json`
(seed 20261226). The sample you checked before is kept as `reports/milestone_3_sample_20261225.json`.

1. all 10 `new_largest`
2. the 20 `new_random`
3. if there is time, the `relies_on_netting` rows that were not in the old sample

For each transaction, besides facts and label as before:

- **Swaps:** `path_in[i]` was swapped for `path_out[i]` in `path_pools[i]`, for every i. If `route` is "split",
  no single walk uses every swap once, so `path_tokens` is empty and the order is only outwards from the
  start token.
- **Gross profit** is what the pools paid out net in `start_symbol` only. Profit in a second token is left out
  on purpose; please note it if you see it.
- **Fork pools** (venue `fork_...`): does the pool look like a real exchange pool, and did the tokens really
  move in and out of it?
- **Sandwich:** for `new_largest`, look in the block for an earlier transaction by the same From or To that
  made the opposite trade in the same pool at a loss.

Write the results to a new file, `reports/milestone_3_etherscan_2.md`. Do not edit other files.
