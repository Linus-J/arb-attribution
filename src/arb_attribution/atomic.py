"""Atomic arbitrage detector (HANDOFF.md section 5.2).

A transaction is a *cycle* if it has >= 2 swaps in >= 2 distinct pools and passes one of two tests
(`cycle_test`):
  count   its swaps form a closed token cycle: for every token, the number of swaps that take it in
          equals the number that give it out, and the swaps are connected. This accepts any log order,
          because nested flash swaps emit the outer pool's Swap log after the inner ones.
          `strict_chain` records whether the log order itself is a chain (hop i's token_out == hop
          i+1's token_in, closing back to the first token_in), the handoff's literal wording. A
          transaction whose swaps on the named venues alone pass also counts.
  amount  the counts differ, because a leg is split over several pools (out through two, back through
          one), but the amounts close: the pools together gained no token and lost at least one, so
          the trader paid nothing (see amounts_close). The mirror image, where the pools gained and
          lost nothing, is kept too, because it can be the opening half of a sandwich.

Gross profit is the *pool flow* in the start token: what the cycle's pools paid out minus what
they took in (sum of amount_out minus sum of amount_in for that token). This is the value the cycle
extracted from the pools, and it cannot be inflated by unrelated money moving through the executor
(the first version used the executor balance as gross profit and counted ~765 WETH "profits" whose
WETH came from outside the swaps, e.g. a loan repaid in native ETH).

Condition 3 of the handoff is kept as a required confirmation: the executor's net balance change in
the start token must also be positive. The executor is {tx.from, tx.to} taken together, minus the
transaction's own pools and the Uniswap V4 PoolManager (bots keep profit in the contract or forward
it to the EOA; routers forward it to the EOA; a transaction sent straight to a pool, or by an EIP-7702
account straight to the PoolManager, must not make the pool the executor). Its net is
summed from ERC20 Transfer logs and ERC-6909 claim mints, burns and transfers on the V4 PoolManager
(claims are redeemable 1:1, so a bot that keeps its profit as claims is credited), plus native ETH
from traces, counted as WETH (native ETH is WETH in the swap table). Transfers from the executor to the block's fee recipient are
excluded from that net and recorded as token payments to the builder (profit is measured before
payments). The PoolManager can also pay the fee recipient on the executor's behalf (`take` straight
to the builder out of the executor's credit); such transfers are added back to the executor's net and
recorded as payments too. WETH Deposit/Withdrawal are ignored: wrapping moves value between ETH and WETH without
changing the total; native ETH paid to the builder is accounted for in split.py.

The start token is the token in which the profit is realised (see choose_start): the largest
positive pool flow, valued in ETH, among tokens the executor kept.

Classification of cycles (pf = pool flow, en = executor net, both in the start token):
  atomic_arb              pf > 0, en > 0, and no material loss in the other cycle tokens: their
                          negative pool flows, net of their positive pool flows (a leg on an unseen
                          venue shows up as a mirror-image pair), worth more than 1% of the profit
                          in ETH (see other_loss_ratio; an unpriced negative flow counts as material)
  cycle_other_token_loss  pf > 0 but a material loss in another cycle token: a net trade of one
                          token for another, not an arbitrage (checked before en)
  cycle_profit_elsewhere  pf > 0, no other-token loss, en <= 0, and somebody other than the pools
                          lost value, so the profit cannot be shown to be arbitrage. If nobody lost
                          (see outside_net), the bot simply sent its profit to a third address and
                          the cycle is an atomic_arb with profit_to = "third_party"
  cycle_external_inflow   pf <= 0, en > 0 (executor gained, but not from these pools)
  cycle_loss              pf <= 0, en <= 0
  sandwich_open/_close    two cycles by one bot in one block that belong together (below)

Sandwiches. A bot can push a pool's price at a loss in one transaction, let a victim trade, and take
the money back in a later one. Both halves are closed cycles, so on its own the closing half looks
like a large arbitrage. A would-be atomic_arb is a sandwich_close if an earlier transaction in the
same block by the same bot (same tx.from or tx.to) is a cycle that lost value and traded one of the
same pools in the opposite direction, and those losses are at least SANDWICH_MIN_LOSS of the closing
half's profit. The opening need not be a clean cycle: if the bot's earlier swaps in the block, taken
from any of its transactions, reverse every leg of the closing half and both halves together made a
profit, those swaps are the opening (see reversal_value). What the bot really made is sandwich_net_eth, both halves together. Each
opening is used for one closing half only, the first.

The opening may also be reversed only in part: the bot buys in one pool, a victim trades there, and the
bot sells back into that pool but rebuys elsewhere. An arb is therefore also a sandwich_close if the same
tx.from traded one of its pools the other way earlier in the block, in a transaction that is not itself an
arb, somebody else traded that pool in between, and what the bot gained on the volume it turned round,
over all pools it reversed (see round_trips), is at least SANDWICH_MIN_LOSS of the profit. What it had already
sold back in between does not count again. `sandwich_rule` says which
test applied: "cycle", "reversal" or "round_trip". For a round trip, sandwich_loss_ratio is that gain over
the profit, and sandwich_net_eth is empty, because the rest of the opening position is not followed.

Gross profit when a leg is unseen. If the arb relies on netting a mirror pair (negative_flow_ratio
above the tolerance), part of the profit was made on a venue we do not decode and the pool flow is
incomplete. There, gross profit is what the executor received before paying the builder, in the token
worth most, plus what it passed on to addresses that only gained (gross_source = "executor_net").

Path columns. path_pools, venues and fees_ppm list the swaps in walking order, which is the log order
only if that is a chain (see order_path). A transaction can hold several separate cycles: path_cycles
gives the number of swaps in each, and path_tokens is each cycle's tokens in turn, every cycle ending on
the token it started with, so it has one more entry than swaps per cycle (see split_path). If a leg ran
on a venue we do not decode, the listed path is incomplete: uncovered_in / uncovered_out are the tokens
that went to and came back from the unseen part, and are empty when the path is complete.
If a fork leg leads on to a venue we do not decode, the whole does not balance. Where the swaps on the
named venues are an arb on their own, the cycle is judged and listed by those (`fork_legs_ignored`).
A split route (`route` == "split") is not a walk that uses each swap once. It has no path_tokens or
path_cycles; path_in and path_out give the tokens of every listed swap instead, for both kinds of route,
aligned with path_pools. The swaps of a split route are listed outwards from the start token.

Native ETH comes from traces, which cost money and are fetched only on request. `traced` is False for a
cycle whose trace is not on disk: its executor balance then rests on token transfers alone, so who kept
the profit is provisional (the pool flow, and so the gross profit, does not depend on traces).
"""

from collections import Counter, defaultdict
from pathlib import Path

import duckdb
import polars as pl

from arb_attribution.pools import V4_POOL_MANAGER
from arb_attribution.pricing import WETH, build_price_table, extend_prices, lookup
from arb_attribution.traces import native_transfers_for

V4_PAYERS = frozenset({V4_POOL_MANAGER})

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
OTHER_LOSS_TOLERANCE = 0.01
SANDWICH_MIN_LOSS = 0.10
ZERO = "0x" + "0" * 40


# ---------------------------------------------------------------------------- pure logic


def is_strict_chain(edges: list[tuple[str, str]]) -> bool:
    """edges = [(token_in, token_out), ...] in log order."""
    if len(edges) < 2:
        return False
    return all(edges[i][1] == edges[i + 1][0] for i in range(len(edges) - 1)) and (
        edges[0][0] == edges[-1][1]
    )


def is_closed_cycle(edges: list[tuple[str, str]]) -> bool:
    """True if the directed multigraph of swaps is balanced (in-degree == out-degree for every
    token) and connected, i.e. it has an Eulerian circuit: the swaps can be walked as one loop."""
    if len(edges) < 2:
        return False
    bal: Counter = Counter()
    adj: dict[str, set[str]] = defaultdict(set)
    for a, b in edges:
        if a == b:
            return False
        bal[a] += 1
        bal[b] -= 1
        adj[a].add(b)
        adj[b].add(a)
    if any(v != 0 for v in bal.values()):
        return False
    start = edges[0][0]
    seen, stack = {start}, [start]
    while stack:
        for nxt in adj[stack.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return len(seen) == len(adj)


def is_open_chain(edges: list[tuple[str, str]]) -> bool:
    """Log-order chain that does not close (first token_in != last token_out). Diagnostic only:
    many of these are probably arbs with a leg on a venue outside the registry."""
    return len(edges) >= 2 and all(
        edges[i][1] == edges[i + 1][0] for i in range(len(edges) - 1)
    ) and edges[0][0] != edges[-1][1]


def pool_flow(swaps: list[dict]) -> dict[str, int]:
    """Net amount each token left the pools: sum(amount_out) - sum(amount_in)."""
    net: dict[str, int] = defaultdict(int)
    for s in swaps:
        net[s["token_out"]] += s["amount_out"]
        net[s["token_in"]] -= s["amount_in"]
    return dict(net)


def amounts_close(swaps: list[dict]) -> str | None:
    """"gain" if the pools together took in no token on balance and paid out at least one; "loss" for
    the mirror image; None otherwise. Exact: a single unit of another token lost fails the test."""
    flow = pool_flow(swaps).values()
    if min(flow) >= 0 < max(flow):
        return "gain"
    if max(flow) <= 0 > min(flow):
        return "loss"
    return None


def executor_net(
    transfers: list[tuple[str, str, str, int]],
    executor: set[str],
    fee_recipient: str,
    payers: frozenset[str] = frozenset(),
) -> tuple[dict[str, int], dict[str, int]]:
    """transfers = [(token, from, to, value)]. Returns (net change per token for the executor,
    tokens sent to the fee recipient per token). Transfers to the fee recipient are not counted in
    the executor net (they are payments, and gross profit is measured before payments). `payers`
    (the V4 PoolManager) pay the fee recipient out of the executor's credit: those transfers are
    payments too, and are added to the executor's net, which they would otherwise have reached."""
    net: dict[str, int] = defaultdict(int)
    to_builder: dict[str, int] = defaultdict(int)
    for token, frm, to, v in transfers:
        if to == fee_recipient and frm in executor:
            to_builder[token] += v
            continue
        if to == fee_recipient and frm in payers:
            to_builder[token] += v
            net[token] += v
            continue
        if frm in executor and to in executor:
            continue
        if frm in executor:
            net[token] -= v
        if to in executor:
            net[token] += v
    return dict(net), dict(to_builder)


def native_net(
    native: list[tuple[str, str, int]],
    executor: set[str],
    fee_recipient: str,
    payers: frozenset[str] = frozenset(),
) -> int:
    """Executor's net native ETH change (wei) from trace transfers [(from, to, value)]. Native ETH
    is WETH in the swap table, so this is added to the executor's WETH net. Ignored: transfers to or from the WETH contract (wrapping is neutral when
    ETH and WETH are one asset, like the ignored Deposit/Withdrawal events), transfers from the
    executor to the fee recipient (payments, counted in split.py), and internal transfers. Transfers
    from `payers` (the V4 PoolManager) to the fee recipient are payments out of the executor's credit:
    added back to the net (split.py counts them as payments, since it takes every transfer to the
    fee recipient).

    Caveat: money the executor receives that is not from a swap (e.g. a V4 liquidity withdrawal or a
    loan in the same transaction) counts as a gain; that can inflate the net but not the pool flow."""
    net = 0
    for frm, to, v in native:
        if WETH in (frm, to):
            continue
        if to == fee_recipient and frm in executor:
            continue
        if to == fee_recipient and frm in payers:
            net += v
            continue
        if frm in executor and to in executor:
            continue
        if frm in executor:
            net -= v
        if to in executor:
            net += v
    return net


def choose_start(
    tokens: list[str],
    first_token_in: str,
    ex_net: dict[str, int],
    pool_net: dict[str, int],
    price: dict[str, float | None],
) -> str:
    """The token in which the profit is realised: the largest positive pool flow (valued in ETH)
    among tokens the executor also kept (executor net > 0); failing that, the largest positive pool
    flow; failing that (nothing priced), the first swap's token_in.

    Preferring tokens the executor kept matters when a leg of the route runs through a venue outside
    the registry (e.g. Curve or Balancer): the in-scope legs on either side of it then show a large positive
    pool flow in one token and a mirror-image negative one in another, while the executor's real
    profit is in a third token."""

    def val(t: str) -> float | None:
        p = price.get(t)
        return None if p is None else pool_net.get(t, 0) * p

    positive = [(v, t) for t in tokens if (v := val(t)) is not None and v > 0]
    kept = [(v, t) for v, t in positive if ex_net.get(t, 0) > 0]
    if kept:
        return max(kept)[1]
    if positive:
        return max(positive)[1]
    return first_token_in


def other_loss_ratio(
    tokens: list[str],
    start: str,
    pool_net: dict[str, int],
    price: dict[str, float | None],
) -> float:
    """Unexplained loss on the non-start cycle tokens, as a fraction of the start-token profit
    (both in ETH).

    Over the non-start tokens, loss = max(0, value of negative pool flows - value of positive pool
    flows). A genuine arbitrage has (near) zero pool flow in every token but the profit token. A
    route with one leg on a venue outside the registry shows a positive flow in the token sent to
    that venue and a mirror-image negative flow in the token received from it: they offset, so they
    are not a loss. A net trade (e.g. 109 WETH sold for USDC through two pools) has a negative flow
    with nothing offsetting it. Who paid is irrelevant, which matters for solvers and aggregators
    that settle other people's tokens. Returns 0 if no loss; inf if a negative-flow token or the
    start token is unpriced, or the profit is not positive."""
    p_start = price.get(start)
    pf = pool_net.get(start, 0)
    neg = pos = 0.0
    for t in tokens:
        if t == start or pool_net.get(t, 0) == 0:
            continue
        p = price.get(t)
        if pool_net[t] < 0:
            if p is None or p_start is None or pf <= 0:
                return float("inf")
            neg -= pool_net[t] * p
        elif p is not None:  # an unpriced positive flow cannot be shown to offset anything
            pos += pool_net[t] * p
    if neg == 0:
        return 0.0
    return max(0.0, neg - pos) / (pf * p_start)


def negative_flow_ratio(
    tokens: list[str], start: str, pool_net: dict[str, int], price: dict[str, float | None]
) -> float | None:
    """Value of the non-start tokens' negative pool flows, before netting, as a fraction of the
    profit. Shows which arbitrages rely on netting (a mirror pair from an unseen leg). None if
    anything needed is unpriced or the profit is not positive."""
    p_start, pf = price.get(start), pool_net.get(start, 0)
    if p_start is None or pf <= 0:
        return None
    neg = 0.0
    for t in tokens:
        if t != start and pool_net.get(t, 0) < 0:
            if price.get(t) is None:
                return None
            neg -= pool_net[t] * price[t]
    return neg / (pf * p_start)


def classify(
    tokens: list[str],
    first_token_in: str,
    ex_net: dict[str, int],
    pool_net: dict[str, int],
    price: dict[str, float | None],
) -> tuple[str, str, bool]:
    """Returns (classification, start_token, other_token_loss). See module docstring."""
    start = choose_start(tokens, first_token_in, ex_net, pool_net, price)
    pf, en = pool_net.get(start, 0), ex_net.get(start, 0)
    loss = other_loss_ratio(tokens, start, pool_net, price) > OTHER_LOSS_TOLERANCE
    if pf > 0 and loss:
        return "cycle_other_token_loss", start, loss  # a net trade of one token for another
    if pf > 0 and en > 0:
        return "atomic_arb", start, loss
    if pf > 0:
        return "cycle_profit_elsewhere", start, loss
    if en > 0:
        return "cycle_external_inflow", start, loss
    return "cycle_loss", start, loss


def outside_net(
    transfers: list[tuple[str, str, str, int]],
    native: list[tuple[str, str, int]],
    venues: set[str],
    fee_recipient: str,
) -> dict[str, dict[str, int]]:
    """Net change per address and token for everyone except the cycle's venues, the WETH contract and
    the zero address. Native ETH counts as WETH. Payments to the fee recipient are left out, so that
    paying the builder does not look like a loss."""
    skip = venues | {WETH, ZERO}
    net: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    moves = transfers + [(WETH, f, t, v) for f, t, v in native if WETH not in (f, t)]
    for token, frm, to, v in moves:
        if to == fee_recipient:
            continue
        net[frm][token] -= v
        net[to][token] += v
    return {a: dict(b) for a, b in net.items() if a not in skip}


def third_party_recipient(
    outside: dict[str, dict[str, int]],
    start: str,
    profit: int,
    price: dict[str, float | None],
) -> str | None:
    """The address that gained most of the start token, if nobody outside the pools came out behind
    by more than OTHER_LOSS_TOLERANCE of the profit (all such addresses added up). Each address is
    judged on its total value, so a bot that pays the builder from its own WETH and takes its profit
    in USDC has not lost. An outflow without a price disqualifies. None also if nobody gained."""
    p_start = price.get(start)
    if p_start is None:
        return None
    lost = 0.0
    for b in outside.values():
        if any(v < 0 and price.get(t) is None for t, v in b.items()):
            return None
        lost -= min(0.0, sum(v * price[t] for t, v in b.items() if price.get(t) is not None))
    if lost > OTHER_LOSS_TOLERANCE * profit * p_start:
        return None
    gains = [(b.get(start, 0), a) for a, b in outside.items() if b.get(start, 0) > 0]
    return max(gains)[1] if gains else None


def executor_profit_token(
    tokens: list[str], ex_net: dict[str, int], price: dict[str, float | None]
) -> str | None:
    """The cycle token in which the executor received most value."""
    v = [(ex_net[t] * price[t], t) for t in tokens if ex_net.get(t, 0) > 0 and price.get(t)]
    return max(v)[1] if v else None


def forwarded_profit(
    transfers: list[tuple[str, str, str, int]],
    native: list[tuple[str, str, int]],
    executor: set[str],
    outside: dict[str, dict[str, int]],
    token: str,
) -> int:
    """What the executor passed on in `token` to other addresses that lost nothing. An address that
    also gave something up is a venue or a counterparty, not a recipient of the profit."""
    moves = transfers + [(WETH, f, t, v) for f, t, v in native if WETH not in (f, t)]
    paid = {to for tok, frm, to, _ in moves if tok == token and frm in executor} - executor
    return sum(
        b[token]
        for a, b in outside.items()
        if a in paid and b.get(token, 0) > 0 and min(b.values()) >= 0
    )


def forwarded_to(
    transfers: list[tuple[str, str, str, int]],
    native: list[tuple[str, str, int]],
    executor: set[str],
    outside: dict[str, dict[str, int]],
    token: str,
) -> str | None:
    """The address that got most of forwarded_profit."""
    moves = transfers + [(WETH, f, t, v) for f, t, v in native if WETH not in (f, t)]
    paid = {to for tok, frm, to, _ in moves if tok == token and frm in executor} - executor
    got = [(b[token], a) for a, b in outside.items() if a in paid and b.get(token, 0) > 0 and min(b.values()) >= 0]
    return max(got)[1] if got else None


def order_path(swaps: list[dict], start: str) -> list[list[int]]:
    """Swap indices in walking order, one list per cycle.

    If the log order is a chain it is kept as one path. Otherwise (nested flash swaps, or several
    cycles in one transaction) each swap is followed by the one whose amount_in is closest to its
    amount_out, among the swaps that take in that token. Each cycle begins at `start` if it can."""
    n = len(swaps)
    if is_strict_chain([(s["token_in"], s["token_out"]) for s in swaps]):
        return [list(range(n))]
    pairs = []
    for i, a in enumerate(swaps):
        for j, b in enumerate(swaps):
            if a["token_out"] == b["token_in"]:
                x, y = a["amount_out"], b["amount_in"]
                pairs.append((abs(x - y) / max(x, y, 1), (j - i) % n, i, j))
    follows: dict[int, int] = {}
    taken: set[int] = set()
    for _, _, i, j in sorted(pairs):
        if i not in follows and j not in taken:
            follows[i] = j
            taken.add(j)
    cycles, seen = [], set()
    for i in range(n):
        if i in seen:
            continue
        cycle = [i]
        while (nxt := follows[cycle[-1]]) != i:
            cycle.append(nxt)
        seen.update(cycle)
        k = next((k for k, x in enumerate(cycle) if swaps[x]["token_in"] == start), 0)
        cycles.append(cycle[k:] + cycle[:k])
    return cycles


def order_legs(swaps: list[dict], start: str) -> list[int]:
    """Swap indices of a split route, outwards from `start`: first the swaps that take in the start
    token, then those that take in what they gave out, and so on; log order within a step."""
    left, reached, out = list(range(len(swaps))), {start}, []
    while left:
        step = [i for i in left if swaps[i]["token_in"] in reached] or left[:1]
        out += step
        reached |= {swaps[i]["token_out"] for i in step}
        left = [i for i in left if i not in step]
    return out


def split_path(path_tokens: list, path_cycles: list[int]) -> list[list]:
    """path_tokens (or anything aligned with it) as one closed list per cycle."""
    out, at = [], 0
    for n in path_cycles:
        out.append(path_tokens[at : at + n + 1])
        at += n + 1
    return out


def uncovered_tokens(
    tokens: list[str], start: str, pool_net: dict[str, int], price: dict[str, float | None]
) -> tuple[list[str], list[str]]:
    """(tokens that left the listed pools, tokens that came back into them) through a leg that is not
    listed, or two empty lists. A leg is unlisted if the pools took in more of a non-start token than
    they paid out, by more than OTHER_LOSS_TOLERANCE of the profit (or by an unpriced amount)."""
    scale = OTHER_LOSS_TOLERANCE * max(pool_net.get(start, 0), 0) * (price.get(start) or 0)

    def material(t: str) -> bool:
        v = pool_net.get(t, 0)
        return t != start and v != 0 and (price.get(t) is None or abs(v) * price[t] > scale)

    back = [t for t in tokens if material(t) and pool_net[t] < 0]
    return ([t for t in tokens if material(t) and pool_net[t] > 0], back) if back else ([], [])


def link_sandwiches(rows: list[dict]) -> dict[str, list[str]]:
    """rows: one dict per cycle with tx_hash, block_number, tx_index, bots (addresses that identify
    the bot), trades {(pool, token_in, token_out)}, value (pool flow over all tokens, in ETH) and
    is_arb. Returns {arb tx: [earlier losing cycles by the same bot that it reverses]}."""
    losers: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        if r["value"] < 0:
            for b in r["bots"]:
                losers[(r["block_number"], b)].append(r)
    out: dict[str, list[str]] = {}
    for r in rows:
        if not r["is_arb"]:
            continue
        reverse = {(p, b, a) for p, a, b in r["trades"]}
        found = {
            o["tx_hash"]: o["tx_index"]
            for b in r["bots"]
            for o in losers.get((r["block_number"], b), [])
            if o["tx_index"] < r["tx_index"] and o["trades"] & reverse
        }
        if found:
            out[r["tx_hash"]] = sorted(found, key=found.__getitem__)
    return out


def reversal_value(
    trades: set[tuple[str, str, str]],
    earlier: list[tuple[str, str, str, str, int, int]],
    price: dict[str, float | None],
) -> float | None:
    """trades: the closing half's {(pool, token_in, token_out)}. earlier: the same bot's earlier swaps
    in the block that go the other way in one of those pools, as (tx_hash, pool, token_in, token_out,
    amount_in, amount_out). Returns their pool flow in ETH if they reverse every leg, else None."""
    if {(p, b, a) for _, p, a, b, _, _ in earlier} != trades:
        return None
    flow = pool_flow(
        [{"token_in": a, "token_out": b, "amount_in": x, "amount_out": y} for _, _, a, b, x, y in earlier]
    )
    return sum(v * (price.get(t) or 0) for t, v in flow.items()) / 1e18


def round_trips(trades: list[dict], arbs: set[str]) -> list[dict]:
    """What one sender turned round in one pool in one block. trades: its swaps there in log order, with
    tx_hash, tx_index, token_in, token_out, amount_in, amount_out. A swap first gives back what earlier
    transactions of the sender bought in the pool, oldest first; the rest of it is a new position. So
    nothing is given back twice. Returns one entry per position (or part of one) given back, except positions
    opened by a transaction in arbs: gain is in units of token_out, the token the sender ended up with."""
    held: list[dict] = []
    out = []
    for t in trades:
        left = t["amount_in"]
        for h in held:
            if h["token"] != t["token_in"] or h["tx_index"] == t["tx_index"] or not h["amount"] or not left:
                continue
            back = min(left, h["amount"])
            if h["tx_hash"] not in arbs:
                gain = back * (t["amount_out"] / t["amount_in"] - h["cost"] / h["bought"])
                out.append({"tx_hash": t["tx_hash"], "tx_index": t["tx_index"], "opening": h["tx_hash"],
                            "opening_index": h["tx_index"], "token_in": t["token_in"],
                            "token_out": t["token_out"], "gain": gain,
                            "rate": t["amount_in"] / t["amount_out"]})
            h["amount"] -= back
            left -= back
        if left:
            share = left / t["amount_in"]
            held.append({"token": t["token_out"], "tx_hash": t["tx_hash"], "tx_index": t["tx_index"],
                         "amount": int(t["amount_out"] * share) if share < 1 else t["amount_out"],
                         "bought": t["amount_out"], "cost": t["amount_in"]})
    return out


# ---------------------------------------------------------------------------- data assembly


IS_FORK = pl.col("venue").str.starts_with("fork_")


def build_atomic(
    data_dir: str = "data/full", forks: bool = True, amounts: bool = True,
    partly_reversed: bool = True, pancake: bool = True, fetch_traces: bool = False,
) -> tuple[pl.DataFrame, dict]:
    """forks / amounts / partly_reversed / pancake switch off the fork pools / the amount test / the partly
    reversed sandwiches / the pools with PancakeSwap V3's Swap event, to measure what each changes."""
    d = Path(data_dir)
    swaps = pl.read_parquet(d / "swaps.parquet").sort("block_number", "log_index")
    if not pancake:
        swaps = swaps.join(pl.read_parquet(d / "pancake_v3_pools.parquet"), on="pool", how="anti")
    named = swaps.filter(~IS_FORK)
    if not forks:
        swaps = named
    stats: dict = {"txs_with_swaps": swaps["tx_hash"].n_unique()}

    multi = (
        swaps.group_by("tx_hash", maintain_order=True)
        .agg(pl.all())
        .filter((pl.col("pool").list.len() >= 2) & (pl.col("pool").list.n_unique() >= 2))
    )
    stats["txs_ge2_swaps_ge2_pools"] = multi.height

    cycles, n_open = [], 0
    for r in multi.iter_rows(named=True):
        edges = list(zip(r["token_in"], r["token_out"], strict=True))
        r["strict_chain"], r["route"] = False, "split"
        if is_closed_cycle(edges):
            r.update(cycle_test="count", route="walk", strict_chain=is_strict_chain(edges))
        elif _named_part(r):
            r["cycle_test"] = "count"
        elif amounts and amounts_close(_swap_dicts(r)):
            r["cycle_test"] = "amount"
        else:
            n_open += is_open_chain(edges)
            continue
        cycles.append(r)
    stats["cycles"] = len(cycles)
    stats["open_chains"] = n_open
    stats["cycles_with_native_eth_leg"] = sum(
        any(c["native_in"]) or any(c["native_out"]) for c in cycles
    )
    # native ETH for every cycle, not only those with a native V4 swap: the PoolManager can wrap its
    # own ETH and pay a V2/V3 pool in WETH, with the executor settling in native ETH
    native, untraced = native_transfers_for(
        [c["tx_hash"] for c in cycles], d / "native_traces", fetch=fetch_traces
    )
    stats["cycles_without_trace"] = len(untraced)

    blocks = dict(
        duckdb.sql(
            f"select block_number, lower(author) from read_parquet('{d}/*__blocks__*.parquet')"
        ).fetchall()
    )
    cyc = pl.DataFrame(
        {
            "tx_hash": [c["tx_hash"] for c in cycles],
        }
    )
    tmp = d / "_cycle_txs.parquet"
    cyc.write_parquet(tmp)
    rows = duckdb.sql(f"""
        select l.transaction_hash, l.address, '0x' || right(l.topic1, 40), '0x' || right(l.topic2, 40),
               l.data
        from read_parquet('{d}/*__logs__*.parquet') l
        join read_parquet('{tmp}') c on c.tx_hash = l.transaction_hash
        where l.topic0 = '{TRANSFER_TOPIC}' and length(l.data) = 66
        order by l.block_number, l.log_index
    """).fetchall()
    # ERC-6909 claims on the V4 PoolManager are redeemable 1:1 for the currency, so they count as
    # the token (native ETH -> WETH). A mint is written as a transfer from the PoolManager and a
    # burn as a transfer to it: the claim is created from, or paid back into, the holder's credit.
    claims = duckdb.sql(f"""
        select l.transaction_hash,
               case when right(l.topic3, 40) = repeat('0', 40) then '{WETH}'
                    else '0x' || right(l.topic3, 40) end,
               case when right(l.topic1, 40) = repeat('0', 40) then '{V4_POOL_MANAGER}'
                    else '0x' || right(l.topic1, 40) end,
               case when right(l.topic2, 40) = repeat('0', 40) then '{V4_POOL_MANAGER}'
                    else '0x' || right(l.topic2, 40) end,
               '0x' || right(l.data, 64)
        from read_parquet('{d}/v4_claims/*.parquet') l
        join read_parquet('{tmp}') c on c.tx_hash = l.transaction_hash
        order by l.block_number, l.log_index
    """).fetchall()
    tmp.unlink()
    transfers: dict[str, list] = defaultdict(list)
    for h, token, frm, to, data in rows + claims:
        transfers[h].append((token, frm, to, int(data, 16)))

    # prices for every cycle token at the cycle's block
    prices = extend_prices(build_price_table(named), build_price_table(swaps))
    q = pl.DataFrame(
        [(t, c["block_number"][0]) for c in cycles for t in {*c["token_in"], *c["token_out"]}],
        schema={"token": pl.String, "block_number": pl.UInt32},
        orient="row",
    ).unique()
    px = lookup(prices, q)
    price_of = {
        (t, b): (p, fwd)
        for t, b, p, fwd in px.select(
            "token", "block_number", "price_wei_per_unit", "price_forward"
        ).iter_rows()
    }

    def judge(c: dict) -> dict:
        """Classify one set of swaps of a transaction and work out its gross profit."""
        bn, tx = c["block_number"][0], c["tx_hash"]
        moves = transfers.get(tx, []), native.get(tx, [])
        fee_recipient = blocks[bn]
        tokens = list(dict.fromkeys(c["token_in"] + c["token_out"]))
        sw = _swap_dicts(c)
        pnet = pool_flow(sw)
        # a tx sent straight to one of its own pools (or to the V4 PoolManager, e.g. by an EIP-7702
        # account) must not make that pool the executor; V4 pool ids are not addresses
        venues = set(c["pool"]) | {V4_POOL_MANAGER}
        executor = {a for a in (c["tx_from"][0], c["tx_to"][0]) if a} - venues
        enet, to_builder = executor_net(moves[0], executor, fee_recipient, V4_PAYERS)
        enet[WETH] = enet.get(WETH, 0) + native_net(moves[1], executor, fee_recipient, V4_PAYERS)
        price = {t: price_of.get((t, bn), (None, None))[0] for t in tokens}
        label, start, loss = classify(tokens, c["token_in"][0], enet, pnet, price)
        profit_to, recipient = None, None
        if label == "atomic_arb":
            profit_to = "executor"
        elif label == "cycle_profit_elsewhere":
            recipient = third_party_recipient(
                outside_net(*moves, venues, fee_recipient), start, pnet[start], {**price, WETH: 1.0}
            )
            if recipient:
                label, profit_to = "atomic_arb", "third_party"
        flow_ratio = negative_flow_ratio(tokens, start, pnet, price)
        loss_ratio = other_loss_ratio(tokens, start, pnet, price)
        gross, source = pnet.get(start, 0), "pool_flow"
        uncovered_in, uncovered_out = uncovered_tokens(tokens, start, pnet, price)
        if label == "atomic_arb" and flow_ratio is not None and flow_ratio > OTHER_LOSS_TOLERANCE:
            best = executor_profit_token(tokens, enet, price)
            if best:
                outside = outside_net(*moves, venues, fee_recipient)
                start, source = best, "executor_net"
                gross = enet[best] + forwarded_profit(*moves, executor, outside, best)
        passed_on, passed_to = 0, None  # by the executor, in the start token (milestone 4)
        if profit_to == "executor":
            outside = outside_net(*moves, venues, fee_recipient)
            passed_on = forwarded_profit(*moves, executor, outside, start)
            passed_to = forwarded_to(*moves, executor, outside, start)
        return locals()

    out, links = [], []
    for c in cycles:
        v, ignored = judge(c), False
        if v["label"] != "atomic_arb" and (part := _named_part(c)):
            # a fork leg that leads on to a venue we do not decode leaves the whole unbalanced; if the
            # swaps on the named venues already are an arb on their own, judge the cycle by them
            w = judge(part)
            if w["label"] == "atomic_arb":
                v, c, ignored = w, part, True
        bn, sw, pnet, enet, price, executor = (
            v[k] for k in ("bn", "sw", "pnet", "enet", "price", "executor")
        )
        label, start, gross, to_builder = (v[k] for k in ("label", "start", "gross", "to_builder"))
        fee_recipient = v["fee_recipient"]
        p_start = price.get(start)
        path = order_path(sw, start) if c["route"] == "walk" else []
        walk = [i for cycle in path for i in cycle] or order_legs(sw, start)
        links.append(
            {
                "tx_hash": c["tx_hash"],
                "block_number": bn,
                "tx_index": c["tx_index"][0],
                "bots": executor,
                "trades": set(zip(c["pool"], c["token_in"], c["token_out"], strict=True)),
                "value": sum(v * (price.get(t) or 0) for t, v in pnet.items()) / 1e18,
                "is_arb": label == "atomic_arb",
                "price": price,
            }
        )
        out.append(
            {
                "block_number": bn,
                "tx_index": c["tx_index"][0],
                "tx_hash": c["tx_hash"],
                "tx_from": c["tx_from"][0],
                "tx_to": c["tx_to"][0],
                "fee_recipient": fee_recipient,
                "classification": label,
                "n_swaps": len(sw),
                "n_pools": len(set(c["pool"])),
                "cycle_test": c["cycle_test"],
                "route": c["route"],
                "strict_chain": c["strict_chain"],
                "start_token": start,
                "path_tokens": [
                    t for cy in path for t in [*(c["token_in"][i] for i in cy), c["token_in"][cy[0]]]
                ],
                "path_cycles": [len(cycle) for cycle in path],
                "path_in": [c["token_in"][i] for i in walk],
                "path_out": [c["token_out"][i] for i in walk],
                "path_pools": [c["pool"][i] for i in walk],
                "venues": [c["venue"][i] for i in walk],
                "fees_ppm": [c["fee_ppm"][i] for i in walk],
                "uncovered_in": v["uncovered_in"],
                "uncovered_out": v["uncovered_out"],
                "gross_profit_start": gross,
                "gross_source": v["source"],
                "pool_flow_start": pnet.get(start, 0),
                "profit_to": v["profit_to"],
                "profit_recipient": v["recipient"],
                "passed_on_start": v["passed_on"],
                "passed_to": v["passed_to"],
                "executor_net_start": enet.get(start, 0),
                "price_start_wei": p_start,
                "price_forward": price_of.get((start, bn), (None, None))[1],
                "gross_profit_eth": None if p_start is None else gross * p_start / 1e18,
                "executor_net_eth": (
                    None if p_start is None else enet.get(start, 0) * p_start / 1e18
                ),
                "other_token_loss": v["loss"],
                "other_loss_ratio": v["loss_ratio"],
                "negative_flow_ratio": v["flow_ratio"],
                "builder_is_executor": fee_recipient in executor,
                "has_native_eth_leg": any(c["native_in"]) or any(c["native_out"]),
                "has_hooked_leg": any(c["has_hooks"]),
                "has_fork_leg": any(x.startswith("fork_") for x in c["venue"]),
                "fork_legs_ignored": ignored,
                "traced": c["tx_hash"] not in untraced,
                "weth_to_builder_eth": to_builder.get(WETH, 0) / 1e18,
                "other_tokens_to_builder": len([t for t in to_builder if t != WETH]),
            }
        )
    _apply_sandwiches(out, links, _reversing_swaps(swaps, links))
    if partly_reversed:
        _apply_round_trips(out, links, swaps)
    schema = {
        "path_tokens": pl.List(pl.String),
        "path_cycles": pl.List(pl.Int64),
        "fees_ppm": pl.List(pl.UInt32),
        "uncovered_in": pl.List(pl.String),
        "uncovered_out": pl.List(pl.String),
        "gross_profit_start": pl.Int128,
        "executor_net_start": pl.Int128,
        "passed_on_start": pl.Int128,
        "pool_flow_start": pl.Int128,
    }
    df = pl.DataFrame(out, schema_overrides=schema, infer_schema_length=None)
    stats["cycles_strict_chain"] = int(df["strict_chain"].sum())
    stats["by_class"] = dict(df.group_by("classification").len().iter_rows())
    return df, stats


def _swap_dicts(r: dict) -> list[dict]:
    keys = ("token_in", "token_out", "amount_in", "amount_out")
    return [dict(zip(keys, v, strict=True)) for v in zip(*(r[k] for k in keys), strict=True)]


def _named_part(r: dict) -> dict | None:
    """The cycle without its fork swaps, if the swaps on the named venues alone pass the count test."""
    keep = [i for i, v in enumerate(r["venue"]) if not v.startswith("fork_")]
    if len(keep) == len(r["venue"]) or len({r["pool"][i] for i in keep}) < 2:
        return None
    part = {k: [v[i] for i in keep] if isinstance(v, list) else v for k, v in r.items()}
    edges = list(zip(part["token_in"], part["token_out"], strict=True))
    if not is_closed_cycle(edges):
        return None
    return {**part, "cycle_test": "count", "route": "walk", "strict_chain": is_strict_chain(edges)}


def _reversing_swaps(swaps: pl.DataFrame, links: list[dict]) -> dict[str, list[tuple]]:
    """{arb tx: the same bot's earlier swaps in the block that reverse one of its trades}."""
    legs = pl.DataFrame(
        [
            (r["tx_hash"], r["block_number"], r["tx_index"], bot, *trade)
            for r in links if r["is_arb"] for bot in r["bots"] for trade in r["trades"]
        ],
        schema=["arb", "block_number", "arb_index", "bot", "pool", "token_out", "token_in"],
        schema_overrides={"block_number": swaps.schema["block_number"]},
        orient="row",
    )
    cols = ["tx_hash", "pool", "token_in", "token_out", "amount_in", "amount_out"]
    found = pl.concat(
        [
            swaps.with_columns(pl.col(key).alias("bot"))
            .join(legs, on=["block_number", "bot", "pool", "token_in", "token_out"])
            .filter(pl.col("tx_index") < pl.col("arb_index"))
            .select("arb", "tx_index", "log_index", *cols)
            for key in ("tx_from", "tx_to")
        ]
    ).unique(["arb", "tx_hash", "log_index"]).sort("arb", "tx_index", "log_index")
    out: dict[str, list[tuple]] = defaultdict(list)
    for arb, *swap in found.select("arb", *cols).iter_rows():
        out[arb].append(tuple(swap))
    return out


def _apply_sandwiches(out: list[dict], links: list[dict], reversing: dict[str, list[tuple]]) -> None:
    """Relabel linked cycles in place and add the sandwich columns. sandwich_loss_ratio (the opening's
    loss / this cycle's profit) is recorded even below the threshold."""
    row = {r["tx_hash"]: r for r in out}
    link = {r["tx_hash"]: r for r in links}
    for r in out:
        r.update(sandwich_id=None, sandwich_loss_ratio=None, sandwich_net_eth=None, sandwich_rule=None)
    cycles = link_sandwiches(links)
    used: set[str] = set()
    for close in sorted(set(cycles) | set(reversing), key=lambda h: (link[h]["block_number"], link[h]["tx_index"])):
        opens = [x for x in cycles.get(close, []) if x not in used]
        rule = "cycle" if opens else "reversal"
        opening = sum(link[x]["value"] for x in opens)
        if not opens:
            earlier = [x for x in reversing.get(close, []) if x[0] not in used]
            v = reversal_value(link[close]["trades"], earlier, link[close]["price"])
            # a loss bigger than what came back is ordinary order flow, not an opening
            if v is None or v >= 0 or v + link[close]["value"] <= 0:
                continue
            opens, opening = list(dict.fromkeys(x[0] for x in earlier)), v
        gain = row[close]["gross_profit_eth"]
        if not gain:
            continue
        row[close]["sandwich_loss_ratio"] = -opening / gain
        if -opening < SANDWICH_MIN_LOSS * gain:
            continue
        used.update(opens)
        found = {"sandwich_id": opens[0], "sandwich_net_eth": link[close]["value"] + opening,
                 "sandwich_rule": rule}
        row[close].update(found, classification="sandwich_close", profit_to=None)
        for x in opens:
            if x in row and link[x]["value"] < 0:  # an opening inside a larger trade is not relabelled
                row[x].update(found, classification="sandwich_open")


def _apply_round_trips(out: list[dict], links: list[dict], swaps: pl.DataFrame) -> None:
    """Relabel arbs that take back a position opened earlier in the block in one of their pools."""
    row = {r["tx_hash"]: r for r in out}
    price = {r["tx_hash"]: r["price"] for r in links}
    arbs = {h for h, r in row.items() if r["classification"] == "atomic_arb"}
    key = ["block_number", "pool", "tx_from"]
    cols = ["tx_index", "tx_hash", "token_in", "token_out", "amount_in", "amount_out"]
    s = swaps.select(*key, "log_index", *cols)
    mine = s.join(s.filter(pl.col("tx_hash").is_in(list(arbs))).select(key).unique(), on=key, how="semi")
    mine = mine.filter(pl.col("tx_hash").n_unique().over(key) > 1).sort("block_number", "log_index")
    traded: dict[tuple, list] = defaultdict(list)
    for b, p, f, i in s.join(mine.select(key[:2]).unique(), on=key[:2], how="semi").select(*key, "tx_index").iter_rows():
        traded[b, p].append((i, f))
    found: dict[str, list] = defaultdict(list)
    for (b, p, f), g in mine.group_by(key, maintain_order=True):
        for t in round_trips(g.select(cols).to_dicts(), arbs):
            if t["tx_hash"] in arbs:
                t["victim"] = any(t["opening_index"] < i < t["tx_index"] and x != f for i, x in traded[b, p])
                found[t["tx_hash"]].append(t)
    for h, trips in found.items():
        r = row[h]
        if not any(t["victim"] for t in trips) or not r["gross_profit_eth"]:
            continue
        gain = 0.0  # over every pool where a position was given back, so that losses count too
        for t in trips:
            p_out = price[h].get(t["token_out"]) or 0
            if t["token_in"] == r["start_token"] and r["price_start_wei"]:
                p_out = r["price_start_wei"] * t["rate"]  # the price in the trade itself
            gain += t["gain"] * p_out / 1e18
        if gain <= 0:
            continue
        ratio = gain / r["gross_profit_eth"]
        r["sandwich_loss_ratio"] = max(ratio, r["sandwich_loss_ratio"] or 0)
        if ratio >= SANDWICH_MIN_LOSS:
            first = min((t for t in trips if t["victim"]), key=lambda t: t["opening_index"])
            r.update(classification="sandwich_close", profit_to=None, sandwich_id=first["opening"],
                     sandwich_rule="round_trip")
