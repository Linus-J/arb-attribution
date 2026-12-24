"""Minimal JSON-RPC helper. The URL is read from .env and never printed."""

import os

import requests
from dotenv import load_dotenv


def rpc_url() -> str:
    load_dotenv(".env")
    return os.environ["RPC_URL"]


def call(method: str, params: list):
    url = rpc_url()
    r = requests.post(
        url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=60
    )
    r.raise_for_status()
    j = r.json()
    if "error" in j:
        raise RuntimeError(f"{method}: {j['error']}")
    return j["result"]


def block_timestamp(n: int) -> int:
    return int(call("eth_getBlockByNumber", [hex(n), False])["timestamp"], 16)


def _is_revert(err: dict) -> bool:
    return err.get("code") == 3 or "revert" in str(err.get("message", "")).lower()


def batch(calls: list[tuple[str, list]], size: int = 50, workers: int = 4) -> list:
    """Run JSON-RPC calls in batches; results in order.

    A call that reverts gives None. Any other per-call error is retried (with backoff) and, if it
    still fails, raises, so throttling can never masquerade as "no result".
    """
    import time
    from concurrent.futures import ThreadPoolExecutor

    url = rpc_url()

    def send(items: list[tuple[int, tuple[str, list]]]) -> dict:
        payload = [
            {"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in items
        ]
        r = requests.post(url, json=payload, timeout=120)
        r.raise_for_status()
        out = r.json()
        if isinstance(out, dict):  # whole-batch error
            raise TypeError(f"whole-batch error: {out.get('error')}")
        return {x["id"]: x for x in out}

    def run(chunk: list[tuple[str, list]]) -> list:
        pending = list(enumerate(chunk))
        results: dict[int, object] = {}
        for attempt in range(8):
            try:
                got = send(pending)
            except (requests.RequestException, TypeError, ValueError):
                got = {}
            retry = []
            for i, c in pending:
                x = got.get(i)
                if x is None or ("error" in x and not _is_revert(x["error"])):
                    retry.append((i, c))
                elif "error" in x:
                    results[i] = None
                else:
                    results[i] = x["result"]
            pending = retry
            if not pending:
                return [results[i] for i in range(len(chunk))]
            time.sleep(min(2**attempt, 30))
        raise RuntimeError(f"{len(pending)} calls still failing after retries, e.g. {pending[0]}")

    chunks = [calls[i : i + size] for i in range(0, len(calls), size)]
    with ThreadPoolExecutor(workers) as ex:
        return [x for part in ex.map(run, chunks) for x in part]


MAX_CALLS = 500  # inner calls per multicall; more can run into the provider's limits


def multicalls(items: list[tuple[int, list[tuple[str, str]]]]) -> tuple[list[list], int]:
    """Many contract calls in few eth_call. `items` holds (block, [(contract, calldata)]); the calls see the state at the
    END OF THE BLOCK BEFORE. Returns the answers (words) per item, and the number of eth_call used."""
    from arb_attribution.sizing import MULTICALL, decode_multicall, encode_multicall

    outer, where = [], []
    for k, (n, calls) in enumerate(items):
        for i in range(0, len(calls), MAX_CALLS):
            outer.append(("eth_call", [{"to": MULTICALL, "data": encode_multicall(calls[i : i + MAX_CALLS])}, hex(n - 1)]))
            where.append(k)
    out: list[list] = [[] for _ in items]
    for k, r in zip(where, batch(outer, size=5, workers=6), strict=True):
        assert r is not None, "a multicall failed"
        out[k] += decode_multicall(r)
    return out, len(outer)
