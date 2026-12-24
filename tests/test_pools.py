import polars as pl
import pytest

from arb_attribution import traces
from arb_attribution.pools import fork_venue, infer_tokens, transfer_match
from arb_attribution.pricing import extend_prices

A, B = "0xaa", "0xbb"


def test_swap_backed_by_exact_transfers():
    assert transfer_match({"t": [(100, -90)]}, {"t": [(A, 100), (B, -90)]}, A, B) == 1


def test_liquidity_or_protocol_fee_in_the_same_transaction_does_not_matter():
    # 0x44b7fbd4 pools send a fee out with each swap; others get liquidity added around the swap
    assert transfer_match({"t": [(100, -90)]}, {"t": [(A, 100), (B, -90), (A, -3), (B, 500)]}, A, B) == 1


def test_transfer_tax_split_over_two_transfers():
    assert transfer_match({"t": [(100, -90)]}, {"t": [(A, 100), (B, -89), (B, -1)]}, A, B) == 1


def test_event_without_transfers_is_not_backed():
    events = {"t": [(100, -90)], "u": [(5, -4)]}
    assert transfer_match(events, {"t": [(A, 100)], "u": [(A, 5), (B, -4)]}, A, B) == 0.5
    assert transfer_match(events, {}, A, B) == 0


def test_one_transfer_cannot_back_two_swaps():
    assert transfer_match({"t": [(100, -90), (100, -90)]}, {"t": [(A, 100), (B, -90)]}, A, B) == 0


def test_infer_tokens():
    assert infer_tokens({B: 322, A: 321, "0xcc": 4}) == (A, B)
    assert infer_tokens({A: 2}) is None


def test_fork_venue():
    assert fork_venue("0xf4fd2e6c5b60") == "fork_f4fd2e6c" and fork_venue(None) == "fork_nofactory"


def test_fallback_prices_only_fill_gaps():
    def table(rows):
        return pl.DataFrame(rows, schema=["token", "block_number", "price"], orient="row")

    out = extend_prices(table([(A, 1, 2.0)]), table([(A, 2, 99.0), (B, 1, 3.0)]))
    assert out.rows() == [(A, 1, 2.0), (B, 1, 3.0)]


def test_traces_are_never_fetched_without_being_asked(tmp_path, monkeypatch):
    def no_rpc(*a, **k):
        raise AssertionError("paid RPC call")

    monkeypatch.setattr(traces, "batch", no_rpc)
    assert traces.native_transfers_for(["0x1"], tmp_path / "t") == ({}, {"0x1"})
    with pytest.raises(AssertionError):
        traces.native_transfers_for(["0x1"], tmp_path / "t", fetch=True)
