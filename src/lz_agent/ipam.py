"""Deterministic IP address planning.

LLMs are unreliable at CIDR arithmetic, so address allocation is never delegated
to a model. The Network agent calls this module; the SecOps auditor re-checks
its output independently (defence in depth).
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from dataclasses import dataclass, field

Network = ipaddress.IPv4Network


class IPAMError(ValueError):
    """Base class for address-planning failures."""


class IPAMExhausted(IPAMError):
    """No free block of the requested size remains in the supernet."""


def parse(cidr: str) -> Network:
    try:
        return ipaddress.IPv4Network(cidr, strict=True)
    except ValueError as exc:
        raise IPAMError(f"invalid CIDR {cidr!r}: {exc}") from exc


def find_overlaps(cidrs: Iterable[tuple[str, str]]) -> list[tuple[str, str, str, str]]:
    """Return every overlapping pair as ``(label_a, cidr_a, label_b, cidr_b)``.

    Sort-and-sweep: O(n log n) instead of O(n^2) pairwise comparison.
    """
    items = sorted(((parse(c), label, c) for label, c in cidrs), key=lambda t: int(t[0].network_address))
    overlaps: list[tuple[str, str, str, str]] = []
    active: list[tuple[Network, str, str]] = []
    for net, label, raw in items:
        active = [a for a in active if int(a[0].broadcast_address) >= int(net.network_address)]
        overlaps.extend((a[1], a[2], label, raw) for a in active)
        active.append((net, label, raw))
    return overlaps


@dataclass
class Allocator:
    """First-fit allocator over a supernet with reserved (e.g. on-prem) ranges."""

    supernet: Network
    reserved: list[Network] = field(default_factory=list)
    _allocated: dict[str, Network] = field(default_factory=dict)

    @classmethod
    def from_strings(cls, supernet: str, reserved: Iterable[str] = ()) -> Allocator:
        return cls(parse(supernet), [parse(r) for r in reserved])

    @property
    def allocations(self) -> dict[str, str]:
        return {k: str(v) for k, v in self._allocated.items()}

    def _taken(self) -> list[Network]:
        return [*self.reserved, *self._allocated.values()]

    def allocate(self, label: str, prefix: int) -> str:
        """Allocate a ``/prefix`` block for ``label``. Idempotent per label."""
        if label in self._allocated:
            existing = self._allocated[label]
            if existing.prefixlen != prefix:
                raise IPAMError(f"{label} already allocated as {existing}, cannot re-size to /{prefix}")
            return str(existing)
        if prefix < self.supernet.prefixlen:
            raise IPAMError(f"/{prefix} is larger than supernet {self.supernet}")
        taken = self._taken()
        for candidate in self.supernet.subnets(new_prefix=prefix):
            if not any(candidate.overlaps(t) for t in taken):
                self._allocated[label] = candidate
                return str(candidate)
        raise IPAMExhausted(f"no free /{prefix} left in {self.supernet} for {label}")

    def allocate_many(self, requests: Iterable[tuple[str, int]]) -> dict[str, str]:
        """Allocate largest blocks first to reduce fragmentation; stable for equal sizes."""
        ordered = sorted(requests, key=lambda r: (r[1], r[0]))
        return {label: self.allocate(label, prefix) for label, prefix in ordered}
