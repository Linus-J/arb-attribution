# Milestone 3: second independent check on Etherscan

Date: 2026-12-23. Sample: `milestone_3_sample.json`, seed 20261226 (same rows as the pinned copy
`milestone_3_sample_20261226.json`). All 10 `new_largest`, all 20 `new_random`, and the 13
`relies_on_netting` rows that were not in the first sample. `milestone_3_verification.md` was not read.

## Result

- **`atomic_arb` label: 43 of 43 correct.** Only `new_random` is a random sample: 20 of 20, which puts the
  true share among the newly found arbs above about 83% (95% confidence interval).
- **Facts: no mismatches** in block, position, sender, contract, priority fee or ETH paid to the builder.
- **Gross profit: 42 of 43 confirmed.** The exception, `0xb78bb28e`, is right to within about 1% only by luck.
- **Swaps: 42 of 43 as listed.** The same row misses a swap and names a pool as the profit recipient.
- **Fork pools:** every fork-pool swap matched real token transfers. Three pools keep an extra fee, noted below.
- **Sandwiches: no opening half found** for any of the 10 largest.

## Problem 1: PancakeSwap V3 is missing entirely

`0xb78bb28e` has a seventh swap that the detector does not list, in
[`0xacdb27b2…`](https://etherscan.io/address/0xacdb27b266142223e1e676841c1e809255fc6d07). Etherscan names the
contract `PancakeV3Pool`. Its Swap event has a different signature (topic `0x19b47279…`) from Uniswap V3's
(`0xc42079f9…`), and that topic was never downloaded.

Effect on this row: the 0.629853 USDT recorded as profit paid to a third party was really sold in that pool.
The real profit is 0.000425 ETH (0.000245 to the builder, 0.000180 to the sender); 0.000428 is recorded. The
label is right, but `path_complete`, `profit_to` and `profit_recipient` are wrong.

Size, from the data on disk (commit 8ba5963), for this one pool only:

- 8,769 transactions move tokens in or out of it.
- 6,658 of those also have a covered swap but are not detected as any kind of cycle. Some may be missed arbs;
  how many is unknown.
- 12 are labelled `atomic_arb` (0.10 ETH), and none is flagged as having an uncovered leg.
- 6 arbs name this pool as the profit recipient.

Other PancakeSwap V3 pools are not counted.

## Problem 2: "executor" can mean another address

In `0x3a7d393e`, `0xc84d5f50`, `0x14a423b6` and `0x8cfec9ce` the profit left after the builder went to an
address that is neither the sender nor the called contract, although `profit_to` is "executor". This does not
affect gross profit. It matters if milestone 4 reads `profit_to` as who kept the remainder.

## New largest (10)

| tx | result | gross | route | note |
|---|---|---|---|---|
| [0xb2bc0fde](https://etherscan.io/tx/0xb2bc0fde6a7270d3b4375a007d2df819333dcc7d25a1806d1f3f93d32eb9abc1) | match | 3.29963 WETH | 7 swaps, walk | no opening found |
| [0x73cda7f2](https://etherscan.io/tx/0x73cda7f250cfc01a8254b1645c18941d751872668ef401d026a594c8815b69b0) | match | 3.18094 WETH | 9 swaps, split | also 244.66 USDT profit, sent to `0xc0ca1bde…`, not in gross |
| [0x3a7d393e](https://etherscan.io/tx/0x3a7d393ee90b3a1c5bd43c3b96ecde8bb9de4d29323f88a4a6b2636f8d4538a4) | match | 2.50263 WETH | 10 swaps, split | the 0.5007 WETH left after the builder went to `0x2f0ccad3…`, not to the bot contract |
| [0xab5358b6](https://etherscan.io/tx/0xab5358b654fff0f92cd0895048601d3afaba7d8024b53b9c6bbc3ff713c40954) | match | 1.67122 WETH | 34 swaps, split | 34 swaps; also 7.99 DAI and 0.00019 WBTC profit, sent to `0xc0ca1bde…`, not in gross |
| [0xc84d5f50](https://etherscan.io/tx/0xc84d5f50e5905fd324d7baf7f1385bae9e55bf0596558e767ed5c4bb76d71bea) | match | 1.537 WETH | 10 swaps, split | the 0.3076 WETH left went to `0x2f0ccad3…` |
| [0xd35f54c3](https://etherscan.io/tx/0xd35f54c33d45bd9d06859ce283109c2189738c09d56ecfa5702a10a124bd662a) | match | 1.4137 WETH | 8 swaps, split |  |
| [0x14a423b6](https://etherscan.io/tx/0x14a423b6b3e4f1c5d9cb0c9bbc7193b1c5054068850ede995bc865facce92638) | match | 1.19803 WETH | 11 swaps, split | the 0.2399 WETH left went to `0x2f0ccad3…` |
| [0x9e97ae97](https://etherscan.io/tx/0x9e97ae97fbf70a7e61f1963e92e0467f4c0907cb4decee88ffa9ff0be627046f) | match | 0.975224 WETH | 10 swaps, walk |  |
| [0x2409278f](https://etherscan.io/tx/0x2409278f3fb77519a8432a26d6559d7b77c7c1aba76655c333ebc24a6627904d) | match | 0.911952 WETH | 9 swaps, walk |  |
| [0x73be5376](https://etherscan.io/tx/0x73be537691115604df93fbf5afeb1a4d0ce9e5bac6eed26b6c5bb4cc9641ef0f) | match | 0.819654 WETH | 4 swaps, split | also read in the first check |

The full transaction lists of the eight blocks were searched for earlier transactions by the same sender or
to the same contract. Only the `0xa18fd8b6…` bot had any: 8 in its three blocks besides the sampled ones (`0xd05a2f06` was
read in the first check). Each is a separate cycle that gained WETH and lost no token, so none is an opening half.
An opening by an unrelated address, or in an earlier block, would not have been seen.

## New random (20)

| tx | result | gross | route | note |
|---|---|---|---|---|
| [0xcd25cd3f](https://etherscan.io/tx/0xcd25cd3f9203971c758651fcc12010c3bb42508c422e0f39bc81ab8e7f53da0f) | match | 1.60526e-05 WETH | 4 swaps, split |  |
| [0x65955be0](https://etherscan.io/tx/0x65955be0af985f8a01e996a394d856138f01697bb1da6c15939470812931a7b5) | match | 2.14947e-05 WETH | 7 swaps, walk |  |
| [0xc7088d46](https://etherscan.io/tx/0xc7088d46ab39ac0a7b7e96b2cd9307d22bd6533f2679e96daa1a0779795e0739) | match | 0.000178617 WETH | 3 swaps, walk |  |
| [0x5a0a8f1b](https://etherscan.io/tx/0x5a0a8f1b12c19a70e8732cbb002259e79154376eadd1c2730152468cb859b66a) | match | 2.2045e-05 WETH | 5 swaps, split |  |
| [0x7c47336f](https://etherscan.io/tx/0x7c47336f58456de025cd14ca332415e10adfc9c7a6f8c8316e4da7c17bbe0253) | match | 0.000410713 WETH | 7 swaps, walk |  |
| [0x63afe72c](https://etherscan.io/tx/0x63afe72c0d44e4ebf40cf58fb6718a20b7e5404f61a1280c3c6db9b16ac2a17a) | match | 3.52953e-05 WETH | 5 swaps, walk |  |
| [0x11eb2442](https://etherscan.io/tx/0x11eb2442024872cf345bcf6d11038578f8541f2d55d2a04346066a485f7c2028) | match | 3.88497e-05 WETH | 3 swaps, walk | fork pool `0x3e30fbdf…` pays a 0.5% USDC fee to `0xcd921724…`; gross is unaffected |
| [0xc3ddb2a9](https://etherscan.io/tx/0xc3ddb2a9315a001413ad11288e8d6545bb583ad73fa45d03e20271a69528e903) | match | 0.00386578 WETH | 6 swaps, split |  |
| [0xc69c5de7](https://etherscan.io/tx/0xc69c5de7dcd433c2ae6cdeceaf8a107671d5771ce6a7df23da084d2edc2dc00c) | match | 0.000342002 WETH | 3 swaps, split |  |
| [0x90908cc2](https://etherscan.io/tx/0x90908cc20fc50b130e717be60984d3af2566c43c84e7eb6bd02376b1ce331699) | match | 3.90524e-05 WETH | 2 swaps, walk |  |
| [0x800f0ddd](https://etherscan.io/tx/0x800f0dddf87120e7298eb68dc0905d58cfb3c2f26c839461bd0ac81d2373110e) | match | 3.26039e-05 WETH | 7 swaps, walk |  |
| [0x3d98760f](https://etherscan.io/tx/0x3d98760feda05c7c3e46a1702dae26629dd7a6387029f9c29474ac98f3d637ec) | match | 0.03923 USDT | 2 swaps, walk | fork pool `0x8a02454c…` also sends 0.072434 USDT to a fee address; gross rightly leaves this fee out |
| [0x7459fbf0](https://etherscan.io/tx/0x7459fbf0fe20a7596fac30de5a672ca424572b7ee457fd122b0f75978d0bb0da) | match | 0.000108347 WETH | 2 swaps, walk |  |
| [0x8cfec9ce](https://etherscan.io/tx/0x8cfec9ce9903ac5324220ef039b355048f43072199d2a2823632413bc3a4a137) | match | 0.000134078 WETH | 8 swaps, split | 0.0000441 ETH left after the builder went to `0x6d613781…` |
| [0x98b04f1d](https://etherscan.io/tx/0x98b04f1deee84783c7fd48cb0600fd70eaefc09520b15fb9234e4b263938f6da) | match | 4.83343e-05 WETH | 10 swaps, split |  |
| [0x06aec405](https://etherscan.io/tx/0x06aec405f72d5b04c2686d790aec6755177cb34872a7124a5f214a983339d55f) | match | 0.000110821 WETH | 3 swaps, split |  |
| [0x3b993d30](https://etherscan.io/tx/0x3b993d303ea402ab9c0045d340f46ebbe54670264b0a51e6e3a3db4fe00f6679) | match | 2.65079e-05 WETH | 4 swaps, walk | third-party recipient `0x26dedb41…` confirmed |
| [0xb78bb28e](https://etherscan.io/tx/0xb78bb28eb67870dde4a53b0332c4069a1fe32da5f30d0d14e968b3f0e7f7b8a4) | mismatch (path, recipient) | 0.629853 USDT | 6 swaps, split | a seventh swap, in a PancakeSwap V3 pool, is missing; see Problem 1 |
| [0x477d8a5b](https://etherscan.io/tx/0x477d8a5be8191999a114a19e645fa45c7c0fa19f7d29d8ccd93011ded76a47c1) | match | 0.000152841 WETH | 11 swaps, split |  |
| [0x57bfaecf](https://etherscan.io/tx/0x57bfaecf7f3f6c4d15f3ba79f9565d8b746660d70a4333676366d30908a6871b) | match | 9.41594e-05 WETH | 3 swaps, walk |  |

## Relies on netting, not in the first sample (13)

Gross here is what the trader's side and the builder gained. All 13 are correctly marked incomplete.

| tx | result | gross | route | note |
|---|---|---|---|---|
| [0xe9c56bc8](https://etherscan.io/tx/0xe9c56bc8f80971b4a2f1baa31ccd5ff0eb8f4e97583175cb1d07868dafcf7fa3) | match | 0.00349987 WETH | 3 swaps, walk | missing leg: `0x96c71160…` (USDC to WETH) |
| [0x99ed2f47](https://etherscan.io/tx/0x99ed2f47c2880513379d2bd3db10d5a3a6dfee52412af65e15798ac541488e8e) | match | 0.0022769 WETH | 5 swaps, split | missing leg: Curve crv2pool |
| [0x82b3d3d7](https://etherscan.io/tx/0x82b3d3d74b305256cdcaa219e36f972e912f46f1170da26de92242a4a26d2006) | match | 0.000697082 WETH | 3 swaps, split | missing leg: DODO; profit split over three addresses and the builder |
| [0x690270a0](https://etherscan.io/tx/0x690270a0649bed686316736ad0e7c1ac5d0babd493dbe7a4fd35587105cf1634) | match | 0.000664386 WETH | 3 swaps, split | missing leg: DODO |
| [0xa2834e71](https://etherscan.io/tx/0xa2834e7195316a73fdb1fba00d083c8707e43d75d927da2a7568504d69203f0b) | match | 0.000482901 WETH | 3 swaps, walk | missing leg: DODO |
| [0x887de284](https://etherscan.io/tx/0x887de28489eeb7d58fe168055f5355bc4d02bb69d5055938ba7d6bc769bbc22b) | match | 0.000274659 WETH | 3 swaps, walk | missing legs: two Curve pools |
| [0x3f5be026](https://etherscan.io/tx/0x3f5be02679a8c1c68e3d59b350706cc32ef0a51fc90ba2a77ad37f121d2713ca) | match | 0.000163757 WETH | 3 swaps, split | missing leg: Ekubo |
| [0x56313e88](https://etherscan.io/tx/0x56313e88681333c2c342c984036846eacc1a065728def1540e47555b2c4cd425) | match | 0.000133633 WETH | 4 swaps, split | missing leg: Ekubo |
| [0x31cda2ff](https://etherscan.io/tx/0x31cda2ff5ddf5625e445777f5d8cdb004397f0c96a6d543281c6a8e4749fdc07) | match | 0.142783 USDT | 4 swaps, split | profit was credited as a claim inside the V4 Pool Manager, not transferred; missing leg is a Sky USDS/DAI/USDC conversion |
| [0x2756b58a](https://etherscan.io/tx/0x2756b58a51184f7f5e3c838bd0340bca8e05aedb7bcacdf4a6c6e26b3953f6b7) | match | 6.01283e-05 WETH | 4 swaps, walk | missing leg: Curve; fork pool `0xe9930ea6…` also sends 0.0000584 WETH to a fee address, rightly left out |
| [0x467b910d](https://etherscan.io/tx/0x467b910d7e11bdb0a673f1eec66a4af83486e92f0536d0d3b3698e4d29ff431c) | match | 3.17867e-05 WETH | 4 swaps, split | missing legs: `0x6dc8de73…` and the pool `0x1445f32d…`, which emits the same Swap event as PancakeSwap V3 |
| [0x012478e0](https://etherscan.io/tx/0x012478e0d653b72bedbd2f9d4208aac978b3b7038b3e5395acf7323da5d05adb) | match | 2.91291e-05 WETH | 3 swaps, split | missing legs: Ekubo and `0x8eede294…`; also 0.016 USDC profit |
| [0xe64ffd60](https://etherscan.io/tx/0xe64ffd60ac9165f4430be27db5fd0a5f1ea9e4d75ee313a7b4b895cf4579feba) | match | 2.82698e-05 WETH | 5 swaps, split | missing leg: xSHIB redemption; also small ELON and xSHIB leftovers |

## Extra: the new sandwich rule

The coding session asked for a look at one pair caught by commit 8ba5963. **The new label is right.**
[0x4196fb66](https://etherscan.io/tx/0x4196fb6694fc780d034e272bfca19ca351c7e5b8910dd65846c089bd6187b55f)
(block 26577429, position 377) and
[0xa7a92a30](https://etherscan.io/tx/0xa7a92a3038d7948bf8e1c578e5275e86b02db8d9834598cdf32078794ccd6bd6)
(position 379) have the same sender and contract, with one transaction between them. The first puts 423,749
USDT into pool `0x11b815ef…` and the second takes it out again, ending 0.0777 WETH and about 222 USDT ahead.

The mechanism is not only a swap back: the first also adds liquidity to that pool (`Mint`) and the second
removes it (`Burn`, `Collect`), so this is a just-in-time liquidity trade around the transaction in between.
That transaction was not read.

## How it was checked

Values were read from public transaction pages in Linus's Chromium: overview, internal transactions and event
logs. Gross profit was recomputed from token transfers and ETH movements. No bot check appeared.

Not checked: `fee_recipient` where the transaction sent it no ETH, sandwich openings outside `new_largest`,
and whether fork pools' tokens are otherwise trustworthy.
