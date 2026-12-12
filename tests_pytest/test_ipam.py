from __future__ import annotations

import ipaddress
import itertools
import random

import pytest

from lz_agent.ipam import Allocator, IPAMError, IPAMExhausted, find_overlaps


def test_allocation_avoids_reserved_ranges() -> None:
    alloc = Allocator.from_strings("10.0.0.0/16", ["10.0.0.0/17"])
    cidr = alloc.allocate("a", 20)
    assert ipaddress.ip_network(cidr).subnet_of(ipaddress.ip_network("10.0.128.0/17"))


def test_allocation_is_idempotent_per_label() -> None:
    alloc = Allocator.from_strings("10.0.0.0/16")
    assert alloc.allocate("a", 24) == alloc.allocate("a", 24)
    with pytest.raises(IPAMError):
        alloc.allocate("a", 23)


def test_exhaustion_is_reported() -> None:
    alloc = Allocator.from_strings("10.0.0.0/24")
    alloc.allocate("a", 25)
    alloc.allocate("b", 25)
    with pytest.raises(IPAMExhausted):
        alloc.allocate("c", 25)


def test_invalid_cidr_rejected() -> None:
    with pytest.raises(IPAMError):
        Allocator.from_strings("10.0.0.1/16")  # host bits set


@pytest.mark.parametrize("seed", range(25))
def test_property_no_overlaps_and_within_supernet(seed: int) -> None:
    """Property test: random request mixes never produce overlaps or escape the supernet."""
    rng = random.Random(seed)
    alloc = Allocator.from_strings("10.32.0.0/12", ["10.32.0.0/16"])
    reqs = [(f"vpc{i}", rng.choice([20, 21, 22, 24])) for i in range(rng.randint(5, 40))]
    result = alloc.allocate_many(reqs)
    nets = [ipaddress.ip_network(c) for c in result.values()]
    supernet = ipaddress.ip_network("10.32.0.0/12")
    assert all(n.subnet_of(supernet) and not n.overlaps(ipaddress.ip_network("10.32.0.0/16")) for n in nets)
    assert not any(a.overlaps(b) for a, b in itertools.combinations(nets, 2))


def test_find_overlaps_matches_bruteforce() -> None:
    rng = random.Random(7)
    cidrs = []
    for i in range(60):
        raw = f"10.{rng.randint(0, 3)}.{rng.randint(0, 255)}.0/{rng.choice([16, 20, 24])}"
        cidrs.append((f"n{i}", str(ipaddress.ip_network(raw, strict=False))))
    fast = {frozenset((a, b)) for a, _, b, _ in find_overlaps(cidrs)}
    slow = {frozenset((a, b)) for (a, ca), (b, cb) in itertools.combinations(cidrs, 2)
            if ipaddress.ip_network(ca).overlaps(ipaddress.ip_network(cb))}
    assert fast == slow
