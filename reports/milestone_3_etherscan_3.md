# Milestone 3: third independent check on Etherscan

Date: 2026-12-23. Sample: `milestone_3_sample.json`, seed 20261227 (same rows as the pinned copy
`milestone_3_sample_20261227.json`). All 10 `new_largest`, all 20 `new_random`, and `0xb78bb28e`.
`milestone_3_verification.md` was not read.

## Result

- **`atomic_arb` label: 31 of 31 correct.** Only `new_random` is a random sample: 20 of 20, which puts the
  true share among the arbs added by PancakeSwap V3 above about 83% (95% confidence interval).
- **Facts: no mismatches** in block, position, sender, contract, priority fee or ETH paid to the builder.
- **Swaps: 31 of 31 as listed**, in the right pools and directions.
- **Gross profit: 30 of 31 confirmed.** `0x1c33f51f` is recorded 4% too high; see Problem.
- **PancakeSwap V3 pools:** all 9 in the sample are real, and every swap matched real token transfers.
- **Sandwiches: no opening half found** for any of the 10 largest.
- **`0xb78bb28e` is fixed:** all 7 swaps and 0.000425002 ETH are right.

## Problem: a hooked V4 pool can keep part of the payout

[`0x1c33f51f`](https://etherscan.io/tx/0x1c33f51fb49685c9ffcf3cc4544240f44e6f7152a69e5ba70f09c6ad4f0509e0)
swaps in V4 pool `0x992c0ab6…`, which has a hook. Its Swap event says 0.036673295 ETH came out, but the Pool
Manager really paid 0.036667037. The missing 0.0000062583 ETH is exactly the error in gross: 0.000150806
recorded, 0.000144547 real. Two `Donate` events for the same pool sit next to the swap, so the hook probably
gave the difference to the pool's liquidity providers.

The report already warns that hooked pools are less certain. The data also already holds the right number for
this row: `executor_net_start` is 144547372181913.

Size, from the data on disk (commit c49b555), counting `atomic_arb` rows with `gross_source` pool_flow and
`profit_to` executor:

- This pool: 49 arbs, 0.0128 ETH. In 33 of them gross is more than 0.5% above executor net, by 0.0013 ETH in all.
- All hooked pools: 1,232 of 4,527 arbs, by 1.18 ETH in all. This is **not** an estimate of the error: executor
  net is also lower when a bot forwards profit to another address, which explains many of the 3,384 such rows
  (of 36,010) without a hooked pool.

## New largest (10)

| tx | result | recorded gross | route | note |
|---|---|---|---|---|
| [0x593fcd45](https://etherscan.io/tx/0x593fcd45524500a74324eb35f55f0f1e5f588034abe949a1c943537f359fa7e0) | match | 0.680966 WETH | 3 swaps, walk |  |
| [0xe11e16d2](https://etherscan.io/tx/0xe11e16d223a57027c6e6eac326693c5d75caa0db5e48df10bc5298b298969b9e) | match | 0.265024 WETH | 6 swaps, split |  |
| [0xd41aaf73](https://etherscan.io/tx/0xd41aaf73d52e7d6eb4acb4ea7d84b67b7d5274c4fea3f06f9cd52e4bba281957) | match | 0.139995 WETH | 3 swaps, split | the 0.000225 ETH left after the builder went to `0xdf95e44e…` |
| [0x958c1166](https://etherscan.io/tx/0x958c11663664c4170a57291888650c9c7012d34d43f4517495d5e700a829880e) | match | 0.135154 WETH | 5 swaps, split |  |
| [0xe27c60de](https://etherscan.io/tx/0xe27c60dedae77582357cf7e2ac0a21d209c93dcad9e79316a75cbd62f6f1d7dc) | match | 0.133734 WETH | 13 swaps, split | two more Swap events in V4 pool `0x4e804ff9…` have zero amounts; rightly left out |
| [0x2bde3093](https://etherscan.io/tx/0x2bde30932e28a73dffc7c317b2b6996e46d0f221f28577e387e1c11f3e8c710f) | match | 0.116731 WETH | 4 swaps, walk |  |
| [0x39a80d3b](https://etherscan.io/tx/0x39a80d3bd94885f283e4fb2ef4c23acb4e337ac407a7a3fd2030e1e5d225cc60) | match | 0.105299 WETH | 14 swaps, walk | two earlier trades through the same contract; see Sandwiches |
| [0xf2d97e8d](https://etherscan.io/tx/0xf2d97e8d5e0dfbaa15375eb4dbc4d540c57c735c550133e8ec8cb23c70545441) | match | 0.0682914 WETH | 3 swaps, walk |  |
| [0xc9a6d3e2](https://etherscan.io/tx/0xc9a6d3e23136132e998e909ce120a19bde3a47a1ecb43b83a4a6cfe1b6ef649e) | match | 0.063381 WETH | 60 swaps, split | 60 swaps, all confirmed; the 0.00336 ETH left went to `0x6d613781…` |
| [0x89f4b9e9](https://etherscan.io/tx/0x89f4b9e9acab6f36d44c69e55ff4a8eada662bc762851a317ded2e4893c769fc) | match | 0.0444893 WETH | 3 swaps, walk |  |

## Sandwiches

All transactions in the ten blocks that come before the sampled one were searched for the same sender or
contract. Only `0x39a80d3b` had any, both through its contract `0xcdbcf81d…`:

- [0x0331507a](https://etherscan.io/tx/0x0331507a91414dc3d311d5e055c0f4dfb0df795769feafc562c2b2a5a9c8e989)
  (position 28): a separate AAVE arb that gained 0.00645 WETH. The detector has it.
- [0xac8cbd19](https://etherscan.io/tx/0xac8cbd1979703df3918a023b3a6efba87a97e2f3062f3e73c0cf993b0e87c61b)
  (position 27): a separate DAI/USDC arb that gained 0.0282 WETH. The detector does **not** have it, because
  the last leg, 162.6 DAI to 0.109 WETH, went through Balancer, which is not decoded. This is the known
  coverage gap, not a new fault.

Neither made a loss or used a pool of the sampled transaction, so neither is an opening half. An opening by
an unrelated address, or in an earlier block, would not have been seen.

## New random (20)

| tx | result | recorded gross | route | note |
|---|---|---|---|---|
| [0x02ddad5b](https://etherscan.io/tx/0x02ddad5b50d9f767fddd8b880f2bb6ed77f6c5926640c981e0282105a1ee56b2) | match | 2.29037e-05 WETH | 2 swaps, walk |  |
| [0xf1ed363f](https://etherscan.io/tx/0xf1ed363f2789d5c508109695a1e022acac631718d6da77aed68000569a769b29) | match | 0.000167288 WETH | 2 swaps, walk |  |
| [0xaed6dddb](https://etherscan.io/tx/0xaed6dddb4b1068d3ac1161d0a6a2b59e20258092a475ba9ce46023c41a9ef92d) | match | 0.000723435 WETH | 3 swaps, walk |  |
| [0x6ba14959](https://etherscan.io/tx/0x6ba14959e0d0e2c0578ecdd9d8ba327e72b478ed8fac23f621ad77c098fa4696) | match | 0.000105076 WETH | 2 swaps, walk |  |
| [0xc008ddd0](https://etherscan.io/tx/0xc008ddd0e58719976827514cd61de227a425ddb6a0a8f79695933028bdbd65c1) | match | 0.000111949 WETH | 2 swaps, walk |  |
| [0xcde8948c](https://etherscan.io/tx/0xcde8948c6b8036146d12e2ca8ffe39599ac8f51068c42ae5ca88ae91c6df73a6) | match | 5.85126e-05 WETH | 2 swaps, walk |  |
| [0x44c2b238](https://etherscan.io/tx/0x44c2b23888a83c562e581dd22ebb59fc1848005b51dd8a8863f6f8bcb529f102) | match | 6.34674e-05 WETH | 4 swaps, walk |  |
| [0x500b837f](https://etherscan.io/tx/0x500b837fb6adc377c1e870bcaf7f05acf57954b4afae6b51088aa81d5d3ada03) | match | 0.000219906 WETH | 2 swaps, walk |  |
| [0x214491c9](https://etherscan.io/tx/0x214491c90051779b60061cbbaf07b112c3d1c489bbf1dc63fa24ca133245ff8a) | match | 7.31809e-05 WETH | 2 swaps, walk |  |
| [0x84042bf3](https://etherscan.io/tx/0x84042bf344e865c129cad90d441a603f42b75a9a084e2899562dd5a6b7848049) | match | 4.54724e-05 WETH | 4 swaps, walk |  |
| [0x30ef2d1e](https://etherscan.io/tx/0x30ef2d1ece68be54659639fadcfba1810570ac3d96ddb837345485be9bbf8087) | match | 0.00010837 WETH | 12 swaps, walk |  |
| [0x63203781](https://etherscan.io/tx/0x632037815ce4c5edc3709956f586733da052439e3815ea3a231378fddea9db68) | match | 1.97595e-05 WETH | 3 swaps, walk |  |
| [0xf9a01c82](https://etherscan.io/tx/0xf9a01c82de82e35c0c14b229f20d7f0c5ab127b1fb3ec79dddb6db68d9069cd4) | match | 3.97082e-05 WETH | 2 swaps, walk |  |
| [0xd6915e8d](https://etherscan.io/tx/0xd6915e8dc79e8bbec1cec29e15307f4c6fba78b0dbd5d4ba64d61809543648e6) | match | 0.000187323 WETH | 3 swaps, walk | the 0.0000752 ETH left went to `0x235424c7…` |
| [0xdbb7caee](https://etherscan.io/tx/0xdbb7caee0d186cfc4ad58f2a171b1e56c973c3d34f34010eeea3db4995e3d947) | match | 9.70401e-05 WETH | 2 swaps, walk |  |
| [0xd62454f1](https://etherscan.io/tx/0xd62454f1a3f51388b414c94dae17d106962c3416ca3fe4a3013704c5d72a073b) | match | 6.39222e-05 WETH | 2 swaps, walk | third-party recipient `0x74b7da0c…` confirmed |
| [0x75221ebc](https://etherscan.io/tx/0x75221ebcd4eddf01c0bea7c0903ffc22b3cb07088343a1b68aa0bc56f23f846d) | match | 0.000665332 WETH | 7 swaps, split | the hooked V4 pool has a second, zero-amount swap; gross is unaffected |
| [0x04013359](https://etherscan.io/tx/0x0401335906ba83c8aa0240de17b4ae08339c85e5c823d04bbca3e1539059b379) | match | 0.000210168 WETH | 9 swaps, walk |  |
| [0xcc62a309](https://etherscan.io/tx/0xcc62a3091712dc4bb46f49680b259f42d5bb0ac6d84b1e14762b9ee870d14148) | match | 5.04288e-05 WETH | 2 swaps, walk |  |
| [0x1c33f51f](https://etherscan.io/tx/0x1c33f51fb49685c9ffcf3cc4544240f44e6f7152a69e5ba70f09c6ad4f0509e0) | mismatch (gross) | 0.000150806 WETH | 3 swaps, split | real gross is 0.000144547 WETH, 4% less; see Problem |

## Extra: 0xb78bb28e

[0xb78bb28e](https://etherscan.io/tx/0xb78bb28eb67870dde4a53b0332c4069a1fe32da5f30d0d14e968b3f0e7f7b8a4) now
matches in full: 7 swaps including the PancakeSwap V3 one, 0.000425002 ETH gross, of which 0.000245020 went to
the builder and 0.000179982 to the sender.

## Pools

- **PancakeSwap V3 (9 pools):** Etherscan names six contracts `PancakeV3Pool` (`0x1445f32d…`, `0x1ac1a8fe…`,
  `0xc64ab5a7…`, `0x04c85779…`, `0x6ca298d2…`, and `0xacdb27b2…` in the second check) and labels the other
  three "PancakeSwap v3" (`0x6c2348de…`, `0xfe423ccf…`, `0xab3af80c…`). `0xc64ab5a7…` held only about $9 of
  tokens when read, yet carried a leg of the 0.14 ETH arb `0xd41aaf73`.
- **Fork pools (19):** every swap matched real token transfers, with no extra fees. Six were identified by
  name or looked up: `0x72c2178e…` is SushiSwap V3, `0x941ddc62…` is `CLPool` (Dromos), `0x2feba699…` is
  `NineInchPair`; `0x05def6d3…`, `0x865ec328…` and `0x141069c7…` have no verified name. The rest were not
  looked up.
- `0x865ec328…`, `0x92db4b96…` and `0x9d00a7a9…` (all in `0xc9a6d3e2`) emit PancakeSwap V3's Swap event but
  are correctly kept as forks.

As in the second check, `profit_to` "executor" can hide another address: here in `0xd41aaf73`, `0xc9a6d3e2`
and `0xd6915e8d`.

## How it was checked

Values were read from public pages in Linus's Chromium: transaction overview, internal transactions, event
logs, block lists and contract pages. Gross profit was recomputed from token transfers and ETH movements.
Etherscan briefly showed a "Just a moment..." page on the block lists. It cleared by itself within seconds,
nothing was clicked, and the remaining pages were read more slowly.

Not checked: `fee_recipient` where the transaction sent it no ETH, sandwich openings outside `new_largest`,
and most fork pools' contracts.
