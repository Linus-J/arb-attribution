import json
from pathlib import Path

import pytest

from arb_attribution.swaps import V2_SWAP_TOPIC, V3_SWAP_TOPIC, decode_v2, decode_v3, normalise

T0, T1 = "0x" + "a" * 40, "0x" + "b" * 40


def word(v: int) -> str:
    return format(v % (1 << 256), "064x")


def test_decode_v2_fields_in_order():
    assert decode_v2("0x" + word(1) + word(2) + word(3) + word(4)) == (1, 2, 3, 4)


def test_decode_v3_negative_amount_and_tick():
    data = "0x" + word(1000) + word(-2500) + word(7922816251426433759354395033) + word(55) + word(-203661)
    assert decode_v3(data) == (1000, -2500, 7922816251426433759354395033, 55, -203661)


def test_decode_v3_int256_min_edge():
    assert decode_v3("0x" + word(-(2**255)) + word(0) + word(0) + word(0) + word(0))[0] == -(2**255)


def test_decode_rejects_wrong_length():
    with pytest.raises(ValueError):
        decode_v2("0x" + word(1))


def test_normalise_both_directions():
    assert normalise(100, -90, T0, T1) == (T0, T1, 100, 90)
    assert normalise(-90, 100, T0, T1) == (T1, T0, 100, 90)


@pytest.mark.parametrize("net0,net1", [(0, 0), (5, 5), (-5, -5), (0, 7), (-7, 0)])
def test_normalise_rejects_non_one_way(net0, net1):
    assert normalise(net0, net1, T0, T1) is None


def test_v2_flash_swap_nets_to_one_way():
    # amount0In 100 and amount0Out 10 nets to +90 token0 in; amount1Out 50
    a0i, a1i, a0o, a1o = decode_v2("0x" + word(100) + word(0) + word(10) + word(50))
    assert normalise(a0i - a0o, a1i - a1o, T0, T1) == (T0, T1, 90, 50)


FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "swaps_real.json").read_text())


@pytest.mark.parametrize("fx", FIXTURES, ids=lambda f: f"{f['venue']}-{f['tx_hash'][:10]}")
def test_real_swaps_match_transfer_logs(fx):
    """Expected amounts come from the ERC20 Transfer logs of the same transaction, not from the decoder."""
    if fx["topic0"] == V2_SWAP_TOPIC:
        a0i, a1i, a0o, a1o = decode_v2(fx["data"])
        net0, net1 = a0i - a0o, a1i - a1o
    else:
        assert fx["topic0"] == V3_SWAP_TOPIC
        net0, net1, *_ = decode_v3(fx["data"])
    token_in, token_out, amt_in, amt_out = normalise(net0, net1, fx["token0"], fx["token1"])
    assert token_in == fx["expected_token_in"]
    assert token_out == fx["expected_token_out"]
    assert [amt_in] == fx["expected_amount_in"]
    assert [amt_out] == fx["expected_amount_out"]
