# Milestone 3: independent check on Etherscan

Date: 2026-12-23. All five groups in the brief were checked: 73 sampled transactions and the 8 sandwich
opening halves. `milestone_3_verification.md` was not read.

## Result

- **`atomic_arb` label: 45 of 45 rows checked are correct.** Only the 20 `random_positive` rows are a random
  sample: 20 of 20, which puts the true share above about 83% (95% confidence interval).
- **Facts: no mismatches** in block, position, sender, contract, priority fee or ETH paid to the builder.
- **Gross profit: 1 mismatch**, `0x807046ec` (too low by 0.000064 ETH).
- **Paths: 14 of 45 rows list a wrong or incomplete path**, 2 of them in the random sample. 11 of the 14 are
  `relies_on_netting` rows. Apart from `0x807046ec`, profit is still right.
- **Sandwiches: 8 of 8 pairs confirmed.**
- **Near misses: 10 of 20 look like real arbitrages** that were rejected because one leg used a pool the
  pipeline does not cover; 8 were rightly rejected and 2 are unclear. The README (now `docs/method_notes.md`) says this label can include
  such cases, so this is missed coverage, not a coding error. Together they made about 0.001 ETH.
  Their `gross_profit` values are not real profits (for example 0.0066 recorded, 0.000025 actual).

## How it was checked

Values were read from the public transaction pages: overview, internal transactions and event logs (exact
amounts and V4 pool ids). Gross profit was recomputed from pool flows. The first session was stopped by
Etherscan's bot check in the app's built-in browser; the rest was read in Linus's own Chromium, where no
check appeared.

Not checked:

- `fee_recipient` on the 28 sampled transactions that sent it no ETH: transaction pages do not show it.
- Sandwich openings for `atomic_arb` rows outside `largest` (the brief asks for that only on `largest`).
- The victim trades between the sandwich halves.
- `largest_near_miss` (5 rows): not in the brief.

"Match" means facts, swaps, profit and label all agree. "Mismatch (path)" means the label is correct but the
listed path is not.

## Largest (5)

| tx | result | gross | note |
|---|---|---|---|
| [0xabffa333](https://etherscan.io/tx/0xabffa3338b973a79c425a3505fd788dd60621c07d8566cfe9cd60c7db2713ab2) | match | 8.32799 WETH | 8 swaps as listed; remainder to `0xa0f4af03…`, which calls the bot contract itself |
| [0x8e0a5df3](https://etherscan.io/tx/0x8e0a5df39e445e08d3c15344c10d3bfc444e2954fb2c39f0dbfe4273dc9ff085) | mismatch (path) | 6.00861 WETH | path omits the USDC/USDT swap in `0x2d90ebff…`; starts `WETH, WETH` |
| [0xe78b9444](https://etherscan.io/tx/0xe78b9444213f1ae735ba977944324766dc9d18029bf05f301e2b45b5f3e0054a) | mismatch (path) | 3.52152 WETH | two cycles joined into one path; swap 3 paid out USDT, path says USDC |
| [0x26e561df](https://etherscan.io/tx/0x26e561dffbc3ba5b2d9b7aa4e19275085a5de968747ec564617342e4557b9319) | match | 3.30917 WETH | 4 earlier transactions from this sender, all separate profitable cycles, none the opposite trade; remainder to `0x80b4fee8…`, which calls the bot contract itself |
| [0x46decf7f](https://etherscan.io/tx/0x46decf7fa20c983ff5b5b2ae6de54bd1183e92e18678dff66b2415aa2a0a18b3) | match | 3.17175 WETH | remainder to `0x444a29c9…`, which earlier sent ETH to this sender |

No earlier transaction in any of the five blocks, from the same sender or to the same contract, made the
opposite trade in the same pool.

## Sandwich closes (8 pairs)

Each opening half has the same sender and contract, and trades the same pools in the opposite direction.
Amounts are WETH, before gas and builder payments.

| closing tx | opening tx | result | positions | opening loss | closing gain | net |
|---|---|---|---|---|---|---|
| [0xc1f606cc](https://etherscan.io/tx/0xc1f606cc3d87d10e7f476c8d52c1f86eb5743083e529d5cc85399390b5941017) | [0x5f95e9fa](https://etherscan.io/tx/0x5f95e9fa1666bace83f9c5a64940b2b206443b98f1217aa6749e1caabd982203) | match | 223, 225 | 67.181988 | 67.186039 | 0.00405 |
| [0xe8ce8025](https://etherscan.io/tx/0xe8ce8025ced979dc482fa3fda0d7a9c2affc72dbb7941a483834ce448df27411) | [0xc1e160b7](https://etherscan.io/tx/0xc1e160b7a0939a73d0a22ed3e7aaf3b92fc55be797f371c8007c057a3d0987d4) | match | 210, 213 | 60.797542 | 60.797948 | 0.000406 |
| [0x6c5bea69](https://etherscan.io/tx/0x6c5bea6926d839c8d6b4aa2a515ccfc8d87e49d61be841bb96a49b5cf3ae0b30) | [0x26c8b3cc](https://etherscan.io/tx/0x26c8b3ccaf37cb81339f74d5ffa351d3198353e93c1f3ce3baa2a20c65bdcc74) | match | 4, 6 | 24.995411 | 24.995786 | 0.000375 |
| [0x37e093ae](https://etherscan.io/tx/0x37e093aea0a69c51489325b9237014833ac1ebba522e00e8e1ac28d5f4b42af9) | [0x6aa4101b](https://etherscan.io/tx/0x6aa4101bdee46e012af6b54f7454fff9ae4fded2b58aec966a88862416f70967) | match | 193, 195 | 3.8926609 | 3.892705 | 4.42e-05 |
| [0x5dfbb123](https://etherscan.io/tx/0x5dfbb1238f43dd59efc0f332e870762b4df96788b385908074ff58882f4fe683) | [0x180f321f](https://etherscan.io/tx/0x180f321fd2bba644a9484a319f923762147c2f0901c0b7077396216ff7f29c16) | match | 216, 218 | 0.0011898044 | 0.0012375049 | 4.77e-05 |
| [0xfc7174f0](https://etherscan.io/tx/0xfc7174f06089981b355bfa909dab9aa8422ad912725421cba5a1363605fe2a0d) | [0x6c622c14](https://etherscan.io/tx/0x6c622c1494a9b20101920f7c3e0b3890685410f002ff447b1946f99f61b86e13) | match | 153, 155 | 0.13283939 | 0.13367645 | 0.000837 |
| [0x06768f5e](https://etherscan.io/tx/0x06768f5e4e25cf0e95d775d7936b5e47b2487b69a5b6c6c8cedd2598c7080051) | [0xc35f41f0](https://etherscan.io/tx/0xc35f41f0a3303f8bd3e15adab0b3ce3566f241370908db1f3d4e356aaf08afa6) | match | 49, 51 | 0.22558325 | 0.22565237 | 6.91e-05 |
| [0x94b63191](https://etherscan.io/tx/0x94b631911274f257aa0ea81314056d28b683a343668092ea06670573831ccf84) | [0x4499eefb](https://etherscan.io/tx/0x4499eefb45c68f708c1e2f861a290b282216084ca82bf6746bda4eb17f8a8a08) | match | 61, 63 | 0.0030469404 | 0.0032045106 | 0.000158 |

## Random positives (20)

| tx | result | gross | note |
|---|---|---|---|
| [0x82334df3](https://etherscan.io/tx/0x82334df3952353a4d2e035989f7b1f7b61dbb0f1d5fc73a60f0b54e8b2380b8c) | match | 1.88141e-05 WETH | 0.0000017 ETH of the profit went to unidentified `0xfde6c74f…` |
| [0x942f85bd](https://etherscan.io/tx/0x942f85bd65e70577ebd079d74df7518642553b19dc0ba420863d2355927ef527) | match | 0.00154505 WETH |  |
| [0xc5541fd8](https://etherscan.io/tx/0xc5541fd80e74d50dceebb01b27e5adedf9c8d5e5757de99e3bcaa5a16335c47c) | match | 0.000279321 WETH |  |
| [0x20204300](https://etherscan.io/tx/0x202043003940fd012ee5fe0770fcb39bacbb76c309a2e9e54b14bab045611a03) | match | 2.47879e-05 WETH |  |
| [0x0ab338f2](https://etherscan.io/tx/0x0ab338f2afd2260bd76f645b348815d0c46b8ae585e8fec8a35678acd30116e4) | match | 2.03085e-05 WETH | XenBurner takes a transfer tax; profit unaffected |
| [0xa8f09307](https://etherscan.io/tx/0xa8f0930778ca1e73d327aa61c59ce6a605a1e12a2754c8ca2c12d9e86389079b) | match | 4.3967e-05 WETH |  |
| [0x6118c6e5](https://etherscan.io/tx/0x6118c6e539847412de051b74d529b6f38f7a98909e569da9377f1d46a4bbf4bf) | match | 1.35877 USDT |  |
| [0x06bae885](https://etherscan.io/tx/0x06bae8852a04cdbe561fbf3e5d74b869dc256480d14d45723e5e789a0824bfa4) | mismatch (path) | 0.000125683 WETH | path symbols wrong: actual cycle is WETH-GROVE-USDC-WETH, listed USDC-GROVE-WETH-GROVE |
| [0x23d557ec](https://etherscan.io/tx/0x23d557ecb187050307d3d96273f19b84c11cd27a11857442ff721bc34e4921ba) | match | 4.5832e-05 WETH | 0.0000006 ETH of the profit went to unidentified `0xfde6c74f…` |
| [0x064ab995](https://etherscan.io/tx/0x064ab995fe581803f3bb359e02499cc94b384aabc8053ad40331b6af9dd78b70) | match | 0.00276902 WETH |  |
| [0xb52044ba](https://etherscan.io/tx/0xb52044baff6dd65de196b22df78c060b260fc55fb62593705771dd1da616ab13) | match | 0.000212637 WETH |  |
| [0x6bc36edf](https://etherscan.io/tx/0x6bc36edf317e1bdfcd1f5a89ce551035a1f057f5192bf5e65f3a471e6cfcda07) | match | 3.17503e-05 WETH |  |
| [0xccbea1ae](https://etherscan.io/tx/0xccbea1aeeae72057b7cc9f8d0a44c621640efdce93a7d9af3539bb81b4cdea19) | match | 0.000298372 WETH |  |
| [0x5b240856](https://etherscan.io/tx/0x5b2408564423c733c7cafa11426e6e965ef6d3695a61085e55bc7d1f87b4cff5) | match | 0.000401997 WETH |  |
| [0xbf2edbd7](https://etherscan.io/tx/0xbf2edbd727c6445be85ad375ac869dff6be50602dbfc23bb0e3ff221fa4da14e) | match | 0.00023078 WETH |  |
| [0xcfda49fe](https://etherscan.io/tx/0xcfda49fefb54f1358e96ae73a9d4ffda9ccbdaefbc9cbce1cadde13eed7e5219) | match | 2.85729e-05 WETH |  |
| [0x9a6f9d81](https://etherscan.io/tx/0x9a6f9d81940a9ed2ffa3cca6bfcad3db84b024857794321b83a5d6b279f26dfe) | match | 9.93028e-05 WETH |  |
| [0x2baf0792](https://etherscan.io/tx/0x2baf0792a889ca40da12b2fa93ee53e0a290ea2ef946df0ad511c475523c3cab) | match | 5.09763e-05 WETH |  |
| [0x7b6cbe66](https://etherscan.io/tx/0x7b6cbe66f93e2509bb7565934691878ff801545979497af5ccaa469940eee679) | match | 4.70114e-05 WETH |  |
| [0x7342ca55](https://etherscan.io/tx/0x7342ca55ff3178e0e25fa5eb4edf838adf6b4bb173d90e614372621e49259dc6) | mismatch (path) | 0.000410069 WETH | path symbols wrong: actual cycle is WETH-USDT-USDC-WETH, listed USDT-WETH-USDC-WETH |

## Random near misses (20)

"Mismatch" here means the transaction looks like a real arbitrage although it was rejected.

| tx | pipeline label | result | note |
|---|---|---|---|
| [0x77031758](https://etherscan.io/tx/0x770317584a970405cd5dac134430c51da78bfdccc341ba20a9b76fcde61f07e7) | cycle_other_token_loss | match | real trade: 3.263 WETH for 4,709 USDC |
| [0xde65c867](https://etherscan.io/tx/0xde65c867b1c49f9084a3f212f67fa99f4541d7b89c8f71a01b0491d57134a3ae) | cycle_other_token_loss | mismatch | arbitrage, 0.000026 ETH; HEX leg in uncovered pool `0x975435d6…` |
| [0x1a3fce53](https://etherscan.io/tx/0x1a3fce535e4d682d4ca8f5803aa9661239155d7783972355e90ea33730be560a) | cycle_other_token_loss | mismatch | arbitrage, 0.000025 ETH; legs in `0x2023f4db…` and `0x3d4d081d…` |
| [0x342786b3](https://etherscan.io/tx/0x342786b3c6d63daac608b560dd3913fef7c7556296cc9eba446d8c37eb5dc7c3) | cycle_other_token_loss | mismatch | arbitrage, 0.000033 ETH; Mog leg in uncovered pool `0xc3746357…` |
| [0x542bf563](https://etherscan.io/tx/0x542bf5639badccf4378af375391561b14da42b7efa0c5dd8e9813bf5f4d18bd6) | cycle_other_token_loss | mismatch | arbitrage, 0.000028 ETH; FUN leg on Uniswap V1 |
| [0x503ef6d4](https://etherscan.io/tx/0x503ef6d42962c6f2cabfcc9a2b2fcabe60c976d1e4124587a02bda1b05c271e2) | cycle_other_token_loss | match | real trade: 0.341 WETH for 490 USDT |
| [0xbeb2823d](https://etherscan.io/tx/0xbeb2823d7cbe65fab8e679e357955c9703646049e20e29320643523049896424) | cycle_other_token_loss | mismatch | arbitrage, 0.000185 ETH; leg on Ekubo |
| [0x8e4972e4](https://etherscan.io/tx/0x8e4972e4829ff79d629498e453bffc24688412bddcd3c0653ecb47c69d60682b) | cycle_other_token_loss | unclear | gained 0.000085 WETH but used 0.00017 AAVE of its own (about 0.00001 ETH); probably an arbitrage |
| [0x37309201](https://etherscan.io/tx/0x373092019dfac24bc3fd97318c2b638e01e08e292a6711ba5d593912afdb530d) | cycle_other_token_loss | mismatch | arbitrage, 0.000088 ETH; DAI leg in uncovered pool `0x75116bd1…` |
| [0x4632abaf](https://etherscan.io/tx/0x4632abaf007059566b43692c258c9c737e958293e1dd60e21bd555727ea7a023) | cycle_other_token_loss | match | real trade: 0.661 WETH for 1,000 USDT |
| [0x8e66d34f](https://etherscan.io/tx/0x8e66d34f2bbd3d86a55d4d132f573290eadddedacd1421cc58d3db7ac8e4c270) | cycle_other_token_loss | match | gained 0.000061 WETH but lost 0.116 USDT (about 0.000079 ETH): a net loss |
| [0xb0b0579c](https://etherscan.io/tx/0xb0b0579c58eeab55baef1dfbf8d5ae3b54fa6449f4c8adb669ca86aeb1fb733c) | cycle_loss | match | CoW Protocol settlement |
| [0x5aa8f741](https://etherscan.io/tx/0x5aa8f741dbc27de15cd99d3be8708a4325b664f4342630243b839e0c4a3cb03d) | cycle_loss | match | sender lost 15.1 NEUY |
| [0x51453509](https://etherscan.io/tx/0x5145350980c0e66edb85d917db49e48b43d959464d3e142aa47de4da211cdeb1) | cycle_other_token_loss | mismatch | arbitrage, 0.000228 ETH; leg in `0x728fd0a9…` |
| [0xbfed1896](https://etherscan.io/tx/0xbfed1896f116a771cfdb2e6a15708e26dfde3d58b384bf5782b6ea6545c9014d) | cycle_profit_elsewhere | unclear | a closed 0.000041 WETH cycle beside a separate 5.447 WETH for 7,624 USDC trade in `0x1445f32d…` |
| [0x557c20df](https://etherscan.io/tx/0x557c20df6fc53eafdd91844db00a4c915f3eb8a58c6495233de4cab5526dc2ba) | cycle_other_token_loss | mismatch | arbitrage, 0.000023 ETH; legs in `0x2023f4db…` and `0x3d4d081d…` |
| [0xecc0a638](https://etherscan.io/tx/0xecc0a638e49aef35cc8763f9c060f7457e99a9ba0f191edf5b1b2dc78c7b4a6c) | cycle_other_token_loss | mismatch | arbitrage, 0.000326 ETH; legs through Sky/sUSDS and `0xacdb27b2…` (one sUSDS amount could not be read) |
| [0x371beca9](https://etherscan.io/tx/0x371beca98fa83cf7ce90df34470e8e684e2448011ba353d2fad08a9ac2467e74) | cycle_other_token_loss | mismatch | arbitrage, 0.000033 ETH; leg in `0x728fd0a9…` |
| [0xfbac7fbf](https://etherscan.io/tx/0xfbac7fbfbbecff6612bfeaa5ea11242e17dd570968dfaa550f1c2ac62fd01cad) | cycle_other_token_loss | match | real trade: 0.0359 WETH for 492.5 CELL |
| [0xff0edfe0](https://etherscan.io/tx/0xff0edfe02f12bf827d082f38cea37b5c744485367368c518c6861d6ab77a545f) | cycle_other_token_loss | match | liquidity withdrawal and Aave repayment |

## Third party (10)

| tx | result | gross | note |
|---|---|---|---|
| [0x3c4f76d0](https://etherscan.io/tx/0x3c4f76d0bba90dd9340b9be58392e42f49624110c029d9ca94756434f895a2e9) | match | 5.91368e-05 WETH |  |
| [0x7dac1427](https://etherscan.io/tx/0x7dac1427a355013c83f1219aa1dab3935875c2924e34ffea879f3a9e3ed21984) | match | 1.21277 USDC | profit credited as V4 claim tokens to `0x82ccba35…` |
| [0xd39ee091](https://etherscan.io/tx/0xd39ee091a1b4eeff394ed97303c944d4ed405d30c50bfe04a37a95bb2d1f4cba) | match | 0.00349898 WETH | profit split between three addresses and the builder; nobody lost |
| [0xf8315a16](https://etherscan.io/tx/0xf8315a16a4dcc4e0775a991e05401641b2ee29ae29de3294767cb9ba24230225) | match | 2.70985e-05 WETH | recipient is the contract that funded the swaps |
| [0x8f5a16ce](https://etherscan.io/tx/0x8f5a16cea06ba4dbfc8b4c25cfcf62578631b68dcabafa8aaf3635fb5802de5d) | match | 0.716941 USDC | profit matches swap amounts; claim-token recipient not opened |
| [0x683ab0b9](https://etherscan.io/tx/0x683ab0b997c80addfd111ab544d6aec1b941a9b011518a31d6e04509fbf8e095) | match | 0.000172976 WETH |  |
| [0x1698a043](https://etherscan.io/tx/0x1698a043c282f9610ab04cffa14ad3bff32a817d1cc8796309dfd1be3d4c9def) | match | 1.37169e-05 WETH |  |
| [0xfc2225bb](https://etherscan.io/tx/0xfc2225bbe1242a98b0ea0c9846c810a96bfd8e673c8195bbba97ed897b885348) | match | 0.115049 USDC | profit credited as V4 claim tokens to `0x82ccba35…` |
| [0xa3ac103a](https://etherscan.io/tx/0xa3ac103a6810375d12a7b150e33e06466961591e00516466cb1f84f8fc5bff97) | match | 0.109487 USDC | profit matches swap amounts; claim-token recipient not opened |
| [0xaba19303](https://etherscan.io/tx/0xaba19303e60f908536f1c60a256090aa7c5043a387d04fd66a077b4f2c656770) | match | 3.18699e-05 WETH |  |

## Relies on netting (11, including one from `largest`)

| tx | result | gross | note |
|---|---|---|---|
| [0x8e0a5df3](https://etherscan.io/tx/0x8e0a5df39e445e08d3c15344c10d3bfc444e2954fb2c39f0dbfe4273dc9ff085) | mismatch (path) | 6.00861 WETH | path omits the USDC/USDT swap in `0x2d90ebff…`; starts `WETH, WETH` |
| [0xa8388ab9](https://etherscan.io/tx/0xa8388ab9884cb880563c1fd1fcc8dfb171eeae07badfe31410a0ea58cee41942) | mismatch (path) | 0.0310528 WETH | path omits two swaps in `0x04c85779…`, and its symbols do not follow the swaps |
| [0x133939f9](https://etherscan.io/tx/0x133939f9e1b3342e9f04429ca4855f3fae27e7c2d86ed673bf38ab09967fa5cd) | mismatch (path) | 0.00694903 WETH | path omits several legs (Curve, Ring, others) and does not close; one contract traded every leg, no user involved |
| [0x807046ec](https://etherscan.io/tx/0x807046eccf2914d4b999f2f0f427239173eca6bf5914992204a3ffd50a850e79) | mismatch (path, gross) | 0.00037676 WETH | path omits a token redemption leg; **gross too low**: pools paid 0.000441, row says 0.000377 (the 0.000064 sent to `0x6d613781…` is missing) |
| [0x191eb285](https://etherscan.io/tx/0x191eb2853bd763a64fa9de236a66feba3a43255416c5017503706a4bb5ccca53) | mismatch (path) | 0.000211812 WETH | path omits the parallel COTI/WBEAM swap in `0x85bc5e92…` |
| [0x2aa14aa2](https://etherscan.io/tx/0x2aa14aa2edf9fa4ace9eaa4d7d4e9fe811e3668316d1baf0351e0a4307e875bf) | mismatch (path) | 0.000129868 WETH | path omits Balancer and Uniswap V1 legs |
| [0x225fe7b4](https://etherscan.io/tx/0x225fe7b4970bf030c1d618f4b1fc860ea1c6378f3cf780d36e5b4e8b3ba1cd49) | mismatch (path) | 0.116281 USDC | path omits the DFX leg |
| [0x588ff0f0](https://etherscan.io/tx/0x588ff0f0ec7f3e1191b0b7f0a68e059daa799c18b45d094a5a860390ca4e4872) | mismatch (path) | 5.65119e-05 WETH | path omits the Ekubo leg |
| [0xd22d9705](https://etherscan.io/tx/0xd22d9705f102413e0d6f515553ae160a3873de74335e83d8ff5b4c588c0e3c96) | mismatch (path) | 4.68061e-05 WETH | path omits the Bancor legs |
| [0x2e7b67c5](https://etherscan.io/tx/0x2e7b67c58f0208bb75b6218f3d70bda5eb7308b7cb6662a37a5559c9731a8f20) | mismatch (path) | 4.47562e-05 WETH | path omits the swap in `0xdcf7612f…` |
| [0x8100be2b](https://etherscan.io/tx/0x8100be2b502fb13e7734c2356904db9c8b9a9c7ece95a3ea2b109cfd22da66b7) | mismatch (path) | 3.57081e-05 WETH | path omits the PowerIndex leg |
