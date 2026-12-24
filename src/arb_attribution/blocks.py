"""Block-level accounting for milestone 4: what each block's builder received and paid (HANDOFF.md 5.4).

builder_revenue = priority fees of every transaction not sent by the fee recipient itself, plus direct ETH
transfers to the fee recipient (traces). A fee recipient's own transactions pay their priority fee back to
it, so they are left out.

proposer_payment comes from, in order (column payment_source):
  relay    the value of the delivered payload with this block's hash; relays never disagree on it
  onchain  no relay record, but the block ends with an ETH payment by its fee recipient, or by a wallet that
           only makes proposer payments (a payer): that payment
  local    no relay record and no such payment, and the fee recipient never appears as a builder in a relay
           block: the validator built the block itself and keeps all of the revenue
  unknown  none of these; the split between builder and proposer is left empty

Builders pay proposers either directly or through ROUTER, a contract whose calldata names the recipient: one
selector byte, three bytes that vary, then the address. Payments to ROUTER for anyone else, and to ROUTER_MULTI, are
not proposer payments; they are reported as other_payments. A contract creation that carries exactly the relay
value is a proposer payment too (one builder pays from a constructor). Failed transactions pay nothing.
"""

from pathlib import Path

import duckdb
import polars as pl

ROUTER = "0xfeeeeee44046c3f61a8cc081e0918ef0de0a7ffc"
ROUTER_MULTI = "0xfeeeeeeaea9b3ce71ce8a252aaa11d2dc439cc69"


def router_recipient(calldata: str) -> str | None:
    """The address a call to ROUTER pays: the 20 bytes after the first four of the calldata."""
    return "0x" + calldata[10:50].lower() if len(calldata) >= 50 else None


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("set memory_limit='6GB'")
    con.execute("set preserve_insertion_order=false")
    return con


def router_calls(d: Path) -> Path:
    """Who each call to ROUTER pays (tx_hash, recipient). The scan takes a minute, so it is kept on disk."""
    out = d / "router_calls.parquet"
    if not out.exists():
        # file by file: the calldata of the whole window does not fit in memory
        pl.concat([
            pl.scan_parquet(f).filter(pl.col("to_address") == ROUTER).select(
                pl.col("transaction_hash").alias("tx_hash"), pl.col("input").str.slice(0, 50)
            ).collect()
            for f in sorted(d.glob("*__transactions__*.parquet"))
        ]).select(
            "tx_hash", pl.col("input").map_elements(router_recipient, return_dtype=pl.String).alias("recipient")
        ).write_parquet(out)
    return out


def frame(con: duckdb.DuckDBPyConnection, sql: str, d: Path) -> pl.DataFrame:
    """Query result as a Polars frame, by way of a Parquet file (pyarrow is not installed)."""
    tmp = d / "_blocks_query.parquet"
    try:
        con.execute(f"copy ({sql}) to '{tmp}' (format parquet)")
        return pl.read_parquet(tmp)
    finally:
        tmp.unlink(missing_ok=True)


def relay_blocks(con: duckdb.DuckDBPyConnection, d: Path) -> None:
    """Table relay: one row per delivered block hash. Fails if two relays give different values."""
    con.execute(f"""
        create table relay as
        select block_number, lower(block_hash) block_hash, any_value(value) relay_value_wei,
               any_value(lower(proposer_fee_recipient)) proposer_fee_recipient,
               min(builder_pubkey) builder_pubkey, any_value(slot) slot,
               list_sort(list(distinct relay)) relays,
               count(distinct value) n_values, count(distinct lower(proposer_fee_recipient)) n_recipients
        from read_parquet('{d}/relays/*.parquet') group by 1, 2
    """)
    bad = con.execute("select count(*) from relay where n_values > 1 or n_recipients > 1").fetchone()[0]
    if bad:
        raise ValueError(f"{bad} blocks where relays disagree on the value or the recipient")


def build_blocks(data_dir: str | Path = "data/full") -> tuple[pl.DataFrame, pl.DataFrame]:
    """(blocks, payments): one row per block, and one per ETH payment made by a builder or its payer."""
    d = Path(data_dir)
    con = connect()
    relay_blocks(con, d)
    con.execute(f"""
        create table b as
        select b.block_number, lower(b.block_hash) block_hash, lower(b.author) fee_recipient, b.extra_data,
               b.timestamp, r.* exclude (block_number, block_hash, n_values, n_recipients)
        from read_parquet('{d}/*__blocks__*.parquet') b
        left join relay r on r.block_number = b.block_number and r.block_hash = lower(b.block_hash)
    """)
    con.execute(f"""
        create table tx as
        select block_number, transaction_index::int tx_index, transaction_hash tx_hash, from_address f,
               to_address t, cast(value_string as hugeint) v,
               cast(gas_price - base_fee_per_gas as hugeint) * t.gas_used tip, success
        from read_parquet('{d}/*__transactions__*.parquet') t
        join (select block_number, base_fee_per_gas from read_parquet('{d}/*__blocks__*.parquet')) using (block_number)
    """)
    con.execute("create table last as select block_number, max(tx_index) last_index from tx group by 1")
    con.execute(f"create table routed as select * from read_parquet('{router_calls(d)}')")
    # payers: senders, other than the builder, of a ROUTER payment to the proposer in a relay block
    con.execute("""
        create table payer as
        select distinct tx.f from tx join routed using (tx_hash) join b using (block_number)
        where b.proposer_fee_recipient = routed.recipient and tx.v > 0 and tx.success
    """)
    con.execute(f"""
        create table pay as
        select tx.block_number, tx.tx_index, tx.tx_hash, tx.f payer, tx.t paid_to, tx.v value_wei,
               case when tx.t is null and tx.v = cast(b.relay_value_wei as hugeint) then b.proposer_fee_recipient
                    when tx.t = '{ROUTER}' then routed.recipient when tx.t <> '{ROUTER_MULTI}' then tx.t end recipient,
               tx.tx_index = last.last_index is_last,
               tx.f = b.fee_recipient or tx.f not in (select fee_recipient from b) ends_block
        from tx join b using (block_number) join last using (block_number) left join routed using (tx_hash)
        where tx.v > 0 and tx.success and (tx.f = b.fee_recipient or tx.f in (select f from payer))
    """)
    con.execute("create table builder as select distinct fee_recipient from b where relay_value_wei is not null "
                "and fee_recipient <> proposer_fee_recipient")
    blocks = frame(con, f"""
        with rev as (
          select block_number, count(*) n_txs, sum(tip) filter (f <> fee_recipient) tips
          from tx join b using (block_number) group by 1
        ), direct as (
          select block_number, sum(cast(value_wei as hugeint)) wei from read_parquet('{d}/coinbase/*.parquet') group by 1
        ), p as (
          select pay.block_number,
                 sum(value_wei) filter (recipient = proposer_fee_recipient) to_proposer,
                 max(value_wei) filter (is_last and ends_block) at_end,
                 max(recipient) filter (is_last and ends_block) at_end_to,
                 sum(value_wei) total
          from pay join b using (block_number) group by 1
        )
        select b.* exclude (relay_value_wei), b.relay_value_wei::varchar relay_value_wei, coalesce(n_txs, 0) n_txs, coalesce(tips, 0)::varchar tips_wei,
               coalesce(direct.wei, 0)::varchar direct_wei, p.to_proposer::varchar onchain_to_proposer_wei,
               p.at_end::varchar at_end_wei, p.at_end_to, p.total::varchar payments_wei,
               b.fee_recipient in (select fee_recipient from builder) known_builder
        from b left join rev using (block_number) left join direct using (block_number) left join p using (block_number)
        order by block_number
    """, d).sort("block_number")
    payments = frame(con, """
        select pay.* exclude (value_wei, ends_block), value_wei::varchar value_wei, b.fee_recipient,
               coalesce(pay.recipient = b.proposer_fee_recipient, false) to_proposer
        from pay join b using (block_number) order by block_number, tx_index
    """, d).sort("block_number", "tx_index")
    wei = pl.Int128
    blocks = blocks.with_columns(
        pl.col("relay_value_wei", "tips_wei", "direct_wei", "onchain_to_proposer_wei", "at_end_wei", "payments_wei").cast(wei)
    ).with_columns(
        (pl.col("tips_wei") + pl.col("direct_wei")).alias("revenue_wei"),
        pl.when(pl.col("relay_value_wei").is_not_null()).then(pl.lit("relay"))
        .when(pl.col("at_end_wei").is_not_null()).then(pl.lit("onchain"))
        .when(~pl.col("known_builder")).then(pl.lit("local"))
        .otherwise(pl.lit("unknown")).alias("payment_source"),
    ).with_columns(
        pl.when(pl.col("payment_source") == "relay").then("relay_value_wei")
        .when(pl.col("payment_source") == "onchain").then("at_end_wei")
        .when(pl.col("payment_source") == "local").then("revenue_wei").alias("proposer_wei")
    ).with_columns((pl.col("revenue_wei") - pl.col("proposer_wei")).alias("builder_margin_wei"))
    return blocks, payments.with_columns(pl.col("value_wei").cast(wei))
