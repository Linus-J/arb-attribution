"""The text of README.md. Every measured number comes from reports/results.json; the outcomes of the manual checks and
the figures quoted from papers are typed in and link to their source."""

from arb_attribution.figures import VENUE

TX = "https://etherscan.io/tx/"


def pct(x: float, digits: int = 0) -> str:
    return f"{100 * x:.{digits}f}%"


def table(head: str, rows: list[list[str]]) -> str:
    n = head.count("|") - 1
    return "\n".join([head, "|---|" + "---:|" * (n - 1), *("| " + " | ".join(r) + " |" for r in rows)])


def render(r: dict) -> str:
    a, c, w, cx, z = r["atomic"], r["cexdex"], r["window"], r["cexdex_checks"], r["sizing"]
    parts = (("searcher", "Searcher, after costs"), ("builder", "Builder"), ("proposer", "Proposer (validator)"), ("base_fee", "Base fee (burned)"))
    net = {(x["trades"], x["blocks"], x["seconds"], x["bp"]): x["eth"] for x in cx["net"]}
    sens = {x["variant"]: x for x in cx["sensitivity"]}
    big = [s["searcher"] / s["gross"] for s in a["sizes"][2:]]
    mid = [s["searcher"] / s["gross"] for s in c["sizes"][1:5]]
    top_a, top_c = a["searchers"]["share"], c["searchers"]["share"]
    build_a, build_c = a["builders"]["top"], c["builders"]["top"]
    assert {build_a[0][1], build_a[1][1]} == {build_c[0][1], build_c[1][1]}, "the text says the same two builders lead both lists"
    assert build_a[0][0].startswith("Eureka") and build_c[0][0].startswith("Titan")
    total = a["gross"] + c["gross"]
    regained = cx["near_gross_eth"] + cx["near_atomic_eth"]
    second = 1 + max(i for i, h in enumerate(r["hours"]["push_hours"]) if h < 24)
    pushes = cx["push_blocks_n"]
    calm_total = a["calm"]["gross"] + c["calm"]["gross"]
    ac, cc = a["calm"], c["calm"]
    big_calm = [s["searcher"] / s["gross"] for s in ac["sizes"][2:]]
    assert big_calm == sorted(big_calm, reverse=True), "the text says the share falls with size"
    assert a["builder"] > a["proposer"] and ac["builder"] < ac["proposer"], "the text says the order changes"
    e = a["etherscan"]
    assert e["read"] == e["final"] + 1, "the text explains the one that dropped out"
    found = [x["name"] for x in cx["published"] if x["found"]]

    def name(d: dict, i: int) -> str:
        return d["builders"]["top"][i][0].split(" (")[0]

    def eureka(d: dict) -> str:
        return pct(next(b[2] for b in d["builders"]["top"] if b[0].startswith("Eureka")) / d["gross"])


    split_rows = [[lab, f"{a[k]:.1f}", *(pct(d[k] / d["gross"], 1) for d in (a, ac)), f"{c[k]:.1f}", *(pct(d[k] / d["gross"], 1) for d in (c, cc))] for k, lab in parts]
    split_rows.append(["**Gross profit**", f"**{a['gross']:.1f}**", "100%", "100%", f"**{c['gross']:.1f}**", "100%", "100%"])
    venue_rows = []
    for v in sorted(VENUE, key=lambda v: -sum(r[k]["legs"]["venue"][v][1] for k in ("atomic", "cexdex"))):
        x, y = a["legs"]["venue"][v], c["legs"]["venue"][v]
        if x[1] + y[1] > 1:
            venue_rows.append([VENUE[v], *(t for q in (x, ac["legs"]["venue"][v], y, cc["legs"]["venue"][v]) for t in (f"{q[1]:.1f}", pct(q[2] / q[1])))])
    net_rows = [[lab, f"{net[t, 'all', s, bp]:.0f}", f"{net[t, 'calm', s, bp]:.0f}"] for lab, t, s, bp in (
        ("Only trades with a gain, hedge at block time, no exchange fee (used in the figures)", "gain", 0, 0), ("All trades of the same operators, hedge at block time, no fee", "all", 0, 0),
        ("All trades, hedge 2 seconds later, no fee", "all", 2, 0), ("All trades, hedge at block time, fee of 0.01% per hedge trade", "all", 0, 1),
        ("All trades, hedge 2 seconds later, fee of 0.01% per hedge trade", "all", 2, 1))]
    sens_rows = [[lab, f"{sens[k]['operators']}", f"{sens[k]['trades']:,}", f"{sens[k]['gross_eth']:.0f}"] for lab, k in (
        ("**As used**", "as reported (t of at least 5, 12 s, gain above 0)"), ("Weaker test (t of at least 3)", "operator test: t of at least 3"), ("Stricter test (t of at least 12)", "operator test: t of at least 12"),
        ("Gain of more than 0.02%", "gain above 2 bp"), ("Gain of more than 0.1%", "gain above 10 bp"), ("Gain measured 2 seconds later", "gain measured 2 s after the block time"),
        ("Only among the first 10 transactions of the block", "also: among the first 10 transactions of the block"))]

    return f"""# Who keeps the profit from DEX arbitrage on Ethereum?

This project finds the arbitrage trades on decentralised exchanges (DEXs) in one week of Ethereum blocks, and measures how the profit was
divided between the **searcher** who found the trade, the **builder** who put the block together, and the **proposer** (validator)
who sold the right to build it. It follows up on [DEX-Arb-Analysis](https://github.com/Linus-J/DEX-Arb-Analysis), which looked for
arbitrage left over *after* each block and found almost none: it is taken inside the blocks.

**Window:** 7 to 13 December 2026 (UTC), blocks {w['first_block']:,} to {w['last_block']:,}.

## Main results

- **About {total:.0f} ETH of gross profit in a week.** {a['trades']:,} atomic arbitrages made {a['gross']:.0f} ETH. {c['trades']:,} trades that look like arbitrage against a
  centralised exchange (CEX-DEX) made an estimated {c['gross']:.0f} ETH.
- **Searchers keep little of the atomic profit: {pct(a['searcher'] / a['gross'])}.** Without the pushed blocks described below it is {pct(ac['searcher'] / ac['gross'])}. They pay {pct(a['paid'] / a['gross'])} to the builder, who passes a good part on to the proposer.
- **For CEX-DEX, what searchers keep is uncertain.** The trade on the exchange is not visible. The estimate of {pct(c['searcher'] / c['gross'])} counts only trades with a gain, before exchange fees.
  With the losing trades and a fee of 0.01% per hedge trade, {net['all', 'all', 0, 1]:.0f} of the {c['searcher']:.0f} ETH are left, and without the pushed blocks described below it is a loss.
- **It is concentrated.** One contract makes {pct(cx['top_gross_eth'] / c['gross'])} of the CEX-DEX profit, and one builder, Titan, has {pct(build_c[0][2] / c['gross'])} of it in its blocks. Without the pushed blocks described
  next it is {pct(cc['searchers']['share'][0])} and {pct(cc['builders']['top'][0][2] / cc['gross'])}.
- **A few minutes matter a lot.** In {pushes} blocks, {second} of them within 20 minutes, one huge trade at a loss pushed the price. Arbitrage in these blocks and the ones right after makes {pct(regained / total)} of the week's profit.
- **Atomic arbs are traded at almost exactly the best size,** as far as they could be simulated ({pct(z['gross'] / a['gross'])} of the atomic profit). Half of them make at least {int(1e4 * 100 * z['median']) / 1e4:.4f}% of the best possible
  profit on their route; by value, all together make {pct(z['real'] / z['best'], 1)}.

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
| Archive node (Alchemy, with `cryo`) | blocks, transactions, event logs, ETH transfers to builders | {w['blocks']:,} blocks, {w['transactions'] / 1e6:.1f} million transactions |
| Swap events, decoded here | Uniswap V2, V3 and V4, SushiSwap V2, PancakeSwap V2 and V3, and about 1,600 pools of similar exchanges | {w['swaps'] / 1e6:.2f} million swaps |
| MEV-Boost relays | the bid paid to the proposer | {pct(w['relay_blocks'] / w['blocks'])} of the blocks |
| Binance | prices for every second | the tokens that trade there |

The window ends before enshrined proposer-builder separation (EIP-7732) reaches mainnet, because that changes how these payments work.

## Method

**Searcher** means the contract that a transaction calls; its owner is usually not known. One group was put together by hand: {a['wallet_contracts']} contracts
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
| Builder income | real change of the builder's balance in {w['balance_checks']} blocks | [{w['balance_exact']} of {w['balance_checks']} exact](reports/milestone_4.md#reconciliation-checks) |
| CEX-DEX test | the same test with Binance prices shifted by 10 minutes to 2 hours, {cx['placebo_shifts']} times | [{cx['placebo_followers']} operators pass](reports/milestone_5.md#checks), against {c['operators']} with the real prices |
| Simulator | real output of {z['swaps']:,} swaps | [{pct(z['swaps_ok'] / z['swaps'], 1)} within a millionth](reports/milestone_6.md#is-the-simulator-right) |

**What the Etherscan check covers.** 20 correct out of 20 puts the true share above about 83% in each sample (95% confidence). The first sample is from an early version
of the detector, the other two only from arbs that later versions added, so none is a random sample of the final list. Random arbs are also tiny: the {e['random']} made {e['random_eth']:.3f} ETH together. The
largest arbs were therefore checked as well. In all, {e['read']} arbs were read. {e['final']} of them are in the final list and hold {e['eth']:.1f} ETH, or {pct(e['eth'] / a['gross'])} of the atomic profit. All {e['final']} were labelled correctly, though some of the
listed routes were incomplete. The other one was unclear (see [the verification notes](reports/milestone_3_verification.md)) and dropped out when more exchanges were added.
The first check also read {e['misses']} rejected transactions, and about half looked like real arbs that used exchanges not decoded then. {e['misses_now_final']} of them are in the final list now. So some arbs are still missed.

**For CEX-DEX no such check is possible,** because nobody publishes which trades were hedged. One indication: of the {len(cx['published'])} contracts on the list of Wu et al. that were active in this week, the test finds {len(found)} without using the list.

## Results

### 1. How much profit was there?

{table('| | Atomic, ETH | share | share without the pushed blocks | CEX-DEX (estimate), ETH | share | share without the pushed blocks |', split_rows)}

CEX-DEX made {c['gross'] / a['gross']:.1f} times as much as atomic arbitrage. The typical trade is tiny: the median gross profit is {a['median_gross']:.5f} ETH for atomic arbs and {c['median_gross']:.5f} ETH for CEX-DEX.

**Much of it came from a few blocks.** In {pushes} blocks, one transaction bought or sold at least {cx['push_eth']:,} ETH at a clear loss and pushed the price away from the rest of the market.
These trades came from {cx['push_contracts']} contracts and lost about {cx['push_loss_eth']:.0f} ETH together; {cx['push_blocks_eureka']} of the {pushes} blocks were built by Eureka. Arbitrage in those blocks and the ones right after made {regained:.0f} ETH, or {pct(regained / total)} of the
week's total. Where the other {cx['push_unexplained_eth']:.0f} ETH went was not traced. {cx['push_unpriced']} more trades of this size could not be judged for lack of a price. Why anybody would trade like this is not known, nor who owns the contracts on either side. Without these blocks and the ones right after ("without the pushed blocks" from here on), the total is {calm_total:.0f} ETH, and CEX-DEX is still {c['calm']['gross'] / a['calm']['gross']:.1f} times atomic. The second jump of
atomic profit, in three hours on 9 December, comes mostly from one token, MEMECOIN: arbs that trade it made {a['jump_one_token']:.0f} of the {a['jump']:.0f} ETH.

![Profit over time](reports/figures/6_time.png)

### 2. Who gets it?

For atomic arbs, builders get {pct(a['builder'] / a['gross'])} and proposers {pct(a['proposer'] / a['gross'])} of the profit in ETH. Without the pushed blocks the order changes: {pct(ac['builder'] / ac['gross'])} and {pct(ac['proposer'] / ac['gross'])}. The typical arb looks different: it is so small that the burned base fee takes {pct(a['quantiles']['base_fee'][2])} of it (median),
and the searcher keeps {pct(a['quantiles']['searcher'][2], 1)}.

![Distribution of the shares](reports/figures/2_distribution.png)

**What CEX-DEX searchers really keep depends on what cannot be seen.** The figures count only trades with a gain. With the losing trades of the same operators, a
later hedge or an exchange fee, the result changes a lot:

{table('| Searchers together, ETH | all blocks | without the pushed blocks |', net_rows)}

Outside the pushed blocks, this data cannot show that CEX-DEX searchers make money at all. {cx['second_trades']} trades right behind a push bring {pct(cx['second_net_eth'] / c['searcher'])} of the {c['searcher']:.0f} ETH in the first row. All of them are by the
largest CEX-DEX contract (see result 3), in blocks built by Eureka, and they paid the builder {pct(cx['second_paid_eth'] / cx['second_gross_eth'])} of their gross profit, against {pct(c['paid'] / c['gross'])} for all CEX-DEX trades. The data cannot show why: a limit in
the bidding and an arrangement between the two would both fit, and neither is shown here.

![Gain by time of the price](reports/figures/7_timing.png)

At the price 12 seconds before the block the median trade of these operators loses, at block time it gains. The operators were chosen by this very comparison, so the figure shows how they differ from other users
but does not prove the method. The better evidence is that no operator passes the test when prices are shifted (see above).

Not all of the profit is from a fresh price move. If each trade counts with the part of its gain that already existed at the price 12 seconds before, {pct(cx['already_there_eth'] / c['gross'])} of the profit was already there, and
{pct(cx['already_there_calm_eth'] / cc['gross'])} without the pushed blocks. These operators also trade back what somebody else pushed.

### 3. How concentrated is it?

![Concentration](reports/figures/3_concentration.png)

| Share of gross profit | Atomic | without the pushed blocks | CEX-DEX | without the pushed blocks |
|---|---:|---:|---:|---:|
| Largest searcher | {pct(top_a[0])} | {pct(ac['searchers']['share'][0])} | {pct(top_c[0])} | {pct(cc['searchers']['share'][0])} |
| Ten largest searchers | {pct(top_a[9])} | {pct(ac['searchers']['share'][9])} | {pct(top_c[9])} | {pct(cc['searchers']['share'][9])} |
| Largest builder | {pct(a['builders']['share'][0])} ({name(a, 0)}) | {pct(ac['builders']['share'][0])} ({name(ac, 0)}) | {pct(c['builders']['share'][0])} ({name(c, 0)}) | {pct(cc['builders']['share'][0])} ({name(cc, 0)}) |
| Two largest builders | {pct(a['builders']['share'][1])} | {pct(ac['builders']['share'][1])} | {pct(c['builders']['share'][1])} | {pct(cc['builders']['share'][1])} |
| Eureka's blocks | {eureka(a)} | {eureka(ac)} | {eureka(c)} | {eureka(cc)} |

- **Eureka's large share comes from the pushed blocks,** most of which it built. Titan leads without them.
- **The largest atomic searcher** is the wallet with {a['wallet_contracts']} contracts. All its arbs were in Eureka's blocks, and Eureka paid its gas costs back, so the two may be one operator. In that case its payments are internal, and the split
  of its {a['eureka_wallet']['gross']:.0f} ETH means little. Without this wallet, searchers keep {pct(a['without_wallet']['searcher'] / a['without_wallet']['gross'])} of the atomic profit instead of {pct(a['searcher'] / a['gross'])}. Outside the pushed blocks it made only {a['wallet_calm']:.1f} ETH.
- **The largest CEX-DEX searcher** is [`{cx['top_operator'][:10]}…`](https://etherscan.io/address/{cx['top_operator']}), which Wu et al. list as Wintermute.
- There are {a['searchers']['n']} atomic and {c['operators']} CEX-DEX searchers. Validators who build their own blocks count as builders.

### 4. Do bigger arbs leave the searcher more?

![Share kept by size](reports/figures/4_size.png)

**Atomic: no, if anything less.** Above 0.001 ETH, searchers keep between {pct(min(big))} and {pct(max(big))} in each size group. Without the pushed blocks the share falls with size, from {pct(big_calm[0])} to {pct(big_calm[2])} for arbs of 0.1 to 1 ETH,
and {pct(big_calm[3])} for the {ac['sizes'][5]['trades']} arbs above 1 ETH. The differences are small, the
large groups have few arbs, and the median arb keeps about 5% in most groups. That fits an auction in which searchers compete by paying the builder. Below 0.0001 ETH the group as a whole loses money after fees. {a['losses']:,} arbs ended with a loss for the searcher.

**CEX-DEX: no steady pattern.** Between 0.0001 and 1 ETH they keep {pct(min(mid))} to {pct(max(mid))} per size group. Above 1 ETH it is {pct(c['sizes'][5]['searcher'] / c['sizes'][5]['gross'])}, but from only {c['sizes'][5]['trades']} trades
({pct(cc['sizes'][5]['searcher'] / cc['sizes'][5]['gross'])} from {cc['sizes'][5]['trades']} trades without the pushed blocks). All these shares count only trades with a gain, before exchange fees.

### 5. Where does it happen?

![Exchanges and fees](reports/figures/5_venues.png)

Uniswap V3 and V4 bring {pct((a['legs']['venue']['uniswap_v3'][1] + a['legs']['venue']['uniswap_v4'][1]) / a['gross'])} of the atomic and {pct((c['legs']['venue']['uniswap_v3'][1] + c['legs']['venue']['uniswap_v4'][1]) / c['gross'])} of the CEX-DEX profit. Pools with a fee above 0.05% and up to 0.3% lead in both, also without the pushed blocks.

{table('| Exchange | Atomic, ETH | searcher keeps | without pushed blocks | searcher keeps | CEX-DEX, ETH | searcher keeps | without pushed blocks | searcher keeps |', venue_rows)}

The profit of a trade is divided equally over its swaps, which is a simplification. For CEX-DEX, only trades with a gain count, before exchange fees. Exchanges with less than 1 ETH in total are left out.

### 6. Were atomic arbs traded at the best size?

![Real and best size](reports/figures/8_best_size.png)

Nearly. {pct(z['over_99'])} of the {z['arbs']:,} arbs that could be simulated make more than 99% of the best possible profit on their route. Together they made {z['real']:.1f} of {z['best']:.1f} ETH ({pct(z['real'] / z['best'], 1)}). The input was within 1% of the
best one in {pct(z['size_within_1'])} of them. Part of what one arb missed was taken by the next one. After the last arb on each route, {z['left']:.1f} ETH was left, {pct(z['left_top10'] / z['left'])} of it by ten arbs.

These arbs hold {pct(z['gross'] / a['gross'])} of the atomic profit. The others use routes or pools that cannot be simulated exactly, and may be sized better or worse.

## How sensitive is the CEX-DEX estimate?

An operator passes the test if its t value is at least 5. A higher limit is stricter.

{table('| Rule | operators | trades | gross profit, ETH |', sens_rows)}

The operator test can be much stricter or weaker without changing the total much. Asking for a larger gain removes many small trades but less of the profit. Counting only trades at the top
of the block, as first planned, would miss two thirds of the profit. All variants, from {min(x['gross_eth'] for x in cx['sensitivity']):.0f} to {max(x['gross_eth'] for x in cx['sensitivity']):.0f} ETH, are in [reports/milestone_5.md](reports/milestone_5.md#sensitivity). The atomic total barely depends on its thresholds
([milestone 3](reports/milestone_3.md#summary)).

## Compared with published work

| | Heimbach et al. (2024) | Wu et al. (2025) | here |
|---|---|---|---|
| How a CEX-DEX trade is recognised | one private swap, first in its pool, with a payment to the builder | private; several swaps allowed, at least one first in its pool; no payment rule | operator passes a test against Binance prices, and the trade has a gain |
| Private transactions only | yes | yes | not checked: no mempool data |
| Hedge | not valued | valued at the best time for each searcher, after fees | valued at block time, before fees |

**Profit per trade:** Wu et al. find about 32 dollars over 19 months for 19 large searchers, after fees. Here it is {c['usd_per_trade']:.2f} dollars before exchange fees. Counting every operator, down to very small ones, explains only part of the
gap: the largest contract alone makes {cx['top_usd_per_trade']:.2f} dollars. The rest is not explained; the period and the rules differ.

**Concentration:** in Wu et al., three searchers have three quarters of the value. Here the three largest have {pct(cx['top3_share'])}, or {pct(cc['searchers']['share'][2])} without the pushed blocks.

More in [reports/milestone_5.md](reports/milestone_5.md#compared-with-published-work).

## Limitations

- **One week, and an unusual one.** The {pushes} pushed blocks change many results. The text gives those with and without them, but figures 2, 4, 5, 7 and 8 and the sensitivity table show the whole week. Nothing here shows what a normal week looks like.
- **CEX-DEX is inferred.** The test shows that an operator follows Binance prices, not that it hedges there. It could also trade with the trend or against another chain. The profit ignores exchange fees, the
  spread and losing trades unless stated.
- **The split between builder and proposer is an allocation.** If builders bid from arbitrage first, or keep some income out of their bids, the real split is different. The sum of the two is observed.
- **Builders pass money on.** They also pay addresses other than the proposer, some of it probably refunds. On-chain data does not say what these payments are for, so they are not taken off the builder's share.
- **Firms can be on several sides.** A searcher and a builder may belong together, as may be the case for the largest atomic searcher. One firm may also use many contracts.
- **Exchanges are missing.** Curve, Balancer, DODO and others are not decoded, so the atomic count and profit are lower bounds.
- **Hooks blur some amounts.** Uniswap V4 pools with custom code can pay out other amounts than their events say. Without arbs through such pools the atomic total is {a['without_hooks']:.0f} ETH instead of {a['gross']:.0f}.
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
"""
