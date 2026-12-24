"""Independent check of reports/milestone_3_sample.json.

Receipts and block headers come from two public nodes that are not our RPC provider, and must agree.
Traces (needed only for native ETH) come from RPC_URL: no public node serves enough of them.

Deliberately imports nothing from arb_attribution and does not decode Swap amounts: for each sampled
transaction it builds a balance sheet for every address from token Transfer logs, WETH
Deposit/Withdrawal, ERC-6909 claims on the V4 PoolManager and native ETH calls in the trace.
Native ETH and WETH are one asset. Facts (block, index, gas, fees, payments, pool flow) are compared
with the sample; the balance sheets are printed so that the classification can be judged by hand.

Usage: uv run python scripts/03c_verify_sample.py   (writes data/full/verify/facts.json)
"""

import json
import os
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(".env")
NODES = {
    "publicnode": "https://ethereum-rpc.publicnode.com",
    "mevblocker": "https://rpc.mevblocker.io",
    "own": os.environ["RPC_URL"],  # never printed
}
OUT = Path("data/full/verify")
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
PM = "0x000000000004444c5dc75cb358380d2e3de08a90"
ZERO = "0x" + "0" * 40
T_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
T_DEPOSIT = "0xe1fffcc4923d04b559f4d29a8bfc6cda04eb5b0d3c460751c2402c5c5cc9109c"
T_WITHDRAW = "0x7fcf532c15f0a6db0bd6d0e038bea71d30d808c7d98cb3bf7268a95bf5081b65"
T_CLAIM = "0x1b3d7edb2e9c0b0e7c525b20aaaef0f5940d2ed71663c7d39266ecafac728859"


def rpc(node: str, method: str, params: list) -> dict:
    for attempt in range(5):
        try:
            r = requests.post(
                NODES[node], json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=60
            ).json()
            if r.get("result") is not None:
                return r["result"]
        except (requests.RequestException, ValueError):
            pass
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{method} {params[0]} failed on {node}")


def fetch(tx: str) -> dict:
    f = OUT / f"{tx}.json"
    if f.exists():
        return json.loads(f.read_text())
    rec = rpc("publicnode", "eth_getTransactionReceipt", [tx])
    out = {
        "receipt": rec,
        "receipt2": rpc("mevblocker", "eth_getTransactionReceipt", [tx]),
        "block": rpc("publicnode", "eth_getBlockByNumber", [rec["blockNumber"], False]),
        "trace": rpc("own", "debug_traceTransaction", [tx, {"tracer": "callTracer"}]),
    }
    f.write_text(json.dumps(out))
    return out


def eth_moves(c: dict) -> list[tuple[str, str, int]]:
    if c.get("error"):
        return []
    v = int(c.get("value") or "0x0", 16)
    here = [(c["from"].lower(), c["to"].lower(), v)] if v and c["type"] in (
        "CALL", "CREATE", "CREATE2", "SELFDESTRUCT") else []
    return here + [m for s in c.get("calls", []) for m in eth_moves(s)]


def addr(topic: str) -> str:
    return "0x" + topic[-40:].lower()


def sheet(d: dict) -> tuple[dict, list]:
    """Net change per address per token; ETH and WETH both count as WETH."""
    bal: dict = defaultdict(lambda: defaultdict(int))
    for lg in d["receipt"]["logs"]:
        t, a = lg["topics"], lg["address"].lower()
        if not t:
            continue
        if t[0] == T_TRANSFER and len(t) == 3 and len(lg["data"]) == 66:
            v = int(lg["data"], 16)
            bal[addr(t[1])][a] -= v
            bal[addr(t[2])][a] += v
        elif a == WETH and t[0] == T_DEPOSIT:
            bal[addr(t[1])][WETH] += int(lg["data"], 16)
        elif a == WETH and t[0] == T_WITHDRAW:
            bal[addr(t[1])][WETH] -= int(lg["data"], 16)
        elif a == PM and t[0] == T_CLAIM:
            v, tok = int(lg["data"][-64:], 16), addr(t[3])
            tok = WETH if tok == ZERO else tok
            frm, to = addr(t[1]), addr(t[2])
            # a claim is a liability of the PoolManager to the holder
            bal[PM if frm == ZERO else frm][tok] -= v
            bal[PM if to == ZERO else to][tok] += v
    moves = eth_moves(d["trace"])
    for frm, to, v in moves:
        bal[frm][WETH] -= v
        bal[to][WETH] += v
    bal.pop(WETH, None)  # the WETH contract only holds the ETH behind WETH
    return {a: {t: v for t, v in b.items() if v} for a, b in bal.items() if any(b.values())}, moves


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = json.loads(Path("reports/milestone_3_sample.json").read_text())
    sample = list({r["tx_hash"]: r for r in reversed(rows)}.values())[::-1]  # one row per tx
    with ThreadPoolExecutor(6) as ex:
        data = list(ex.map(fetch, [r["tx_hash"] for r in sample]))
    facts = []
    for r, d in zip(sample, data, strict=True):
        rec, blk = d["receipt"], d["block"]
        bal, moves = sheet(d)
        miner, base = blk["miner"].lower(), int(blk["baseFeePerGas"], 16)
        gas, price = int(rec["gasUsed"], 16), int(rec["effectiveGasPrice"], 16)
        direct = sum(v for _, to, v in moves if to == miner)
        venues = {p for p in r["path_pools"] if len(p) == 42} | (
            {PM} if any(len(p) == 66 for p in r["path_pools"]) else set())
        flow: dict = defaultdict(int)
        for a in venues:
            for t, v in bal.get(a, {}).items():
                flow[t] -= v
        def close(a: float, b: float) -> bool:
            return abs(a - b) <= 1e-9 * max(abs(a), abs(b)) + 1e-15
        keys = ("blockNumber", "transactionIndex", "gasUsed", "effectiveGasPrice", "status")
        checks = {
            "nodes_agree": all(rec[k] == d["receipt2"][k] for k in keys)
            and [x["data"] for x in rec["logs"]] == [x["data"] for x in d["receipt2"]["logs"]],
            "status_ok": int(rec["status"], 16) == 1,
            "block": int(rec["blockNumber"], 16) == r["block_number"],
            "index": int(rec["transactionIndex"], 16) == r["tx_index"],
            "fee_recipient": miner == r["fee_recipient"],
            "priority_fee": close(gas * (price - base) / 1e18, r["priority_fee_eth"]),
            "base_fee": close(gas * base / 1e18, r["base_fee_eth"]),
            "direct_eth": close(direct / 1e18, r["coinbase_eth"]),
        }
        facts.append({"row": r, "checks": checks, "venues": sorted(venues), "miner": miner,
                      "pool_flow": dict(flow), "balances": bal})
    (OUT / "facts.json").write_text(json.dumps(facts))
    for f in facts:
        bad = [k for k, ok in f["checks"].items() if not ok]
        print(f["row"]["tx_hash"][:12], f["row"]["sample_group"], "facts", "ok" if not bad else bad)


if __name__ == "__main__":
    main()
