"""Write reports/milestone_4.md and reports/milestone_4_sample.json. Run 04a, 04b and 04c first.

Numbers in the report are computed here; blocks and wallets that the text names are constants, checked by asserts.
"""

import json
from datetime import date
from pathlib import Path

import duckdb
import polars as pl

from arb_attribution.blocks import ROUTER_MULTI
from arb_attribution.pools import V4_POOL_MANAGER

D = Path("data/full")
b = pl.read_parquet(D / "block_split.parquet")
pay = pl.read_parquet(D / "builder_payments.parquet")
a = pl.read_parquet(D / "arb_split.parquet")
checks = json.loads((D / "block_checks.json").read_text())
ids = json.loads(Path("reports/milestone_4_sample_ids.json").read_text())
assert a.height == pl.read_parquet(D / "atomic.parquet").filter(pl.col("classification") == "atomic_arb").height, "rerun 04b"
PARTS = {"searcher_net_eth": "searcher (net)", "builder_share_eth": "builder", "proposer_share_eth": "proposer", "base_fee_eth": "base fee (burned)"}
WALLET = "0xa18fd8b6ff7091b15f9bc1c3876e6529a0f8e7aa"  # its gas is refunded by Eureka, see "Searchers"
BOBA = "0x3b64216ad1a58f61538b4fa1b27327675ab7ed67"
BOBA_TO = "0xbadc0de76438f9524d42c219b390636196bfbdfc"
BIG = 26587436  # one transaction paid most of this block
ODD = 26575516  # one unexplained transaction paid most of this block
BURST = [26575458, 26575492, 26575498, 26575502, 26575507]
g, paid = pl.col("gross_profit_eth"), pl.col("paid_to_builder_eth")


def eth(c: str) -> pl.Expr:
    return pl.col(c).cast(pl.Float64) / 1e18


def name(extra: str, addr: str) -> str:
    s = bytes.fromhex(extra[2:]).decode(errors="ignore")
    s = "".join(ch for ch in s if ch.isascii() and ch.isprintable() and ch != "|").strip()
    return f"{s} `{addr[:10]}…`"


def pct(d: pl.DataFrame) -> str:
    t = d["gross_profit_eth"].sum()
    return " | ".join(f"{100 * d[c].sum() / t:.1f}%" for c in PARTS)


gross = a["gross_profit_eth"].sum()
relay = b.filter(pl.col("payment_source") == "relay")
src = {r[0]: r[1:] for r in b.group_by("payment_source").agg(
    pl.len(), eth("revenue_wei").sum(), eth("proposer_wei").sum().alias("p"), (pl.col("builder_margin_wei") < 0).sum().alias("neg")).iter_rows()}
arb_src = dict(a.group_by("payment_source").len().iter_rows())
per_relay = pl.DataFrame({"relays": [x for r in b["relays"].drop_nulls().to_list() for x in r]}).group_by("relays").len().sort("len", descending=True)
on = relay.filter(pl.col("onchain_to_proposer_wei").is_not_null()).with_columns(
    ((pl.col("relay_value_wei") - pl.col("onchain_to_proposer_wei")).cast(pl.Float64) / 1e18).alias("gap"))
n_exact = on.filter(pl.col("gap") == 0).height
worst = on.sort("gap", descending=True).head(2)
assert worst["block_number"].to_list() == [26585663, 26604109], "the text below describes these blocks"
n_above, n_below = on.filter(pl.col("gap") > 0).height, on.filter(pl.col("gap") < 0).height
assert n_below == 0
fb_first = pl.read_parquet(D / "relays/flashbots.parquet")["block_number"].min()
fb_known = b.filter((pl.col("payment_source") == "onchain") & pl.col("known_builder"))
fb_before, fb_after = (fb_known.filter(c).height for c in (pl.col("block_number") < fb_first, pl.col("block_number") >= fb_first))
fb_only = b.filter(pl.col("relays") == ["flashbots"]).height / b.filter(pl.col("block_number") >= fb_first).height
fb_expected = fb_only * b.filter(pl.col("block_number") < fb_first).height
alt = a.select(paid * pl.coalesce("block_onchain_eth", "block_proposer_eth") / pl.col("block_revenue_eth")).to_series().fill_nan(0).sum()

payers = pay.filter(pl.col("payer") != pl.col("fee_recipient")).filter("to_proposer")["payer"].unique().to_list()
other = pay.filter(~pl.col("to_proposer") & (pl.col("payer") == pl.col("fee_recipient")) & ~pl.col("recipient").is_in(payers).fill_null(False))
other = other.join(relay.select("block_number"), on="block_number", how="semi").with_columns(eth("value_wei").alias("eth"))
is_loop = (pl.col("fee_recipient") == BOBA) & (pl.col("recipient") == BOBA_TO).fill_null(False)
other = other.filter(~is_loop)
through = pay.filter((pl.col("payer") == BOBA) & (pl.col("recipient") == BOBA_TO)).with_columns(eth("value_wei").alias("eth"))
through_relay = through.join(relay.select("block_number"), on="block_number", how="semi")
through_on = through.join(b.filter(pl.col("payment_source") == "onchain").select("block_number"), on="block_number", how="semi")
boba = b.filter(pl.col("fee_recipient") == BOBA)
boba_tips = dict(duckdb.sql(f"""select t.block_number, max(cast(t.gas_price - b.base_fee_per_gas as double) * t.gas_used) / 1e18
    from read_parquet('{D}/*__transactions__*.parquet') t join read_parquet('{D}/*__blocks__*.parquet') b on t.block_number = b.block_number
    where lower(b.author) = '{BOBA}' and t.gas_used = 21000 group by 1""").fetchall())
n_same = sum(abs(boba_tips.get(n, 0) - v) < 1e-4 * v for n, v in through.select("block_number", "eth").iter_rows())
boba_sent = duckdb.sql(f"select count(*) from read_parquet('{D}/*__transactions__*.parquet') where from_address = '{BOBA_TO}'").fetchone()[0]
other_block = other.group_by("block_number").agg(pl.col("eth").sum().alias("other")).with_columns(pl.col("block_number").cast(pl.Int64))
# never more than the builder kept of that block
kept = (pl.col("block_revenue_eth") - pl.col("block_proposer_eth")).clip(0)
refund = a.join(other_block, on="block_number").select(paid * pl.min_horizontal("other", kept) / pl.col("block_revenue_eth")).to_series().fill_nan(0).sum()
other_top = other.group_by("recipient").agg(pl.len(), pl.col("eth").sum(), pl.col("fee_recipient").n_unique().alias("nb")).sort("eth", descending=True).head(6)
other_rows = "\n".join(
    f"| {'several at once, through `' + ROUTER_MULTI[:10] + '…`' if r[0] is None else '`' + r[0] + '`'} | {r[1]:,} | {r[2]:.2f} | {r[3]} |" for r in other_top.iter_rows())

shares = a.filter(g > 0).with_columns([(pl.col(c) / g).alias(c) for c in PARTS])
q_rows = "\n".join("| " + PARTS[c] + " | " + " | ".join(f"{100 * shares[c].quantile(q):.1f}%" for q in (0.05, 0.25, 0.5, 0.75, 0.95)) + " |" for c in PARTS)
size_rows = "\n".join(
    f"| {lab} | {(d := a.filter((g > lo) & (g <= hi))).height:,} | {d['gross_profit_eth'].sum():.2f} | {pct(d)} | "
    f"{100 * (d['searcher_net_eth'] / d['gross_profit_eth']).median():.1f}% |"
    for lab, lo, hi in (("up to 0.0001", 0, 1e-4), ("0.0001 to 0.001", 1e-4, 1e-3), ("0.001 to 0.01", 1e-3, 1e-2), ("0.01 to 0.1", 1e-2, 0.1), ("0.1 to 1", 0.1, 1), ("over 1", 1, 1e9)))
top10 = a.sort("gross_profit_eth", descending=True)[10:]
own = a.filter(pl.col("tx_from") == WALLET)
no_own = a.filter(pl.col("tx_from") != WALLET)
own_name = own["fee_recipient"].unique().to_list()
assert len(own_name) == 1, "the text says one builder"
gas = dict(duckdb.sql(f"""select block_number, sum(cast(gas_price as hugeint) * gas_used)::varchar
    from read_parquet('{D}/*__transactions__*.parquet') where from_address = '{WALLET}' group by 1""").fetchall())
back = dict(pay.filter((pl.col("recipient") == WALLET) & (pl.col("payer") == own_name[0])).with_columns(pl.col("value_wei").cast(pl.Int128)).group_by("block_number").agg(pl.col("value_wei").sum()).iter_rows())
n_refund = sum(int(v) == back.get(n) for n, v in gas.items())
# every wallet whose gas the block's builder paid back exactly, in at least half of the blocks where it was active
sent_back = pay.filter((pl.col("payer") == pl.col("fee_recipient")) & pl.col("recipient").is_not_null()).with_columns(pl.col("value_wei").cast(pl.Int128))
sent_back = {(n, w): int(v) for n, w, v in sent_back.group_by("block_number", "recipient").agg(pl.col("value_wei").sum()).iter_rows()}
wallets = ",".join(f"'{w}'" for w in {w for _, w in sent_back})
tally = {}
for n, w, c in duckdb.sql(f"""select block_number, from_address, sum(cast(gas_price as hugeint) * gas_used)::varchar
        from read_parquet('{D}/*__transactions__*.parquet') where from_address in ({wallets}) group by 1, 2""").fetchall():
    t = tally.setdefault(w, [0, 0])
    t[0] += 1
    t[1] += sent_back.get((n, w)) == int(c)
refunded = [(w, *t) for w, t in tally.items() if t[1] and t[1] >= t[0] / 2]
assert [r[0] for r in refunded] == [WALLET], f"the text says it is the only one: {refunded}"
loyal = a.filter(pl.col("tx_from") != WALLET).group_by("tx_from", "fee_recipient").agg(pl.len(), g.sum().alias("g")).with_columns(
    pl.col("len").sum().over("tx_from").alias("n"), pl.col("g").sum().over("tx_from").alias("gs"))
loyal = loyal.filter((pl.col("n") >= 20) & (pl.col("gs") > 0.05) & (pl.col("len") >= 0.97 * pl.col("n")))
no_burst = a.filter(~pl.col("block_number").is_in(BURST))
extra = dict(b.group_by("fee_recipient").agg(pl.col("extra_data").mode().first()).iter_rows())
bm = relay.group_by("fee_recipient").agg(pl.len().alias("blocks"), eth("revenue_wei").sum().alias("rev"), eth("proposer_wei").sum().alias("prop"),
    (pl.col("builder_margin_wei").cast(pl.Float64) / pl.col("revenue_wei").cast(pl.Float64)).fill_nan(None).median().alias("med"))
big = b.filter(pl.col("block_number") == BIG).row(0, named=True)
big_rest = relay.filter((pl.col("fee_recipient") == big["fee_recipient"]) & (pl.col("block_number") != BIG))
big_margin = 1 - big_rest["proposer_wei"].cast(pl.Float64).sum() / big_rest["revenue_wei"].cast(pl.Float64).sum()
builders = a.filter(pl.col("payment_source") == "relay").group_by("fee_recipient").agg(pl.len().alias("arbs"), g.sum().alias("g"), paid.sum().alias("p"),
    pl.col("builder_share_eth").sum().alias("bs")).join(bm, on="fee_recipient").sort("p", descending=True).head(8)
builder_rows = "\n".join(
    f"| {name(extra[r['fee_recipient']], r['fee_recipient'])} | {r['blocks']:,} | {r['arbs']:,} | {r['p']:.2f} | {r['bs']:.2f} | "
    f"{r['rev']:.1f} | {r['prop']:.1f} | {100 * (1 - r['prop'] / r['rev']):.0f}% | {100 * r['med']:.0f}% |" for r in builders.iter_rows(named=True))
# accounts with their own code (EIP-7702) call the V4 PoolManager directly: the sender is the searcher
a = a.with_columns(pl.when(pl.col("tx_to") == V4_POOL_MANAGER).then("tx_from").when(pl.col("tx_from") == WALLET).then("tx_from").otherwise("tx_to").alias("searcher"))
searchers = a.group_by("searcher").agg(pl.len().alias("n"), g.sum().alias("g"), paid.sum().alias("p"), pl.col("searcher_net_eth").sum().alias("s")).sort("g", descending=True)
searcher_rows = "\n".join(f"| `{r[0]}` | {r[1]:,} | {r[2]:.2f} | {100 * r[3] / r[2]:.0f}% | {r[4]:.2f} |" for r in searchers.head(8).iter_rows())
neg = a.filter(pl.col("searcher_net_eth") < 0)
over = a.filter(paid > g)
wn = a.sort("searcher_net_eth").row(0, named=True)
direct = a["coinbase_eth"].sum()

gap_max = (a.select(pl.sum_horizontal(list(PARTS))).to_series() - a["gross_profit_eth"]).abs().max()
per_block = a.group_by("block_number").agg(paid.sum().alias("p"), pl.col("block_revenue_eth").first().alias("r"))
n_over = per_block.filter(pl.col("p") > pl.col("r") * (1 + 1e-9)).height
seen = a.filter((pl.col("profit_to") == "executor") & (pl.col("gross_source") == "pool_flow")).with_columns(
    (pl.col("executor_net_start").cast(pl.Float64) * pl.col("price_start_wei") / 1e18 + pl.col("passed_on_eth") + pl.col("paid_by_others_eth") - g).alias("gap"))
close, short = seen.filter(pl.col("gap").abs() <= 0.01 * g), seen.filter(pl.col("gap") < -0.01 * g)
more = seen.filter(pl.col("gap") > 0.01 * g)
bal = checks["balance"]
n_bal = sum(int(x["gap_wei"]) == 0 for x in bal)
rel = checks["relay"]
grew = checks["proposer"]
n_kind = {k: sum(x["source"] == k for x in bal) for k in ("relay", "onchain", "local")}
odd = a.filter(pl.col("block_number") == ODD).sort("gross_profit_eth", descending=True).row(0, named=True)
odd_tx = duckdb.sql(f"""select transaction_hash, sum(v) / 1e18 from (
    select transaction_hash, cast(value_wei as double) v from read_parquet('{D}/coinbase/*.parquet') where block_number = {ODD}
    union all
    select transaction_hash, cast(t.gas_price - b.base_fee_per_gas as double) * t.gas_used from read_parquet('{D}/*__transactions__*.parquet') t
    join read_parquet('{D}/*__blocks__*.parquet') b on t.block_number = b.block_number where t.block_number = {ODD}
    ) group by 1 order by 2 desc limit 1""").fetchone()
odd_alt = odd["paid_to_builder_eth"] * min(1, odd["block_proposer_eth"] / (odd["block_revenue_eth"] - odd_tx[1]))
passed = a.filter(pl.col("passed_on_eth") > 0)
third = a.filter(pl.col("profit_to") == "third_party")
vault = passed.group_by("passed_to").agg(pl.len(), pl.col("passed_on_eth").sum().alias("e"), pl.col("tx_to").n_unique()).sort("e", descending=True).head(5)
vault_rows = "\n".join(f"| `{r[0]}` | {r[1]:,} | {r[2]:.2f} | {r[3]} |" for r in vault.iter_rows())
subs = b.filter(pl.col("builder_margin_wei") < 0)

# ------------------------------------------------------------------ sample
cols = ["tx_hash", "block_number", "tx_index", "classification", "tx_from", "tx_to", "fee_recipient", "start_token", "path_in", "path_out",
        "path_pools", "venues", "gross_profit_eth", "priority_fee_eth", "coinbase_eth", "weth_to_builder_eth", "paid_to_builder_eth",
        "base_fee_eth", "searcher_net_eth", "builder_share_eth", "proposer_share_eth", "passed_on_eth", "passed_to", "payment_source",
        "relays", "builder_pubkey", "proposer_fee_recipient", "relay_value_eth", "block_onchain_eth", "block_revenue_eth"]
rows = []
for group in ("random", "largest"):
    for h in ids[group]:
        r = a.filter(pl.col("tx_hash") == h).select(cols)
        assert r.height == 1, f"{h} is no longer an atomic arb"
        x = r.row(0, named=True)
        rows.append({"sample_group": group, "etherscan": f"https://etherscan.io/tx/{h}", "etherscan_block": f"https://etherscan.io/block/{x['block_number']}",
                     "beaconcha_block": f"https://beaconcha.in/block/{x['block_number']}", **x})
Path("reports/milestone_4_sample.json").write_text(json.dumps(rows, indent=1))


def table(group: str) -> str:
    out = ["| # | tx | block | idx | builder | gross | to builder | base fee | searcher | builder share | proposer share | relay value | block revenue |",
           "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for i, r in enumerate([r for r in rows if r["sample_group"] == group], 1):
        v = "none" if r["relay_value_eth"] is None else f"{r['relay_value_eth']:.6f}"
        out.append(f"| {i} | [`{r['tx_hash'][:12]}…`]({r['etherscan']}) | [{r['block_number']}]({r['etherscan_block']}) | {r['tx_index']} | "
                   f"{name(extra[r['fee_recipient']], r['fee_recipient'])} | {r['gross_profit_eth']:.6f} | {r['paid_to_builder_eth']:.6f} | {r['base_fee_eth']:.6f} | "
                   f"{r['searcher_net_eth']:.6f} | {r['builder_share_eth']:.6f} | {r['proposer_share_eth']:.6f} | {v} | {r['block_revenue_eth']:.6f} |")
    return "\n".join(out)


report = f"""# Milestone 4: relay data and profit split

Generated by `scripts/04d_report_split.py` on {date.today().isoformat()}. Window: blocks {b['block_number'].min():,} to {b['block_number'].max():,}.
All amounts are in ETH.

## Summary

The {a.height:,} atomic arbs made {gross:.2f} ETH before payments. It went to:

| | ETH | share |
|---|---:|---:|
""" + "\n".join(f"| {lab} | {a[c].sum():.2f} | {100 * a[c].sum() / gross:.1f}% |" for c, lab in PARTS.items()) + f"""
| **total = gross profit** | **{gross:.2f}** | **100%** |

- **Searchers hand over most of the profit.** They paid {a['paid_to_builder_eth'].sum():.2f} ETH ({100 * a['paid_to_builder_eth'].sum() / gross:.0f}%) to the block's fee recipient, {100 * direct / a['paid_to_builder_eth'].sum():.0f}% of it as direct
  transfers rather than priority fees. In the median arb the searcher keeps {100 * shares['searcher_net_eth'].median():.1f}% of the gross profit.
- **The builder/proposer line is an allocation, not an observation.** A block has one bid. Each arb's payment is
  divided in the proportion the whole block's revenue was: proposer payment / builder revenue.
- **The builder share is before what builders pass on.** Builders also pay addresses other than the proposer. Charged to all revenue
  in proportion, that would take about {refund:.1f} of the {a['builder_share_eth'].sum():.2f} ETH (an estimate, not a limit; see "Other payments by builders").
- **{100 * own['gross_profit_eth'].sum() / gross:.0f}% of the gross profit comes from one wallet that looks tied to the builder Eureka** ({own['gross_profit_eth'].sum():.2f} ETH, see "Searchers").
  If they are one operator, its payments to the builder are internal, and the split of those arbs means little.
- **It is concentrated in time.** The 5 blocks 26575458 to 26575507, all built by Eureka, hold {gross - no_burst['gross_profit_eth'].sum():.2f} ETH of the gross profit:

| Shares of gross profit | searcher | builder | proposer | base fee |
|---|---:|---:|---:|---:|
| all arbs | {pct(a)} |
| without the wallet tied to Eureka | {pct(no_own)} |
| without those 5 blocks | {pct(no_burst)} |
| without the 10 largest arbs | {pct(top10)} |

## Every block, relay-delivered or not

| Source of the proposer payment | blocks | builder revenue | paid to proposer | blocks where the builder paid more than it took in | atomic arbs |
|---|---:|---:|---:|---:|---:|
""" + "\n".join(f"| {k}: {txt} | {src[k][0]:,} | {src[k][1]:.2f} | {src[k][2]:.2f} | {src[k][3]:,} | {arb_src.get(k, 0):,} |" for k, txt in (
    ("relay", "delivered by a relay, matched by block hash"), ("onchain", "no relay record, but the builder pays somebody at the end of the block"),
    ("local", "neither: built by the validator, which keeps everything")) if k in src) + f"""

Blocks left without a source: {b.filter(pl.col('payment_source') == 'unknown').height}. Payloads per relay (a block can be delivered by several): """ + ", ".join(f"{r[0]} {r[1]:,}" for r in per_relay.iter_rows()) + f""".
ethgas reports none for this window. Relays never disagreed on a value.

**Flashbots' records are incomplete.** Its relay returns nothing before block {fb_first:,}, about {100 * (fb_first - b['block_number'].min()) / b.height:.0f}% into the window. Before that
block, {fb_before} "onchain" blocks were built by builders that also appear in relay records; after it, {fb_after}. Flashbots alone delivered
{100 * fb_only:.2f}% of the later blocks, which would make about {fb_expected:.0f} earlier ones, so nearly all of the {fb_before} were probably delivered by
Flashbots. For them the payment seen on-chain is used. bloXroute's max-profit relay could not be asked (its host name
no longer resolves); the {fb_after} after block {fb_first:,} suggests that little or nothing is missing because of it.

**Does the relay value match what the builder paid?** In {on.height:,} of {relay.height:,} relay blocks a payment addressed to the
proposer was found on-chain. It equals the relay value to the wei in {n_exact:,}
and is smaller in {n_above:,}; it is never larger. In total {on['onchain_to_proposer_wei'].cast(pl.Float64).sum() / 1e18:.2f} ETH was paid
against {on['relay_value_wei'].cast(pl.Float64).sum() / 1e18:.2f} ETH of relay value.

**The relay value is the growth of the proposer's balance, not strictly the builder's payment.** In {sum(x['ok'] for x in grew)} of {len(grew)} random blocks, half of
them with a smaller payment, the balance grew by exactly the relay value. The difference is ETH that reached the
proposer in other ways. It is tiny in most blocks. The largest is block 26585663: the relay reports
{worst['relay_value_wei'][0] / 1e18:.4f} ETH, of which the builder paid {worst['onchain_to_proposer_wei'][0] / 1e18:.4f}. The other {worst['gap'][0]:.4f} ETH came from
another sender in the same block. Block 26604109 is the same case ({worst['gap'][1]:.3f} ETH). Using the on-chain payments instead moves the proposers' part of the arbs from
{a['proposer_share_eth'].sum():.2f} to {alt:.2f} ETH.

## Distribution

Share of one arb's gross profit, each arb counted once ({shares.height:,} arbs):

| | 5% | 25% | median | 75% | 95% |
|---|---:|---:|---:|---:|---:|
{q_rows}

By size of the arb (shares of the group's total gross profit):

| Gross profit, ETH | arbs | gross | searcher | builder | proposer | base fee | median searcher share |
|---|---:|---:|---:|---:|---:|---:|---:|
{size_rows}

- {neg.height:,} arbs ({neg['searcher_net_eth'].sum():.2f} ETH) left the searcher with a loss after fees; in {over.height:,} of them the payment to the builder alone was
  larger than the gross profit. They are reported, not clipped. The largest is `{wn['tx_hash']}`: {wn['gross_profit_eth']:.4f} ETH gross, {wn['paid_to_builder_eth']:.4f}
  paid. Such a payment may buy something else in the same transaction or block; that is not known.
- Builders paid the proposer more than they took in in {subs.height:,} blocks ({subs['builder_margin_wei'].cast(pl.Float64).sum() / 1e18:.2f} ETH, of which {worst['gap'][0]:.2f} comes from the unrelated transfer in block 26585663).

## Builders

Relay blocks only. The margin is over all of a builder's revenue, not only arbs.

| Builder | blocks | arbs | paid by arbs | kept of that | total revenue | paid to proposers | margin | median margin of a block |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
{builder_rows}

- Single blocks distort the totals. Block {BIG} brought in {big['revenue_wei'] / 1e18:.1f} ETH, nearly all from one transaction, and practically all of it
  went to the proposer. Without it, that builder's margin is {100 * big_margin:.0f}%. The median column is not affected by such blocks.
- {own['paid_to_builder_eth'].sum():.2f} ETH of what arbs paid Eureka comes from the wallet described under "Searchers".

### Other payments by builders

In relay blocks builders also sent {other['eth'].sum():.1f} ETH to addresses other than the proposer, in {other.height:,} payments. Payments to
wallets that only pay proposers are left out, and so is the pass-through below. Some are probably refunds to order-flow providers, but nothing
on-chain says so, or which transaction they belong to. If they were charged to all revenue in proportion, but never above what the builder kept of the block, {refund:.2f} ETH
of the builders' {a['builder_share_eth'].sum():.2f} ETH from arbs would go to these addresses.

| Paid to | payments | ETH | builders |
|---|---:|---:|---:|
{other_rows}

**A pass-through, left out above:** boba-builder.com (`{BOBA[:10]}…`) sent {through['eth'].sum():.2f} ETH to `{BOBA_TO[:10]}…` in {through.height} payments ({through_relay['eth'].sum():.2f} ETH
of it in relay blocks). In {n_same} of them the amount is the tip it had just received on one plain transfer in the same block. Why is
not known; the receiver sent {boba_sent or 'no'} transactions in this window. The tips are still in the builder revenue of the first table,
including {through_on['eth'].sum():.2f} ETH of the "onchain" row, but arbs in those {boba.height} blocks paid only {a.filter(pl.col('fee_recipient') == BOBA)['paid_to_builder_eth'].sum():.4f} ETH.

## Searchers

By called contract, or by sender where the Uniswap V4 PoolManager is called directly. All contracts
called by the wallet below are one row. The 8 largest of {searchers.height:,} made {100 * searchers.head(8)['g'].sum() / gross:.0f}% of the gross profit.

| Searcher | arbs | gross | paid to builder | net |
|---|---:|---:|---:|---:|
{searcher_rows}

**One wallet and Eureka.** `{WALLET}` made {own.height} of the arbs through {own['tx_to'].n_unique()} contracts, all of them in blocks built by
Eureka: {own['gross_profit_eth'].sum():.2f} ETH gross, {own['paid_to_builder_eth'].sum():.2f} paid to the builder. In {n_refund} of the {len(gas)} blocks where it sent transactions, Eureka paid it back exactly its
gas cost. That suggests one operator or a close arrangement; the chain does not say which.

**Who holds the profit.** "Searcher" means everybody on the trader's side. In {third.height:,} arbs the profit went straight to a
third address. In {passed.height:,} more, the sender and called contract passed on {passed['passed_on_eth'].sum():.2f} ETH of it to other
addresses that gave nothing in return. The largest receivers each serve few contracts, which fits a searcher's own
vault, but that is a guess:

| Received by | arbs | ETH | called contracts |
|---|---:|---:|---:|
{vault_rows}

## Reconciliation checks

| Check | Result |
|---|---|
| searcher + builder + proposer + base fee = gross, for every arb | largest gap {gap_max:.0e} ETH |
| totals | {sum(a[c].sum() for c in PARTS):.6f} against {gross:.6f} ETH |
| arbs of a block paid no more than the block's revenue | {per_block.height - n_over:,} of {per_block.height:,} blocks |
| fee recipient's real balance change = computed revenue minus what it sent and burned ({len(bal)} blocks: {n_kind['relay']} relay, {n_kind['onchain']} onchain, {n_kind['local']} local; 300 of them drawn from all blocks, the rest chosen by type) | {n_bal} of {len(bal)} exact to the wei |
| proposer's real balance change = relay value ({len(grew)} relay blocks, drawn half and half from equal and smaller payments) | {sum(x['ok'] for x in grew)} of {len(grew)} exact to the wei |
| relay value asked again for the sampled blocks | {sum(x['ok'] is True for x in rel)} of {sum(x['ok'] is not None for x in rel)} the same |
| profit seen in balances (kept, passed on, or paid to the builder by a helper contract) = gross, within 1% | {close.height:,} of {seen.height:,} arbs, {close['gross_profit_eth'].sum():.2f} of {seen['gross_profit_eth'].sum():.2f} ETH |

The first two hold by construction: the searcher's net is what remains. The balance check is the independent one
for builder revenue: in the tested blocks no ETH income is missed or doubled. It cannot show whether that ETH was earned or is
a builder's own money, a tip the builder pays itself would cancel out if wrongly counted (a unit test covers that), and it
does not cover other tokens or a builder's other addresses. In the last check {short.height:,} arbs fall short by {-short['gap'].sum():.2f} ETH in total: the missing part went to addresses
that cannot be tied to the trader, so "searcher" may be overstated by up to that much. {more.height:,} show more than the gross, because the
executor also received tokens from outside the swaps.

## Verification sample

20 random atomic arbs and the 5 largest, seed `{ids['seed']}`. Full values in `reports/milestone_4_sample.json`. To check a row: the
transaction's fees and ETH sent to the fee recipient on Etherscan, and the block's builder and bid on Etherscan
or a relay explorer. The relay value belongs to the block, not to the arb.

### 20 random

{table('random')}

### 5 largest

{table('largest')}

## Known doubts

- **Allocation:** the proposer part assumes every ETH of revenue contributes equally to the bid. If builders
  bid from arbs first, or keep exclusive order flow out of the bid, the true split is different.
- **Builder revenue** is everything that reaches the fee recipient's address. A transfer from a builder's own
  other wallet would count as revenue, and payments to a builder at another address are not seen.
- **One unexplained payment matters:** `{odd_tx[0]}` paid {odd_tx[1]:.2f} of
  the {odd['block_revenue_eth']:.2f} ETH revenue of block {ODD}. If that is not ordinary income, the proposer's part of arb
  `{odd['tx_hash']}` is {odd_alt:.2f} instead of {odd['proposer_share_eth']:.2f} ETH.
- **Integrated searchers:** the wallet tied to Eureka is the only one whose gas a builder regularly paid back exactly. Among senders with at
  least 20 arbs and over 0.05 ETH gross, {loyal.height} others had 97% or more of their arbs with one builder ({loyal['g'].sum():.2f} ETH together). Operators that
  use many wallets, or settle in other ways, would not show up.
- **"onchain" blocks:** the last payment of the block is taken to be the proposer's. "local" is an inference from
  the absence of a relay record, of such a payment, and of that address among the builders.
- **Gross profit** has the doubts listed in `reports/milestone_3.md`, among them missing venues, profit in a second token
  and hooked Uniswap V4 pools.
"""
Path("reports/milestone_4.md").write_text(report)
print("wrote reports/milestone_4.md")
