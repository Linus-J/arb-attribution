# Who keeps the profit from DEX arbitrage on Ethereum?

This project finds the arbitrage trades on decentralised exchanges (DEXs) in one week of Ethereum blocks, and measures how the profit was
divided between the **searcher** who found the trade, the **builder** who put the block together, and the **proposer** (validator)
who sold the right to build it. It follows up on [DEX-Arb-Analysis](https://github.com/Linus-J/DEX-Arb-Analysis), which looked for
arbitrage left over *after* each block and found almost none: it is taken inside the blocks.

**Window:** 7 to 13 December 2026 (UTC), blocks 26,574,610 to 26,624,786.

## Main results

- **About 493 ETH of gross profit in a week.** 41,742 atomic arbitrages made 128 ETH. 203,466 trades that look like arbitrage against a
  centralised exchange (CEX-DEX) made an estimated 365 ETH.
- **Searchers keep little of the atomic profit: 9%.** Without the pushed blocks described below it is 7%. They pay 87% to the builder, who passes a good part on to the proposer.
- **For CEX-DEX, what searchers keep is uncertain.** The trade on the exchange is not visible. The estimate of 27% counts only trades with a gain, before exchange fees.
  With the losing trades and a fee of 0.01% per hedge trade, 9 of the 100 ETH are left, and without the pushed blocks described below it is a loss.
- **It is concentrated.** One contract makes 68% of the CEX-DEX profit, and one builder, Titan, has 59% of it in its blocks. Without the pushed blocks described
  next it is 50% and 75%.
- **A few minutes matter a lot.** In 9 blocks, 8 of them within 20 minutes, one huge trade at a loss pushed the price. Arbitrage in these blocks and the ones right after makes 40% of the week's profit.
- **Atomic arbs are traded at almost exactly the best size,** as far as they could be simulated (40% of the atomic profit). Half of them make at least 99.9998% of the best possible
  profit on their route; by value, all together make 95.4%.

![Split of the profit](reports/figures/1_split.png)

## The question

- **Atomic arbitrage** is one transaction that buys and sells through several pools and ends with more than it started with.
- **CEX-DEX arbitrage** is a trade in a DEX pool whose price is behind a centralised exchange. The other half, the *hedge*, is a trade on the exchange and
  cannot be seen on-chain. For the pool's liquidity providers this is the cost known as loss-versus-rebalancing (Milionis et al.).

The searcher pays the builder for a place in the block. The builder pays the proposer for the right to build it, in an auction run through relays. How much of the
profit does each of them end up with?

## Data

| Source | What | Amount |
|---|---|---:|
| Archive node (Alchemy, with `cryo`) | blocks, transactions, event logs, ETH transfers to builders | 50,177 blocks, 13.2 million transactions |
| Swap events, decoded here | Uniswap V2, V3 and V4, SushiSwap V2, PancakeSwap V2 and V3, and about 1,600 pools of similar exchanges | 2.24 million swaps |
| MEV-Boost relays | the bid paid to the proposer | 92% of the blocks |
| Binance | prices for every second | the tokens that trade there |

The window ends before enshrined proposer-builder separation (EIP-7732) reaches mainnet, because that changes how these payments work.

## Method

**Searcher** means the contract that a transaction calls; its owner is usually not known. One group was put together by hand: 30 contracts
called by the same wallet count as one searcher (see result 3). Where a public contract is called, the sender counts instead.

**Atomic arbitrage.** A transaction counts if its swaps form a closed loop, its pools paid out more of the start token than they took in, and nobody outside the
pools lost. Gross profit is what the pools paid out. The second half of a sandwich attack looks the same, so trades that only take back an earlier loss of
the same bot are removed.

**CEX-DEX arbitrage** is a **heuristic**. A trade counts if its result is worth more on Binance at the time of the block than what was paid, and if
its operator (the contract called) passes a statistical test (a t-test): over many blocks, its trades fit the current Binance price better than the price 12 seconds before. The
profit is an estimate at Binance's last price, before exchange fees.

**Split.** Payments to the builder are the priority fee and direct transfers, both read from the chain. A block has only one bid, so each trade's payment is
divided between builder and proposer in the same proportion as the whole block's income. **That line is a choice, not an observation.**

**Best size.** The pools are rebuilt as they were just before each atomic arb. A simulator in Rust then finds the input that makes the most profit on the same route.

Details, and the reasons for them: [docs/method_notes.md](docs/method_notes.md).

### How it was checked

| Part | Check | Result |
|---|---|---|
| Atomic label | 60 random arbs from three samples, read on Etherscan | 60 of 60 correct ([1](reports/milestone_3_etherscan.md), [2](reports/milestone_3_etherscan_2.md), [3](reports/milestone_3_etherscan_3.md)) |
| Payments and bids | 25 arbs compared with Etherscan and the relays | [25 of 25 match](reports/milestone_4_verification.md) |
| Builder income | real change of the builder's balance in 467 blocks | [467 of 467 exact](reports/milestone_4.md#reconciliation-checks) |
| CEX-DEX test | the same test with Binance prices shifted by 10 minutes to 2 hours, 8 times | [0 operators pass](reports/milestone_5.md#checks), against 125 with the real prices |
| Simulator | real output of 68,930 swaps | [99.3% within a millionth](reports/milestone_6.md#is-the-simulator-right) |

**What the Etherscan check covers.** 20 correct out of 20 puts the true share above about 83% in each sample (95% confidence). The first sample is from an early version
of the detector, the other two only from arbs that later versions added, so none is a random sample of the final list. Random arbs are also tiny: the 60 made 0.017 ETH together. The
largest arbs were therefore checked as well. In all, 118 arbs were read. 117 of them are in the final list and hold 43.7 ETH, or 34% of the atomic profit. All 117 were labelled correctly, though some of the
listed routes were incomplete. The other one was unclear (see [the verification notes](reports/milestone_3_verification.md)) and dropped out when more exchanges were added.
The first check also read 20 rejected transactions, and about half looked like real arbs that used exchanges not decoded then. 5 of them are in the final list now. So some arbs are still missed.

**For CEX-DEX no such check is possible,** because nobody publishes which trades were hedged. One indication: of the 4 contracts on the list of Wu et al. that were active in this week, the test finds 3 without using the list.

## Results

### 1. How much profit was there?

| | Atomic, ETH | share | share without the pushed blocks | CEX-DEX (estimate), ETH | share | share without the pushed blocks |
|---|---:|---:|---:|---:|---:|---:|
| Searcher, after costs | 11.1 | 8.7% | 6.7% | 99.7 | 27.3% | 19.3% |
| Builder | 60.5 | 47.1% | 39.9% | 118.4 | 32.5% | 34.7% |
| Proposer (validator) | 51.3 | 40.0% | 46.9% | 136.7 | 37.5% | 41.3% |
| Base fee (burned) | 5.4 | 4.2% | 6.4% | 9.9 | 2.7% | 4.7% |
| **Gross profit** | **128.3** | 100% | 100% | **364.8** | 100% | 100% |

CEX-DEX made 2.8 times as much as atomic arbitrage. The typical trade is tiny: the median gross profit is 0.00007 ETH for atomic arbs and 0.00011 ETH for CEX-DEX.

**Much of it came from a few blocks.** In 9 blocks, one transaction bought or sold at least 1,000 ETH at a clear loss and pushed the price away from the rest of the market.
These trades came from 5 contracts and lost about 469 ETH together; 7 of the 9 blocks were built by Eureka. Arbitrage in those blocks and the ones right after made 195 ETH, or 40% of the
week's total. Where the other 274 ETH went was not traced. 4 more trades of this size could not be judged for lack of a price. Why anybody would trade like this is not known, nor who owns the contracts on either side. Without these blocks and the ones right after ("without the pushed blocks" from here on), the total is 298 ETH, and CEX-DEX is still 2.5 times atomic. The second jump of
atomic profit, in three hours on 9 December, comes mostly from one token, MEMECOIN: arbs that trade it made 23 of the 25 ETH.

![Profit over time](reports/figures/6_time.png)

### 2. Who gets it?

For atomic arbs, builders get 47% and proposers 40% of the profit in ETH. Without the pushed blocks the order changes: 40% and 47%. The typical arb looks different: it is so small that the burned base fee takes 54% of it (median),
and the searcher keeps 4.5%.

![Distribution of the shares](reports/figures/2_distribution.png)

**What CEX-DEX searchers really keep depends on what cannot be seen.** The figures count only trades with a gain. With the losing trades of the same operators, a
later hedge or an exchange fee, the result changes a lot:

| Searchers together, ETH | all blocks | without the pushed blocks |
|---|---:|---:|
| Only trades with a gain, hedge at block time, no exchange fee (used in the figures) | 100 | 41 |
| All trades of the same operators, hedge at block time, no fee | 64 | 5 |
| All trades, hedge 2 seconds later, no fee | 100 | 39 |
| All trades, hedge at block time, fee of 0.01% per hedge trade | 9 | -48 |
| All trades, hedge 2 seconds later, fee of 0.01% per hedge trade | 46 | -13 |

Outside the pushed blocks, this data cannot show that CEX-DEX searchers make money at all. 6 trades right behind a push bring 59% of the 100 ETH in the first row. All of them are by the
largest CEX-DEX contract (see result 3), in blocks built by Eureka, and they paid the builder 37% of their gross profit, against 70% for all CEX-DEX trades. The data cannot show why: a limit in
the bidding and an arrangement between the two would both fit, and neither is shown here.

![Gain by time of the price](reports/figures/7_timing.png)

At the price 12 seconds before the block the median trade of these operators loses, at block time it gains. The operators were chosen by this very comparison, so the figure shows how they differ from other users
but does not prove the method. The better evidence is that no operator passes the test when prices are shifted (see above).

Not all of the profit is from a fresh price move. If each trade counts with the part of its gain that already existed at the price 12 seconds before, 64% of the profit was already there, and
40% without the pushed blocks. These operators also trade back what somebody else pushed.

### 3. How concentrated is it?

![Concentration](reports/figures/3_concentration.png)

| Share of gross profit | Atomic | without the pushed blocks | CEX-DEX | without the pushed blocks |
|---|---:|---:|---:|---:|
| Largest searcher | 32% | 8% | 68% | 50% |
| Ten largest searchers | 60% | 42% | 90% | 83% |
| Largest builder | 36% (Eureka) | 45% (Titan) | 59% (Titan) | 75% (Titan) |
| Two largest builders | 68% | 59% | 87% | 82% |
| Eureka's blocks | 36% | 7% | 28% | 4% |

- **Eureka's large share comes from the pushed blocks,** most of which it built. Titan leads without them.
- **The largest atomic searcher** is the wallet with 30 contracts. All its arbs were in Eureka's blocks, and Eureka paid its gas costs back, so the two may be one operator. In that case its payments are internal, and the split
  of its 41 ETH means little. Without this wallet, searchers keep 7% of the atomic profit instead of 9%. Outside the pushed blocks it made only 1.7 ETH.
- **The largest CEX-DEX searcher** is [`0x51c72848…`](https://etherscan.io/address/0x51c72848c68a965f66fa7a88855f9f7784502a7f), which Wu et al. list as Wintermute.
- There are 902 atomic and 125 CEX-DEX searchers. Validators who build their own blocks count as builders.

### 4. Do bigger arbs leave the searcher more?

![Share kept by size](reports/figures/4_size.png)

**Atomic: no, if anything less.** Above 0.001 ETH, searchers keep between 8% and 10% in each size group. Without the pushed blocks the share falls with size, from 10% to 7% for arbs of 0.1 to 1 ETH,
and 3% for the 6 arbs above 1 ETH. The differences are small, the
large groups have few arbs, and the median arb keeps about 5% in most groups. That fits an auction in which searchers compete by paying the builder. Below 0.0001 ETH the group as a whole loses money after fees. 2,122 arbs ended with a loss for the searcher.

**CEX-DEX: no steady pattern.** Between 0.0001 and 1 ETH they keep 13% to 20% per size group. Above 1 ETH it is 45%, but from only 29 trades
(47% from 12 trades without the pushed blocks). All these shares count only trades with a gain, before exchange fees.

### 5. Where does it happen?

![Exchanges and fees](reports/figures/5_venues.png)

Uniswap V3 and V4 bring 76% of the atomic and 89% of the CEX-DEX profit. Pools with a fee above 0.05% and up to 0.3% lead in both, also without the pushed blocks.

| Exchange | Atomic, ETH | searcher keeps | without pushed blocks | searcher keeps | CEX-DEX, ETH | searcher keeps | without pushed blocks | searcher keeps |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Uniswap V3 | 59.0 | 10% | 32.7 | 7% | 264.7 | 26% | 122.1 | 9% |
| Uniswap V4 | 37.9 | 8% | 30.2 | 6% | 61.6 | 37% | 55.5 | 40% |
| Uniswap V2 | 20.5 | 7% | 13.9 | 4% | 18.0 | 43% | 15.8 | 48% |
| Other exchanges | 9.4 | 11% | 6.7 | 10% | 19.2 | 1% | 18.4 | 1% |
| SushiSwap V2 | 0.5 | 4% | 0.5 | 4% | 1.0 | 55% | 0.9 | 55% |
| PancakeSwap V3 | 0.8 | 5% | 0.8 | 5% | 0.3 | 27% | 0.3 | 27% |

The profit of a trade is divided equally over its swaps, which is a simplification. For CEX-DEX, only trades with a gain count, before exchange fees. Exchanges with less than 1 ETH in total are left out.

### 6. Were atomic arbs traded at the best size?

![Real and best size](reports/figures/8_best_size.png)

Nearly. 92% of the 23,596 arbs that could be simulated make more than 99% of the best possible profit on their route. Together they made 51.5 of 54.0 ETH (95.4%). The input was within 1% of the
best one in 79% of them. Part of what one arb missed was taken by the next one. After the last arb on each route, 2.1 ETH was left, 90% of it by ten arbs.

These arbs hold 40% of the atomic profit. The others use routes or pools that cannot be simulated exactly, and may be sized better or worse.

## How sensitive is the CEX-DEX estimate?

An operator passes the test if its t value is at least 5. A higher limit is stricter.

| Rule | operators | trades | gross profit, ETH |
|---|---:|---:|---:|
| **As used** | 125 | 203,466 | 365 |
| Weaker test (t of at least 3) | 196 | 208,878 | 373 |
| Stricter test (t of at least 12) | 37 | 192,423 | 347 |
| Gain of more than 0.02% | 125 | 148,071 | 354 |
| Gain of more than 0.1% | 117 | 56,840 | 279 |
| Gain measured 2 seconds later | 125 | 213,990 | 394 |
| Only among the first 10 transactions of the block | 113 | 14,634 | 123 |

The operator test can be much stricter or weaker without changing the total much. Asking for a larger gain removes many small trades but less of the profit. Counting only trades at the top
of the block, as first planned, would miss two thirds of the profit. All variants, from 123 to 394 ETH, are in [reports/milestone_5.md](reports/milestone_5.md#sensitivity). The atomic total barely depends on its thresholds
([milestone 3](reports/milestone_3.md#summary)).

## Compared with published work

| | Heimbach et al. (2024) | Wu et al. (2025) | here |
|---|---|---|---|
| How a CEX-DEX trade is recognised | one private swap, first in its pool, with a payment to the builder | private; several swaps allowed, at least one first in its pool; no payment rule | operator passes a test against Binance prices, and the trade has a gain |
| Private transactions only | yes | yes | not checked: no mempool data |
| Hedge | not valued | valued at the best time for each searcher, after fees | valued at block time, before fees |

**Profit per trade:** Wu et al. find about 32 dollars over 19 months for 19 large searchers, after fees. Here it is 2.63 dollars before exchange fees. Counting every operator, down to very small ones, explains only part of the
gap: the largest contract alone makes 7.88 dollars. The rest is not explained; the period and the rules differ.

**Concentration:** in Wu et al., three searchers have three quarters of the value. Here the three largest have 81%, or 70% without the pushed blocks.

More in [reports/milestone_5.md](reports/milestone_5.md#compared-with-published-work).

## Limitations

- **One week, and an unusual one.** The 9 pushed blocks change many results. The text gives those with and without them, but figures 2, 4, 5, 7 and 8 and the sensitivity table show the whole week. Nothing here shows what a normal week looks like.
- **CEX-DEX is inferred.** The test shows that an operator follows Binance prices, not that it hedges there. It could also trade with the trend or against another chain. The profit ignores exchange fees, the
  spread and losing trades unless stated.
- **The split between builder and proposer is an allocation.** If builders bid from arbitrage first, or keep some income out of their bids, the real split is different. The sum of the two is observed.
- **Builders pass money on.** They also pay addresses other than the proposer, some of it probably refunds. On-chain data does not say what these payments are for, so they are not taken off the builder's share.
- **Firms can be on several sides.** A searcher and a builder may belong together, as may be the case for the largest atomic searcher. One firm may also use many contracts.
- **Exchanges are missing.** Curve, Balancer, DODO and others are not decoded, so the atomic count and profit are lower bounds.
- **Hooks blur some amounts.** Uniswap V4 pools with custom code can pay out other amounts than their events say. Without arbs through such pools the atomic total is 118 ETH instead of 128.
- **Successful trades only.** Failed attempts, and opportunities nobody took, are not counted.

## Next steps

1. Repeat the measurement for several weeks, to see how rare pushed blocks are and what a normal week looks like.
2. Find out what the pushes are: follow the money of the contracts on both sides before and after.
3. Decode Curve, Balancer and DODO.
4. Use a second exchange and order book data to narrow down the CEX-DEX profit, which now depends on assumed fees and hedge times.
5. Measure the same after EIP-7732 is live, when builders bid to proposers without relays.

## Reproduce

All figures and this file are regenerated with one command. It needs no node and no downloads, because the collected results are in the repo (`reports/results.json`):

```
uv sync
uv run python scripts/07_write_up.py
```

Starting from the chain takes an archive node with traces, about 9 GB of disk and several hours. Some steps cost money on a paid node: `03_detect_atomic.py` and `06a_fetch_pool_state.py` print an estimate and stop
unless told to go on, the others do not. The scripts
are numbered in the order of the steps, and [docs/method_notes.md](docs/method_notes.md) lists the exact order within each. At the end, `scripts/07a_collect_results.py` rebuilds `reports/results.json`.

```
cp .env.example .env                          # set RPC_URL; never commit this file
uv run pytest                                 # Python tests
cargo test --release --manifest-path sizing/Cargo.toml   # simulator tests
```

| Folder | Content |
|---|---|
| `scripts/` | the steps, in order: extraction (01), swaps (02), atomic arbs (03), split (04), CEX-DEX (05), best size (06), write-up (07) |
| `src/arb_attribution/` | the method: detectors, prices, split, figures |
| `sizing/` | pool simulator in Rust |
| `reports/` | full results and checks of each step |
| `docs/method_notes.md` | details, and what changed from the plan in `HANDOFF.md` |

The repo contains no private keys and never signs or sends a transaction.

## License

MIT, see [LICENSE](LICENSE). The simulator contains code ported from an earlier project, see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## References

- P. Daian et al., *Flash Boys 2.0* (2019), [arXiv:1904.05234](https://arxiv.org/abs/1904.05234)
- J. Milionis, C. Moallemi, T. Roughgarden, A. Zhang, *Automated Market Making and Loss-Versus-Rebalancing* (2022), [arXiv:2208.06046](https://arxiv.org/abs/2208.06046)
- L. Heimbach, V. Pahari, E. Schertenleib, *Non-Atomic Arbitrage in Decentralized Finance* (2024), [arXiv:2401.01622](https://arxiv.org/abs/2401.01622)
- F. Wu, D. Sui, T. Thiery, M. Pai, *Measuring CEX-DEX Extracted Value and Searcher Profitability* (2025), [arXiv:2507.13023](https://arxiv.org/abs/2507.13023)
- [EIP-7732: Enshrined Proposer-Builder Separation](https://eips.ethereum.org/EIPS/eip-7732)
