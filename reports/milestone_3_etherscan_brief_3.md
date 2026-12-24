# Brief: check the newly found arbs on Etherscan

For a separate session with a browser. Same rules as `reports/milestone_3_etherscan_brief.md`: only
read public pages, do not sign in, connect a wallet or submit anything, and stop if Etherscan shows a check
you cannot pass normally. Please form your own view before reading `reports/milestone_3_verification.md`.

The detector now also reads PancakeSwap V3, which your second check found missing. The rows to check are in
`reports/milestone_3_sample.json` (seed 20261227), and `new_...` means added by PancakeSwap V3. The sample you
checked before is kept as `reports/milestone_3_sample_20261226.json`.

1. all 10 `new_largest`
2. the 20 `new_random`
3. `0xb78bb28e`, the arb where you found the missing swap (now recorded at 0.000425 ETH; not in the sample)

For each transaction, besides facts and label as before:

- **Swaps:** `path_in[i]` was swapped for `path_out[i]` in `path_pools[i]`, for every i. If `route` is "split",
  no single walk uses every swap once, so `path_tokens` is empty and the order is only outwards from the
  start token.
- **Gross profit** is what the pools paid out net in `start_symbol` only. Profit in a second token is left out
  on purpose; please note it if you see it.
- **PancakeSwap V3 and fork pools** (venue `pancakeswap_v3` or `fork_...`): does the pool look like a real exchange pool, and did the tokens really
  move in and out of it?
- **Sandwich:** for `new_largest`, look in the block for an earlier transaction by the same From or To that
  made the opposite trade in the same pool at a loss.

Write the results to a new file, `reports/milestone_3_etherscan_3.md`. Do not edit other files.
