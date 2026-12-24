# Brief: check milestone 4 on Etherscan and a relay explorer

For a separate session with a browser. Same rules as `reports/milestone_3_etherscan_brief.md`: only
read public pages, do not sign in, connect a wallet or submit anything, and stop if a page shows a check you
cannot pass normally.

The sample is `reports/milestone_4_sample.json`: 20 random atomic arbs and the 5 largest. The method is described in
`reports/milestone_4.md`. All amounts are in ETH.

For each row:

1. **Transaction** (`etherscan`): block, position, sender, called contract. `priority_fee_eth` is gas used x
   (gas price - base fee); `base_fee_eth` is the burned part; `coinbase_eth` is ETH sent inside the
   transaction to `fee_recipient`. `paid_to_builder_eth` is priority fee + direct ETH + WETH to that address.
2. **Block** (`etherscan_block`): the fee recipient, and the builder's payment to the proposer. It is usually near
   the end of the block and goes through `0xfeeeeee44046c3f61a8cc081e0918ef0de0a7ffc`, so look at where the ETH
   ends up. Compare with `relay_value_eth` and `block_onchain_eth`.
3. **Bid**: `relay_value_eth` and the builder on a relay's data page or a public MEV-Boost dashboard. The JSON of a relay is
   public too: `https://relay-analytics.ultrasound.money/relay/v1/data/bidtraces/proposer_payload_delivered?block_number=<n>`.
4. **Arithmetic**: `proposer_share_eth` = `paid_to_builder_eth` x `relay_value_eth` / `block_revenue_eth` (rows with
   `payment_source` = relay), and searcher + builder + proposer + base fee = gross.

`block_revenue_eth` cannot be read off Etherscan directly. For two or three blocks, compare it with the "block reward"
Etherscan shows for transaction fees plus the direct transfers you can see.

Also please look at two claims in the report: block 26585663, where the relay value (1.2145) should include a 1.1917 ETH
transfer to the proposer that did not come from the builder; and `0xb27ef30b9798d50437fb9dd73cf682f93848c1306412f9be97f13b7d0488b9bc`, which
paid the builder 0.28 ETH on an arb of 0.0001 ETH: what else does that transaction do?

Write the results to `reports/milestone_4_verification.md`: one row per transaction (match / mismatch / unclear, with a
note) and an overall result. Do not edit other files.
