"""Network agent: requirement + discovered inventory -> network plan.

AWS Transform performs discovery and source-network translation (e.g. VMware
NSX -> hub-and-spoke). It is reached through the ``TransformAdapter`` port so
that (a) the pipeline can be tested offline, and (b) an AWS Transform API change
is absorbed by one adapter (risk R5). Address allocation is always done by the
deterministic IPAM allocator, never by a model.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Protocol

from ..ipam import Allocator


class TransformAdapter(Protocol):
    """Port for AWS Transform network-migration output."""

    def discovered_onprem_cidrs(self) -> list[str]: ...


class StaticInventory:
    """Adapter used when Transform output is supplied as a file or in tests."""

    def __init__(self, cidrs: list[str]) -> None:
        self._cidrs = cidrs

    @classmethod
    def from_csv(cls, path: Path) -> StaticInventory:
        """Read a Transform/RVTools-style export with a ``cidr`` column."""
        with path.open(newline="", encoding="utf-8") as fh:
            return cls([row["cidr"].strip() for row in csv.DictReader(fh) if row.get("cidr")])

    def discovered_onprem_cidrs(self) -> list[str]:
        return list(self._cidrs)


SHARED_PREFIX = 24


def plan_network(
    req: dict[str, Any], partial_design: dict[str, Any], transform: TransformAdapter | None = None
) -> dict[str, Any]:
    net = req["network"]
    onprem = sorted(set(net.get("onprem_cidrs", [])) | set(transform.discovered_onprem_cidrs() if transform else []))
    alloc = Allocator.from_strings(net["supernet"], onprem)
    prefixes = net["prefix_by_environment"]

    requests: list[tuple[str, int]] = []
    roles: dict[str, tuple[str, str]] = {}  # vpc name -> (account, role)
    hub = net["topology"] == "hub_spoke"
    if hub and net.get("inspection", True):
        requests.append(("inspection", SHARED_PREFIX))
        roles["inspection"] = ("network", "inspection")
    if hub and net.get("centralized_egress", True):
        requests.append(("egress", SHARED_PREFIX))
        roles["egress"] = ("network", "egress")
    requests.append(("shared-services", 22))
    roles["shared-services"] = ("shared-services", "shared-services")
    for acct in partial_design["accounts"]:
        if acct["kind"] == "workload":
            vpc = f"{acct['name']}-vpc"
            requests.append((vpc, int(prefixes.get(acct["environment"], 22))))
            roles[vpc] = (acct["name"], "workload")

    allocations = alloc.allocate_many(requests)
    vpcs = [
        {"name": name, "account": roles[name][0], "cidr": allocations[name],
         "role": roles[name][1], "attach_to_tgw": hub}
        for name, _ in requests
    ]
    return {
        "topology": net["topology"],
        "supernet": net["supernet"],
        "transit_gateway_asn": 64512 if hub else None,
        "inspection": bool(hub and net.get("inspection", True)),
        "centralized_egress": bool(hub and net.get("centralized_egress", True)),
        "hybrid_connectivity": net.get("hybrid_connectivity", "none"),
        "onprem_cidrs": onprem,
        "vpcs": vpcs,
    }
