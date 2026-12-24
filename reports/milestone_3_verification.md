# Milestone 3 verification

There were four checks. The first found that the detector counted sandwich halves as arbs. The second was
done after those fixes, the third after split routes and fork pools were added. The fourth, after
PancakeSwap V3 was added, is the current result.

# Fourth check, after PancakeSwap V3

**Result: 41,742 arbs with 128.32 ETH gross profit. All 84 sampled arbs are labelled correctly.**

Same method and limits as before: balance sheets from public nodes (traces from our own node), judged by the
session that wrote the detector, not on Etherscan. Seed `20261227`. The brief for an Etherscan check of the
new arbs is `reports/milestone_3_etherscan_brief_3.md`.

| Check | Result |
|---|---|
| On-chain facts | 117 of 117 match |
| 20 random arbs from those PancakeSwap V3 added | 20 of 20 correct |
| 10 largest arbs PancakeSwap V3 added | 10 of 10 correct |
| 20 random arbs | 20 of 20 correct |
| 5 largest arbs (same five as in the third check) | 5 of 5 correct |
| 10 random arbs whose profit went to a third address | 10 of 10 correct |
| 19 arbs that rely on netting (all judged in the third check) | 19 of 19 correct |

- **Why it was needed:** the second Etherscan check (`reports/milestone_3_etherscan_2.md`) found a PancakeSwap V3
  swap in `0xb78bb28e` that we had never downloaded. That arb now shows 0.000425 ETH, the profit Etherscan gave.
- **What changed:** 2,932 arbs (2.82 ETH) were added. 12 (0.002 ETH) dropped out, because with the PancakeSwap leg
  visible their decoded swaps no longer balance; the review below found 9 of them are probably real arbs with
  another leg we do not decode. One more moved to the sandwich class. The unclear arb of the third check,
  `0x467b910d`, is among the 9. 46 existing arbs changed amount (+0.10 ETH in total); 907 were only repriced
  (less than 0.0001 ETH in total).
- **Sandwiches:** none of the 30 new arbs in the sample follows an earlier trade by the same sender or contract
  in the same pools and block. All 208 sandwich pairs in the window have another user's trade in between.
- **One small error:** `0x1c33f51f` is recorded at 0.000151 ETH, but its pools paid out 0.000145. One leg is a V4
  pool with a hook, which settles slightly different amounts than its Swap event says (a known doubt).
- **Not checked this time:** the near misses in the sample were tested for facts only, not read one by one.

**Code review, after this sample was checked.** An independent reviewer decoded the PancakeSwap V3 logs again
and got the same 37,779 swaps, and found that real pool balances back the added arbs (21 of them, 0.007 ETH,
fall short of 95%). It found mistakes in the rule for partly reversed sandwiches: an opening that had already
been sold back could count again, and losses in the arb's other pools were ignored. After the fix 7 arbs
(0.04 ETH) are arbs again, so the total went from 128.28 to 128.32 ETH. The largest, `0x8d0b8e12` (0.035 ETH), is
a judgement call: its opening lost 7.6% of the profit, under the 10% limit. No sampled transaction changed.
The reviewer then checked the fix with a separate calculation, got the same 15 rows, and approved it.

# Third check, after the coverage steps

**Result at the time: 38,816 arbs with 125.36 ETH gross profit. 84 of the 85 sampled arbs are labelled correctly and
one is unclear.**

Same method and same limits as before: balance sheets from public nodes (traces from our own node), judged
by the session that wrote the detector, not on Etherscan. Seed `20261226`. An Etherscan brief for the new
arbs is in `reports/milestone_3_etherscan_brief_2.md`.

| Check | Result |
|---|---|
| On-chain facts | 118 of 118 match |
| 20 random arbs from those the coverage steps added | 20 of 20 correct |
| 10 largest arbs the coverage steps added (1 is also in the largest 5) | 10 of 10 correct |
| 20 random arbs | 20 of 20 correct |
| 5 largest arbs | 5 of 5 correct |
| 10 random arbs whose profit went to a third address | 10 of 10 correct |
| 21 arbs that rely on netting | 20 correct, 1 unclear |
| 8 sandwich closing halves | 8 of 8 have a losing opening half by the same bot |

- **The unclear one** is `0x467b910d7e…` (0.00003 ETH): more than half of the bot's gain came from filling a
  user's order, not from the pools.
- **Near misses:** about 12 of the 20 random ones look like real arbs with a leg on a venue that is still
  not covered. What the traders kept in them is very small.
- **Sandwiches:** all 185 pairs in the window have another user's trade between the two halves, and every
  pair nets a small profit (0.51 ETH in total).
- **Compared with the previous detector:** the coverage steps change no label of the 27,934 earlier arbs. The
  fix below moves 20 of them (0.04 ETH) to the sandwich class.

**Code review, after this sample was checked.** An independent reviewer rebuilt every arb's balance sheet and
found no material part of the added profit to be false: 10,836 of the 10,906 added arbs (41.51 of 41.55
ETH) passed all of its tests. It found one kind of sandwich still counted, where the bot sells back into the
victim's pool but rebuys elsewhere (`0xa7a92a30…`, 0.078 ETH). That is fixed: 24 arbs (0.13 ETH) moved to the
sandwich class, and the total went from 125.49 to 125.36 ETH. None of the
sampled transactions changed label. The new rule itself has not been independently reviewed.

# Second check, after the first fixes

**Result: 27,934 arbs with 83.94 ETH gross profit. Every arb in the sample is labelled correctly.**

It was done the same way as the first check, with the same limits (see "How this was checked" below):
not on Etherscan, and by the session that wrote the detector. The sample uses seed `20261225`. An
Etherscan check by the desktop session is prepared in `reports/milestone_3_etherscan_brief.md`.

| Check | Result |
|---|---|
| On-chain facts | 78 of 78 match |
| 20 random arbs | 20 of 20 correct |
| 5 largest arbs | 5 of 5 correct |
| 10 random arbs whose profit went to a third address | 10 of 10 correct |
| 11 arbs that rely on netting (1 is also in the largest 5) | 11 of 11 correct |
| **All sampled arbs** | **45 of 45** |
| 8 sandwich closing halves (3 largest, 5 random) | 8 of 8 correct; each pair nets 0.00004 to 0.0041 ETH |
| 20 random near misses | 18 follow the rules, 1 looks like a missed arb, 1 unclear |
| 5 largest near misses | 4 correct (lending positions), 1 unclear (`0xa4461d7e6f…`) |

- **Sandwiches:** all 173 pairs in the window have another user's trade between the two halves, and
  every pair nets a small profit (0.46 ETH in total).
- **Near misses:** 11 of the 18 look like real arbs with a leg on an uncovered venue, so they are left
  out on purpose. The likely missed arb is `0x8e4972e482…` (under 0.0001 ETH): the bot used a little of
  its own AAVE, which counts as a loss. The unclear one is `0xbfed1896f1…`.
- **Gross profit** matches the balance sheets. The one difference was `0x807046eccf…`, reported as 0.00038
  ETH when 0.00044 was made, because part went to a third address (fixed, see below).

## What was fixed

1. Sandwich halves have their own classes and are no longer in the headline.
2. Arbs whose profit goes to a third address count if nobody outside the pools came out behind.
3. When a leg is on an uncovered venue, profit is what the trader received, in the token worth most.
4. **Token prices, found during this check.** USDe was priced from a few trades in tiny WETH pools, tens
   of thousands of times too high, which added 2.68 ETH across three arbs (`0x578f311356…`,
   `0x71965eff1c…`, `0x9b8b62c0f1…`). Each token now uses its larger market.

5. **Sandwich openings mixed with other swaps, found in code review.** 8 more closing halves (0.23 ETH)
   are recognised when the opening is split over transactions or bundled with unrelated swaps.

6. **Two fixes from the Etherscan check** (`reports/milestone_3_etherscan.md`), after this sample was checked:
   - Paths are listed in the order the tokens moved, separate cycles are kept apart, and a path with a leg
     we do not decode is marked incomplete. 2,594 arbs had listed paths whose hops did not join up.
   - Profit the executor passes on is counted when a leg is uncovered. Only `0x807046eccf…` was affected,
     by 0.000064 ETH. No label changed, and the total is still 83.94 ETH.

Two earlier samples were also checked. Seed `20261223` exposed the price error and one over-strict rule;
seed `20261224` was clean (45 of 45 arbs) but predates fix 5. Each time a new sample was drawn.

# First check, before the fixes

The numbers below describe the detector at commit `a62bd81`, using the scripts at commit `28bbc36`.

**Result: the detector should be fixed before milestone 4.** The labels mostly hold up one
transaction at a time, but the headline profit does not: at least 111.87 of the 196.42 ETH is the
closing half of sandwich attacks, not arbitrage profit.

### How this was checked, and what it is not

- **Not checked on Etherscan.** HANDOFF.md section 6.2 asks for that. Etherscan and Blockscout refuse
  automated requests, and this session had no browser.
- **Not done by a separate session.** Linus asked the session that wrote the detector to do it, so
  this is less independent than the handoff intended.
- **What was done instead:** `scripts/03c_verify_sample.py` shares no code with the detector and does
  not read Swap amounts. It builds a balance sheet for every address in each transaction. Receipts
  come from two public nodes (PublicNode and MEV Blocker), which agree on every transaction. Traces,
  needed for native ETH, come from our own Alchemy node. The results below were then judged by hand.
- "Uncovered venue" is inferred from how the balances move; those contracts were not looked up.

### Summary

| Check | Result |
|---|---|
| On-chain facts (block, index, gas, fees, fee recipient, direct ETH to builder) | 59 of 59 match |
| 20 random arbs | 20 of 20 correct |
| 5 largest arbs | **2 of 5 correct**; 3 are sandwich halves |
| 10 arbs that rely on netting (1 is also in the largest 5) | 10 of 10 correct labels; gross is wrong in 3, all tiny |
| **All sampled arbs, by count** | **31 of 34 (91%)** |
| 20 random near misses | 13 follow the rules; 7 are arbs the detector missed |
| 5 largest near misses | 4 correct, 1 unclear |

The 91% is over a sample that deliberately includes the largest arbs. It passes the handoff's 90% bar
by count, but not in value, which is what the project reports.

### Finding 1: sandwich halves are counted as arbitrage profit (serious)

Example, block 26,580,625, bot `0x1f2f10d1…`:

| Tx index | Trade | Bot's result |
|---:|---|---:|
| 210 | pays 61.42 WETH into a V2 pool, sells the tokens on V3 for 0.62 WETH | -60.7975 ETH |
| 212 | another user sells the token on V3 | |
| 213 | buys the token on V3 for 0.62 WETH, sells into the V2 pool for 61.42 WETH | +60.7980 ETH |

The detector labels index 213 an arb with 60.80 ETH profit. The bot really made about 0.0004 ETH.
Index 210 was labelled `cycle_loss`; that class totals **-178.87 ETH**, which the report never showed.

Over the whole window (`scripts/03d_check_sandwiches.py`):

| | Arbs | Gross ETH |
|---|---:|---:|
| Reported | 27,255 | 196.42 |
| Confirmed: the bot's opening trade is a `cycle_loss` in the same block | 162 | 111.87 |
| (what those bots made, both halves together) | | 0.31 |
| Wider test: any earlier opposite trade by the same bot in the same pool and block | 551 | 118.75 |
| **Left after removing every flagged arb** | **26,704** | **77.67** |

The wider test probably also removes some real arbs, so 77.67 ETH is a cautious figure; removing only
the confirmed ones leaves 84.55 ETH. Sandwiches across blocks, or using different addresses, are
not caught.

The largest near miss, `0xc1f606cc3d…` (67.19 ETH, `cycle_profit_elsewhere`), is also a sandwich half;
the pair made 0.0041 ETH.

### Finding 2: arbs that pay a third address are missed

All 7 `cycle_profit_elsewhere` transactions in the random sample are real arbs. The class holds 886
cycles and 70.66 ETH, of which 67.19 ETH is the sandwich above, so at most about 3.5 ETH is missed.

### Finding 3: `cycle_other_token_loss` is mostly arbs through uncovered venues

11 of the 12 in the random sample look like real arbs with one leg on a venue we do not cover. The
detector is right not to price them from the covered legs alone, but the class description ("a net
trade of one token for another") is misleading. The largest ones are lending position changes.

### Recommended before milestone 4

1. Group a bot's transactions within a block. Give sandwiches their own class and count the net of
   the group, not the closing half.
2. Accept arbs whose profit goes to a third address when no other party loses.
3. Choose the start token by value, so dust in another token cannot win.
4. Regenerate the report, show the ETH total of every class, and repeat this check on a new sample.

### Random arbs

| Tx | Label | Gross ETH | Result | Note |
|---|---|---:|---|---|
| [`0x19ca955f7f…`](https://etherscan.io/tx/0x19ca955f7f37ce7500f7af2ac79a26081fc8f6558111a3de9ec6c5a7afe61dd3) | atomic_arb | 4.50797e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x26f5e258ab…`](https://etherscan.io/tx/0x26f5e258abefe6ebf64702c30476a186c662374f97660005c8d968dfa8f79e8f) | atomic_arb | 0.00017471 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x85036f4e36…`](https://etherscan.io/tx/0x85036f4e36412ebe8b61e38022983e37f6e0c3311af0105dbab512e15c6ce2b3) | atomic_arb | 5.51951e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x5abb040cb4…`](https://etherscan.io/tx/0x5abb040cb4b970765ba87259e0bbe5798fd1fe3942b8390ff507e4fff61a12d7) | atomic_arb | 1.74118e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0xa84cb3297b…`](https://etherscan.io/tx/0xa84cb3297b414a3636dbbbc1f0e1813c8a02fec0a76419e01659fe213566a150) | atomic_arb | 8.42798e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x025164ec70…`](https://etherscan.io/tx/0x025164ec7047d4aa4287566d0c52e6e87c099baf9b321b404425d6b6cc040a15) | atomic_arb | 0.000233226 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x022bc5e375…`](https://etherscan.io/tx/0x022bc5e375d880e7726f356e308d273f1f22770e366c7d9aeee04d1bba51b39f) | atomic_arb | 3.58984e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0xc0cd0cb083…`](https://etherscan.io/tx/0xc0cd0cb0836e107925d99cd3de48032a4d53ed7cc606723f57f6a1e7a0a01ce5) | atomic_arb | 9.31468e-06 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0xa70cb5d6a5…`](https://etherscan.io/tx/0xa70cb5d6a54ab7c504a6092bd89396a5fd3bb3e907de73036ef3de66f5b8f79b) | atomic_arb | 6.73117e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x1ff6968305…`](https://etherscan.io/tx/0x1ff696830586da544d6706eee11b27beccc4ca1f5004567a40f877f69c53a07f) | atomic_arb | 2.48542e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x82334df395…`](https://etherscan.io/tx/0x82334df3952353a4d2e035989f7b1f7b61dbb0f1d5fc73a60f0b54e8b2380b8c) | atomic_arb | 1.88141e-05 | match | As above; 0.0000017 ETH also goes to a third address (`0xfde6c74f`). |
| [`0x028f60991c…`](https://etherscan.io/tx/0x028f60991c293a8deadd853ef4f76e8e14216ef78c39c25878671b945439c4f1) | atomic_arb | 0.000477195 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x448aa4e5d0…`](https://etherscan.io/tx/0x448aa4e5d0a9479f56164e54c9d635190e8877ffaa7cf9aefb30bae35f65ed85) | atomic_arb | 7.05239e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0xd6eec9322c…`](https://etherscan.io/tx/0xd6eec9322c682b69884f136304486f67f4f9ac40b193ceb307ce449f01ab39d0) | atomic_arb | 0.000232591 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0xc2660cc20a…`](https://etherscan.io/tx/0xc2660cc20a659a9ee5464807a05d73459cbd8cc271e1efbb4360bd59361b1284) | atomic_arb | 0.000251132 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x480d72c124…`](https://etherscan.io/tx/0x480d72c124de1ab6f59828c4b8d633ed221960b26a856f2a1397a47f2b05cf13) | atomic_arb | 1.28082e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x6efba8ebf0…`](https://etherscan.io/tx/0x6efba8ebf06c85df7d3b22f08074a97bdfcd33d2e2c4956e996c00aaa310c01a) | atomic_arb | 0.000257168 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0xc05d108446…`](https://etherscan.io/tx/0xc05d10844607b3a3cf028d36a58efe8ffc74942a587f2e92d384b1856e348604) | atomic_arb | 0.000128735 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x181f7a3f45…`](https://etherscan.io/tx/0x181f7a3f456f7938b6e6126d6611eed7e69d653115b9c47f4d27db4f07c0873b) | atomic_arb | 0.000912858 | match | Pools lose the reported profit; only the trader's side and the builder gain. |
| [`0x6f73695c60…`](https://etherscan.io/tx/0x6f73695c603874892e4dc6f3c321d65c14c743494dc613a0b591c453bbddf101) | atomic_arb | 2.10855e-05 | match | Pools lose the reported profit; only the trader's side and the builder gain. |

### Largest arbs

| Tx | Label | Gross ETH | Result | Note |
|---|---|---:|---|---|
| [`0xe8ce8025ce…`](https://etherscan.io/tx/0xe8ce8025ced979dc482fa3fda0d7a9c2affc72dbb7941a483834ce448df27411) | atomic_arb | 60.7979 | **mismatch** | Closing half of a sandwich: two or three transactions earlier the same bot made the opposite trade in the same pools at almost the same loss. Pair nets 0.0004 ETH. |
| [`0x6c5bea6926…`](https://etherscan.io/tx/0x6c5bea6926d839c8d6b4aa2a515ccfc8d87e49d61be841bb96a49b5cf3ae0b30) | atomic_arb | 24.9958 | **mismatch** | Closing half of a sandwich: two or three transactions earlier the same bot made the opposite trade in the same pools at almost the same loss. Pair nets 0.0004 ETH. |
| [`0xabffa3338b…`](https://etherscan.io/tx/0xabffa3338b973a79c425a3505fd788dd60621c07d8566cfe9cd60c7db2713ab2) | atomic_arb | 8.32799 | match | Backrun of a 1,557 WETH trade one transaction earlier; no earlier trade by this bot. 7.08 ETH goes to the builder, 1.25 ETH to `0xa0f4af03`. |
| [`0x37e093aea0…`](https://etherscan.io/tx/0x37e093aea0a69c51489325b9237014833ac1ebba522e00e8e1ac28d5f4b42af9) | atomic_arb | 3.89271 | **mismatch** | Closing half of a sandwich: two or three transactions earlier the same bot made the opposite trade in the same pools at almost the same loss. Pair nets under 0.0001 ETH. |
| [`0x8e0a5df39e…`](https://etherscan.io/tx/0x8e0a5df39e445e08d3c15344c10d3bfc444e2954fb2c39f0dbfe4273dc9ff085) | atomic_arb | 6.00861 | match | Real arb with a USDC/USDT leg through an uncovered venue. 5.59 ETH to the builder, 0.42 ETH kept. Also in the netting group. |

### Arbs that rely on netting

| Tx | Label | Gross ETH | Result | Note |
|---|---|---:|---|---|
| [`0xa8388ab988…`](https://etherscan.io/tx/0xa8388ab9884cb880563c1fd1fcc8dfb171eeae07badfe31410a0ea58cee41942) | atomic_arb | 0.0310528 | match | Real arb with a leg through an uncovered venue; netting is right. |
| [`0x133939f9e1…`](https://etherscan.io/tx/0x133939f9e1b3342e9f04429ca4855f3fae27e7c2d86ed673bf38ab09967fa5cd) | atomic_arb | 0.00221668 | match | Real arb, but gross is understated: reported 0.0022 ETH, builder and trader together receive 0.0069 ETH. |
| [`0x807046eccf…`](https://etherscan.io/tx/0x807046eccf2914d4b999f2f0f427239173eca6bf5914992204a3ffd50a850e79) | atomic_arb | 0.000440501 | match | Real arb with a leg through an uncovered venue; netting is right. |
| [`0x191eb2853b…`](https://etherscan.io/tx/0x191eb2853bd763a64fa9de236a66feba3a43255416c5017503706a4bb5ccca53) | atomic_arb | 0.000211812 | match | Real arb with a leg through an uncovered venue; netting is right. |
| [`0x588ff0f0ec…`](https://etherscan.io/tx/0x588ff0f0ec7f3e1191b0b7f0a68e059daa799c18b45d094a5a860390ca4e4872) | atomic_arb | 5.65119e-05 | match | Real arb with a leg through an uncovered venue; netting is right. |
| [`0xd22d9705f1…`](https://etherscan.io/tx/0xd22d9705f102413e0d6f515553ae160a3873de74335e83d8ff5b4c588c0e3c96) | atomic_arb | 4.68061e-05 | match | Real arb with a leg through an uncovered venue; netting is right. |
| [`0x2e7b67c58f…`](https://etherscan.io/tx/0x2e7b67c58f0208bb75b6218f3d70bda5eb7308b7cb6662a37a5559c9731a8f20) | atomic_arb | 4.47562e-05 | match | Real arb with a leg through an uncovered venue; netting is right. |
| [`0x225fe7b497…`](https://etherscan.io/tx/0x225fe7b4970bf030c1d618f4b1fc860ea1c6378f3cf780d36e5b4e8b3ba1cd49) | atomic_arb | 2.85864e-13 | match | Real arb, wrong start token: gross is reported as 4e-10 UDS, the bot actually keeps 0.116 USDC. |
| [`0x2aa14aa2ed…`](https://etherscan.io/tx/0x2aa14aa2edf9fa4ace9eaa4d7d4e9fe811e3668316d1baf0351e0a4307e875bf) | atomic_arb | 5.54399e-14 | match | Real arb, wrong start token: gross is reported as 2e-6 BEARDY, the bot actually keeps 0.00013 WETH. |

### Random near misses

| Tx | Label | Gross ETH | Result | Note |
|---|---|---:|---|---|
| [`0x389ad04971…`](https://etherscan.io/tx/0x389ad04971fd38dab1536453a9d1eeb7df9fc69423ae93e26fda9015b98286a2) | cycle_other_token_loss | 0.0102558 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0xbeabef3f` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0xbcee0abbdd…`](https://etherscan.io/tx/0xbcee0abbdd944cdcbce611a9cbd29ee96ccb061baa156a7ed7581230f8ac4789) | cycle_other_token_loss | 4.80676 | match | Lending position change (aToken and debt token burned), not an arb. |
| [`0x1826759268…`](https://etherscan.io/tx/0x1826759268d9c21f5e054f5a64aeedeebf74774c9864403635b5dd4536ea903d) | cycle_profit_elsewhere | 0.000386333 | **mismatch** | Real arb: nobody loses except the pools. The profit goes to an address that is neither `tx.from` nor `tx.to`. |
| [`0x4a923f0cf8…`](https://etherscan.io/tx/0x4a923f0cf882fcd08b012c40f069464c8b1a6bb960f2d4d60c252d43a0f6733a) | cycle_profit_elsewhere | 3.18686e-05 | **mismatch** | Real arb: nobody loses except the pools. The profit goes to an address that is neither `tx.from` nor `tx.to`. |
| [`0x7256bddcea…`](https://etherscan.io/tx/0x7256bddceadeec1e5faaeb8918cbca0a725dbb6afd64ea024822491faedbd682) | cycle_other_token_loss | 0.041039 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0xbebc4478` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0x148b96b374…`](https://etherscan.io/tx/0x148b96b374de12bc2cc21bfb654072bd75890803b3380df728de47b8507d33e8) | cycle_profit_elsewhere | 0.000114641 | **mismatch** | Real arb: nobody loses except the pools. The profit goes to an address that is neither `tx.from` nor `tx.to`. |
| [`0x7b1211a345…`](https://etherscan.io/tx/0x7b1211a3454a730402275699f4880c8705468350a6f458ba451452c9c5b9dc84) | cycle_other_token_loss | 0.0277197 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0x390f3595` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0x7710e6cb7b…`](https://etherscan.io/tx/0x7710e6cb7b5c8dce21fecb68c89bb04183ee3747b0953146a6f646f9fec593b6) | cycle_other_token_loss | 0.0224767 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0x1445f32d` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0x161c68631c…`](https://etherscan.io/tx/0x161c68631c14c2c742a3409de04e1511fe46415c08aa71b010da2b2ec4f67df7) | cycle_other_token_loss | 0.962318 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0x01553582` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0x3f5be02679…`](https://etherscan.io/tx/0x3f5be02679a8c1c68e3d59b350706cc32ef0a51fc90ba2a77ad37f121d2713ca) | cycle_other_token_loss | 0.5182 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0xe0e0e08a` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0x44d7c2c602…`](https://etherscan.io/tx/0x44d7c2c6020e3c332a0456556b51e49bb47c6abc861845493d79f1174a7d3f3b) | cycle_other_token_loss | 0.150958 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0x3312cc37` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0xdafef0577c…`](https://etherscan.io/tx/0xdafef0577ce6585d84460d022053dcc3611f11ca3098baae511c5afb79a86738) | cycle_profit_elsewhere | 0.000142209 | **mismatch** | Real arb: nobody loses except the pools. The profit goes to an address that is neither `tx.from` nor `tx.to`. |
| [`0x5bd6c9c72d…`](https://etherscan.io/tx/0x5bd6c9c72d8f2980c55103ac613667ed46633afb1db62f0d44a8f12c35842b54) | cycle_profit_elsewhere | 5.91822e-05 | **mismatch** | Real arb: nobody loses except the pools. The profit goes to an address that is neither `tx.from` nor `tx.to`. |
| [`0xe31760f45a…`](https://etherscan.io/tx/0xe31760f45a641ef3134be5a61c4f881edeb5fa26d084e651bcfc5f1f5c6f1e7e) | cycle_other_token_loss | 0.000622531 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0x084f0026` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0x620bbe7bfd…`](https://etherscan.io/tx/0x620bbe7bfd1f67e8e33c4424c94542b95d948d979cca7ce3a673c503625897ce) | cycle_other_token_loss | 0.207125 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0xc9d748e6` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0x7523c645fb…`](https://etherscan.io/tx/0x7523c645fb6bbb69b31a44f9e077cbb7816b07a81f085cfa815faad9f88aeb52) | cycle_other_token_loss | 9.77523 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0x0251960c` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0xf1188b85ee…`](https://etherscan.io/tx/0xf1188b85ee5cd714ac838b640d7a4f6f1f54225600218b29e81d2c41e6ae77a6) | cycle_other_token_loss | 0.0239903 | match (missed arb) | Label follows the rules, but this looks like a real arb: `0x01553582` takes the other side of the trade like an uncovered venue, and only the trader and builder come out ahead. |
| [`0x70446bf52c…`](https://etherscan.io/tx/0x70446bf52cd70628ffecf4e401e05fb42203772f720dae04bde1f22578207532) | cycle_profit_elsewhere | 0.00121901 | **mismatch** | Real arb: nobody loses except the pools. The profit goes to an address that is neither `tx.from` nor `tx.to`. |
| [`0x9d2fa145a8…`](https://etherscan.io/tx/0x9d2fa145a8850c5aacc448e8f9d60160f0bd9e5ac213be427b7fc743f2a9520c) | cycle_loss | -0.000146277 | match | Real loss for the sender. |
| [`0x72fdc5e588…`](https://etherscan.io/tx/0x72fdc5e588252e3cb245c24b987725252c352bf825950234c5a6792b9d189b7a) | cycle_profit_elsewhere | 3.83605e-05 | **mismatch** | Real arb: nobody loses except the pools. The profit goes to an address that is neither `tx.from` nor `tx.to`. |

### Largest near misses

| Tx | Label | Gross ETH | Result | Note |
|---|---|---:|---|---|
| [`0xa4461d7e6f…`](https://etherscan.io/tx/0xa4461d7e6f5356c1da8d0aa4114df29697cfb15f3fcddc6b02ba2508df4d7283) | cycle_other_token_loss | 877.55 | unclear | Large USDC/USDT flow mixed with lending changes and several other venues; about 2,352 USDT ends at `0x09948439`. |
| [`0x466158239e…`](https://etherscan.io/tx/0x466158239e545ae1a367387ae17b84e60e323d478c19b55e5776e92711d3152e) | cycle_other_token_loss | 187.823 | match | Lending position change funded by a swap (aToken and debt token move), not an arb. |
| [`0xca1ea25aba…`](https://etherscan.io/tx/0xca1ea25aba960a9743b79531d1bf79691e337cc60de97fc7978c1b5c4d571526) | cycle_other_token_loss | 157.686 | match | Lending position change funded by a swap (aToken and debt token move), not an arb. |
| [`0x5f81bf48c1…`](https://etherscan.io/tx/0x5f81bf48c1d6cd3b4ab019d006d9d2ecc9cada7891de18206cdb2e88b66ff6a2) | cycle_other_token_loss | 150.64 | match | Lending position change funded by a swap (aToken and debt token move), not an arb. |
| [`0x38b9c6f491…`](https://etherscan.io/tx/0x38b9c6f4918310d432fbaf56b32f03feb30048a27f39fe6ac47a9a64f47ba4b8) | cycle_other_token_loss | 110.371 | match | Lending position change funded by a swap (aToken and debt token move), not an arb. |
