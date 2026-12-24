"""Searcher / builder / proposer accounting (HANDOFF.md section 5.4). Block level: see blocks.py.

For each atomic arb, in ETH:
  gross          = pool flow in the start token (milestone 3), before any payment
  paid_to_builder = priority fee + direct ETH and WETH to the fee recipient, whoever in the transaction sent it
  base_fee       = burned
  searcher_net   = gross - paid_to_builder - base_fee; can be negative
  proposer_share = paid_to_builder x proposer payment / builder revenue of the block
  builder_share  = paid_to_builder - proposer_share; negative where the builder subsidised the block
so searcher_net + builder_share + proposer_share + base_fee = gross. The division of paid_to_builder between
builder and proposer is an ALLOCATION: a block has one bid, and nothing on-chain says which transaction paid
for it.

"Searcher" is everybody on the trader's side. passed_on is the part of the gross profit that left the sender
and the called contract for another address (for example a vault), kept apart so it can be reported.
"""

from pathlib import Path

import duckdb
import polars as pl

from arb_attribution.pools import V4_POOL_MANAGER


def tx_costs(data_dir: str | Path, tx_hashes: list[str]) -> pl.DataFrame:
    """Per transaction: gas_used, effective gas_price, base_fee_per_gas, and in ETH:
    base_fee_eth (burned), priority_fee_eth (to the fee recipient) and coinbase_eth (direct ETH
    transfers to the fee recipient, from traces). gas_price in the cryo data is the effective gas
    price (checked against receipts)."""
    d = Path(data_dir)
    tmp = d / "_cost_txs.parquet"
    pl.DataFrame({"tx_hash": tx_hashes}).write_parquet(tmp)
    try:
        duckdb.sql(f"""
            copy (
            with t as (
              select t.transaction_hash tx_hash, t.block_number, t.gas_used, t.gas_price,
                     b.base_fee_per_gas
              from read_parquet('{d}/*__transactions__*.parquet') t
              join read_parquet('{tmp}') q on q.tx_hash = t.transaction_hash
              join read_parquet('{d}/*__blocks__*.parquet') b on b.block_number = t.block_number
            ),
            cb as (
              select transaction_hash tx_hash, sum(cast(value_wei as hugeint)) wei
              from read_parquet('{d}/coinbase/*.parquet')
              where transaction_hash in (select tx_hash from read_parquet('{tmp}'))
              group by 1
            )
            select t.tx_hash, t.gas_used, t.gas_price, t.base_fee_per_gas,
                   cast(t.base_fee_per_gas as double) * t.gas_used / 1e18 base_fee_eth,
                   cast(t.gas_price - t.base_fee_per_gas as double) * t.gas_used / 1e18
                     priority_fee_eth,
                   coalesce(cast(cb.wei as double), 0) / 1e18 coinbase_eth
            from t left join cb using (tx_hash)
            ) to '{d}/_costs.parquet' (format parquet)
        """)
        return pl.read_parquet(d / "_costs.parquet")
    finally:
        tmp.unlink(missing_ok=True)
        (d / "_costs.parquet").unlink(missing_ok=True)


def paid_by_others(data_dir: str | Path, arbs: pl.DataFrame) -> pl.DataFrame:
    """ETH that reached the fee recipient from an address in the transaction other than its sender, the
    called contract or the V4 PoolManager (which pays out of the executor's credit)."""
    pay = pl.concat([pl.read_parquet(f) for f in sorted(Path(data_dir).glob("coinbase/*.parquet"))])
    return (
        pay.select(pl.col("transaction_hash").alias("tx_hash"), "from_address", pl.col("value_wei").cast(pl.Float64))
        .join(arbs.select("tx_hash", "tx_from", "tx_to"), on="tx_hash")
        .filter(~pl.col("from_address").is_in([V4_POOL_MANAGER]) & (pl.col("from_address") != pl.col("tx_from"))
                & (pl.col("from_address") != pl.col("tx_to").fill_null("")))
        .group_by("tx_hash").agg((pl.col("value_wei").sum() / 1e18).alias("paid_by_others_eth"))
    )


def split_arbs(atomic: pl.DataFrame, blocks: pl.DataFrame, data_dir: str | Path) -> pl.DataFrame:
    arb = atomic.filter(pl.col("classification") == "atomic_arb")
    eth = lambda c: pl.col(c).cast(pl.Float64) / 1e18
    start = lambda c: pl.col(c).cast(pl.Float64) * pl.col("price_start_wei") / 1e18
    b = blocks.select(
        pl.col("block_number").cast(pl.Int64), "payment_source", "relays", "builder_pubkey", "proposer_fee_recipient",
        eth("revenue_wei").alias("block_revenue_eth"), eth("proposer_wei").alias("block_proposer_eth"),
        eth("onchain_to_proposer_wei").alias("block_onchain_eth"), eth("relay_value_wei").alias("relay_value_eth"),
    )
    out = arb.join(b, on="block_number", how="left").join(paid_by_others(data_dir, arb), on="tx_hash", how="left")
    if out.height != arb.height or out["payment_source"].null_count():
        raise ValueError("every arb must match exactly one block")
    paid = pl.col("paid_to_builder_eth")
    return out.with_columns(
        pl.col("paid_by_others_eth").fill_null(0),
        (pl.col("gross_profit_eth") - paid - pl.col("base_fee_eth")).alias("searcher_net_eth"),
        pl.when(paid == 0).then(0.0).otherwise(paid * pl.col("block_proposer_eth") / pl.col("block_revenue_eth"))
        .alias("proposer_share_eth"),
        start("passed_on_start").alias("passed_on_eth"),
    ).with_columns((paid - pl.col("proposer_share_eth")).alias("builder_share_eth"))
