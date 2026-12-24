"""Event topic constants must equal keccak256 of their event signatures."""

import pytest
from Crypto.Hash import keccak

from arb_attribution.atomic import TRANSFER_TOPIC
from arb_attribution.pools import ERC6909_TRANSFER_TOPIC, V4_INITIALIZE_TOPIC
from arb_attribution.swaps import PANCAKE_V3_SWAP_TOPIC, V2_SWAP_TOPIC, V3_SWAP_TOPIC, V4_SWAP_TOPIC


def k(sig: str) -> str:
    h = keccak.new(digest_bits=256)
    h.update(sig.encode())
    return "0x" + h.hexdigest()


@pytest.mark.parametrize("const,sig", [
    (V2_SWAP_TOPIC, "Swap(address,uint256,uint256,uint256,uint256,address)"),
    (V3_SWAP_TOPIC, "Swap(address,address,int256,int256,uint160,uint128,int24)"),
    (PANCAKE_V3_SWAP_TOPIC, "Swap(address,address,int256,int256,uint160,uint128,int24,uint128,uint128)"),
    (V4_SWAP_TOPIC, "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)"),
    (V4_INITIALIZE_TOPIC, "Initialize(bytes32,address,address,uint24,int24,address,uint160,int24)"),
    (TRANSFER_TOPIC, "Transfer(address,address,uint256)"),
    (ERC6909_TRANSFER_TOPIC, "Transfer(address,address,address,uint256,uint256)"),
])
def test_topic(const, sig):
    assert const == k(sig)
