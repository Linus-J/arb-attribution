# Milestone 4: check on Etherscan and the relays

Done on 2026-12-23 in a browser on public Etherscan pages, plus the relays' public JSON. It follows
`reports/milestone_4_etherscan_brief.md`; the sample is `reports/milestone_4_sample.json` (commit `46b02bc`). All amounts are in ETH.

## Result

**25 of 25 rows match. No mismatch, none unclear.**

| Check | Result |
|---|---|
| Block, position, sender, called contract | 25 of 25 |
| Priority fee, burned base fee | 25 of 25 |
| ETH sent inside the transaction to the fee recipient | 25 of 25 to the wei (15 with a payment, 10 without) |
| WETH sent to the fee recipient | none in 25, as recorded |
| Bid, proposer address (relay JSON) | 24 of 24 blocks |
| Builder's payout to the proposer | 24 of 24 blocks to the wei; it always ends at the sample's `proposer_fee_recipient` |
| `proposer_share_eth`, `builder_share_eth` recomputed from the values read | 25 of 25 |
| searcher + builder + proposer + base fee = gross | 25 of 25 (largest gap 2e-15) |
| Block revenue rebuilt from Etherscan | 4 of 4 blocks, exact |

This confirms the inputs and the arithmetic. It cannot confirm that dividing a block's bid in proportion is the right model;
the report already calls that an allocation.

## Rows

"To builder" is priority fee + direct ETH, computed from Etherscan. L1 to L5 are the largest.

| # | tx | block | to builder | bid (relay) | result | note |
|---|---|---|---:|---:|---|---|
| 1 | [`0x28123e1d…`](https://etherscan.io/tx/0x28123e1ddf514e15050b369d7a8679ebf175c280e13998167a9b82d2b6cad223) | [26604817](https://etherscan.io/block/26604817) | 0.000007446 | 0.010208173 | match | Payout equals the bid to the wei |
| 2 | [`0xf8dc2bd3…`](https://etherscan.io/tx/0xf8dc2bd38b4c2f037e9ffb406008627656e8ab40697779aba25c79bad6ba4f4b) | [26602733](https://etherscan.io/block/26602733) | 0.000005031 | 0.004249370 | match | Payout equals the bid to the wei |
| 3 | [`0xc0d0f285…`](https://etherscan.io/tx/0xc0d0f285c44d96804778827eb96be075465f9080042a752eca7ab609ff802dee) | [26612081](https://etherscan.io/block/26612081) | 0.000008688 | 0.009002212 | match | Payout equals the bid to the wei |
| 4 | [`0x5b97f937…`](https://etherscan.io/tx/0x5b97f9370fc4a442ab0f3b2d120918598ff00e67611c1e7b136e6a762472e552) | [26622241](https://etherscan.io/block/26622241) | 0.000176030 | 0.003588526 | match | Payout 4.3e-06 below the bid; the block's last transaction `0x3a85d7ab40…` sent the proposer exactly the rest |
| 5 | [`0x723f605c…`](https://etherscan.io/tx/0x723f605ce758a42646a7f6f2c966e2f4bd5b033f6584bc63e5cc527746d9a996) | [26580637](https://etherscan.io/block/26580637) | 0.000458929 | 0.035780132 | match | Payout equals the bid to the wei. Paid directly, not through the forwarder |
| 6 | [`0x75abdfe8…`](https://etherscan.io/tx/0x75abdfe8f1c77ee9e5b79e6755fb244be38b9f7d5507109a3ab18a203d95c9ec) | [26610039](https://etherscan.io/block/26610039) | 0.000000018 | 0.005001591 | match | Payout equals the bid to the wei |
| 7 | [`0xc1d6298b…`](https://etherscan.io/tx/0xc1d6298b817b66accbaf5f5a565a4841d06a88c85969550e063855c0be821e9b) | [26610575](https://etherscan.io/block/26610575) | 0.000002049 | 0.006883910 | match | Payout equals the bid to the wei |
| 8 | [`0x75d0ff31…`](https://etherscan.io/tx/0x75d0ff31077a8c333383be935e7d4f7e3d82458b8cc0dabb15cf7aed8d817605) | [26609750](https://etherscan.io/block/26609750) | 0.000000854 | 0.007349427 | match | Payout 9.6e-05 below the bid; the block's last transaction `0x1e0001c5a7…` sent the proposer exactly the rest |
| 9 | [`0x56a0eee3…`](https://etherscan.io/tx/0x56a0eee3a08b2d9bb4398a487816bbc205e5d20ceeb48f10cf5024870486f3a5) | [26605153](https://etherscan.io/block/26605153) | 0.000000896 | 0.004816400 | match | Payout equals the bid to the wei |
| 10 | [`0x50a176e0…`](https://etherscan.io/tx/0x50a176e0f6469d61c8dde60156c8d16aceb1427aa67ee89beb9d9a67834d06df) | [26585743](https://etherscan.io/block/26585743) | 0.000001959 | 0.008107310 | match | Payout equals the bid to the wei |
| 11 | [`0x1cc23dc3…`](https://etherscan.io/tx/0x1cc23dc312a1da87bf5690e4e7a8c8129bae529073dd3217f35dbdfd2c9521f4) | [26586328](https://etherscan.io/block/26586328) | 0.000006785 | 0.017603219 | match | Payout equals the bid to the wei |
| 12 | [`0xac6d74fb…`](https://etherscan.io/tx/0xac6d74fb3e31249b1ee9fc9af8e944ed737d0adf99293c81ad8f4811025903ff) | [26594057](https://etherscan.io/block/26594057) | 0.000009096 | 0.008528488 | match | Payout equals the bid to the wei |
| 13 | [`0x32cc944e…`](https://etherscan.io/tx/0x32cc944e63db072bb6d032f602a32b3816a1bcdcaeffbffecba18ac298dfbdfc) | [26592437](https://etherscan.io/block/26592437) | 0.000297984 | 0.035889183 | match | Payout 0.00087 below the bid; the block's last transaction `0x7f8dbc7d65…` sent the proposer exactly the rest. The payout came from `0x56913b32…`, not from the fee recipient |
| 14 | [`0x3f292fc0…`](https://etherscan.io/tx/0x3f292fc089bd2981e41f714c8c3b62cf42e4821fecb8ff151316d91fbb0d3f4b) | [26605580](https://etherscan.io/block/26605580) | 0.000015140 | 0.009221845 | match | Payout 0.00029 below the bid; the block's last transaction `0xa7c0ac4ce9…` sent the proposer exactly the rest |
| 15 | [`0xbc1528b7…`](https://etherscan.io/tx/0xbc1528b70be5fa564c24f71cac53e66cd11fa9a08fad25e5d5aee4774d5a33cc) | [26592044](https://etherscan.io/block/26592044) | 0.000004297 | 0.013854534 | match | Payout 2.3e-05 below the bid; the block's last transaction `0x13f1537c7b…` sent the proposer exactly the rest |
| 16 | [`0x3daf3f75…`](https://etherscan.io/tx/0x3daf3f75125651e91e2ddf757a44806955f9ac181bca727fdc0246a470d5c6c5) | [26577069](https://etherscan.io/block/26577069) | 0.000008504 | 0.007157257 | match | Payout 6.5e-06 below the bid; the block's last transaction `0xa6e3728c01…` sent the proposer exactly the rest |
| 17 | [`0x3924ab99…`](https://etherscan.io/tx/0x3924ab9980fbe2a0c61ddf13ee2f835eae9e2d1136f811fed3e82d2860741194) | [26623587](https://etherscan.io/block/26623587) | 0.000097653 | 0.025108933 | match | Payout equals the bid to the wei. Titan's relay lists another builder key than the other three relays (see below) |
| 18 | [`0x6985c85a…`](https://etherscan.io/tx/0x6985c85a80a88d7614b8990905140aef6f21502c6bd5e3ced20894cd16234d86) | [26576201](https://etherscan.io/block/26576201) | 0.000015653 | 0.053669197 | match | Payout 0.0014 below the bid; the block's last transaction `0xb86d6c96fd…` sent the proposer exactly the rest |
| 19 | [`0x46b3bd90…`](https://etherscan.io/tx/0x46b3bd90a9cb41b5205655c68d3b6c8f49fbe33a187790d0d1140173a38d89b8) | [26595076](https://etherscan.io/block/26595076) | 0.000016689 | 0.018752935 | match | Payout equals the bid to the wei |
| 20 | [`0x54fc425d…`](https://etherscan.io/tx/0x54fc425dce594dbb3f4d29e2fb5760a5987562d95b6d41a314bb833ca9693639) | [26602297](https://etherscan.io/block/26602297) | 0.000004097 | 0.020100460 | match | Payout equals the bid to the wei |
| L1 | [`0xabffa333…`](https://etherscan.io/tx/0xabffa3338b973a79c425a3505fd788dd60621c07d8566cfe9cd60c7db2713ab2) | [26575498](https://etherscan.io/block/26575498) | 7.078789271 | 5.449628689 | match | Payout equals the bid to the wei |
| L2 | [`0x8e0a5df3…`](https://etherscan.io/tx/0x8e0a5df39e445e08d3c15344c10d3bfc444e2954fb2c39f0dbfe4273dc9ff085) | [26575502](https://etherscan.io/block/26575502) | 5.588027735 | 2.493941503 | match | Payout 0.0018 below the bid; the block's last transaction `0x8ef936296f…` sent the proposer exactly the rest |
| L3 | [`0xe78b9444…`](https://etherscan.io/tx/0xe78b9444213f1ae735ba977944324766dc9d18029bf05f301e2b45b5f3e0054a) | [26622140](https://etherscan.io/block/26622140) | 3.507046343 | 3.436881277 | match | Payout equals the bid to the wei. Paid directly, not through the forwarder |
| L4 | [`0x26e561df…`](https://etherscan.io/tx/0x26e561dffbc3ba5b2d9b7aa4e19275085a5de968747ec564617342e4557b9319) | [26575492](https://etherscan.io/block/26575492) | 3.209897002 | 5.432788078 | match | Payout equals the bid to the wei |
| L5 | [`0xb2bc0fde…`](https://etherscan.io/tx/0xb2bc0fde6a7270d3b4375a007d2df819333dcc7d25a1806d1f3f93d32eb9abc1) | [26575502](https://etherscan.io/block/26575502) | 2.639503864 | 2.493941503 | match | Payout 0.0018 below the bid; the block's last transaction `0x8ef936296f…` sent the proposer exactly the rest |

## Why some payouts are below the bid

In 8 of the 24 blocks the builder's payout is smaller than the relay value. In all 8, one more transfer to the proposer closes the gap
to the wei, and it always sits in the last transaction of the block, not in one from the builder.

I opened one of them, `0x8ef936296fa8eeccd7229ff17db01452910d5248e5de2d6433a16bbccbbf6044` (block 26575502). It sends three equal amounts of
0.001769243: to the proposer, to an address Etherscan names "Titan Relay", and to "Titan Builder", although Eureka built the block.
That looks like a relay adding transactions to a finished block and sharing the proceeds. This is an inference from one
transaction; the other seven were only checked for the amount and the position.

It supports the report's statement that the relay value is the growth of the proposer's balance and not strictly the builder's
payment. Those eight gaps add up to 0.0045 ETH.

## Block revenue

Etherscan's block reward (priority fees after the burn) plus every ETH transfer to the fee recipient:

| Block | block reward | transfers to the fee recipient | sum | `block_revenue_eth` |
|---|---:|---:|---:|---:|
| 26575498 | 7.510155167 | 8.555771312 | 16.065926479 | 16.065926479 |
| 26575502 | 7.511077680 | 9.432811196 | 16.943888876 | 16.943888876 |
| 26592437 | 0.010413060 | 0.045868414 | 0.056281474 | 0.056281474 |
| 26602733 | 0.004820946 | 0.000302174 | 0.005123121 | 0.005123121 |

- Etherscan's list for block 26575498 shows one transfer of 0.231400451 twice (`0x05558230ff83e0846500ff6d6fc68349ac4935a73f52ba29677cbeccf437196c`).
  Etherscan's transaction page shows it once and warns that some actions did not execute. The pipeline counts it once, which is right.
- WETH sent to the fee recipient by other transactions in these blocks was not looked for. The sums are exact without it.

## The two claims

**Block 26585663: confirmed.** The relay reports 1.214549108953608757. The builder (Quasar) paid 0.022844907666608757 in
`0x45b62c362612d743c0ddc4b8c708aa796ff85a05e278dce9d86e4545f850c9ee`. The other 1.191704201287 came in
`0xc7ded854eafe6b0d084f57fc467cc59ca287f2e70d743c03abec8b1259dbb43f`, sent by `0xe483fe4f…` through two contracts. The two add up to
the relay value to the wei. Etherscan names the proposer's address "Bitbank 2", an exchange, so this is probably an ordinary
transfer to the exchange that happened to fall in a block it proposed. Etherscan's own "MEV Reward" for the block is 0.0228, without the transfer.

**`0xb27ef30b…`: it does nothing else.** It has two swaps, WETH to XCN on Uniswap V2 and XCN to WETH on Uniswap V3, three token
transfers and no ETH transfer. The 0.2817 was paid purely as gas price: 1,385.74 gwei against a base fee of 0.07. The sender's
previous transaction, 176 blocks earlier, paid 0.25 gwei, and the account had few transactions before that. **A wrongly set gas
price is the likeliest reason**, but that is a guess. The recorded loss is right. The payment is 94% of that block's revenue (0.3000), and the
proposer received 0.2934.

## Also seen

- **One wallet and Eureka:** in blocks 26575498 and 26575502 Eureka sent `0xa18fd8b6…` exactly the gas cost of L1, L2 and L5,
  as the report says.
- **Builder key, block 26623587:** the sample has the key from Titan's relay (`0xae264306…`). Ultrasound, Aestus and bloXroute list
  `0xb26f9666…` for the same block hash and value. Both keys appear in other Titan blocks of the sample, so the split is not affected.
  Anything grouped by `builder_pubkey` would depend on which relay is read first.
- **Block 26592437:** besides the proposer's payout, the builder's address sent 0.009264 to an address Etherscan names as a Gemini deposit.
  The report counts such payments under "Other payments by builders"; I did not check whether this one is included.

## Not checked

- `gross_profit_eth` was taken as given. The five largest were checked in milestone 3; the random rows were not checked here.
- `passed_on_eth` and `passed_to`.
- Bids were read from one relay per block (Ultrasound, or bloXroute where it was the only one), and from all four listed ones for block 26623587.
- That a relay's block hash is the one on Etherscan.
