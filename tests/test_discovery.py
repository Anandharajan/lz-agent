"""Offline tests for the read-only discovery script (fake EC2 client; no AWS, no boto3)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import discover_inventory as d

from lz_agent.workflow import READY, parse_inventory, run_attempt


class FakeEC2:
    """Implements only the read-only calls the script uses."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def can_paginate(self, op: str) -> bool:
        return False

    def describe_vpcs(self) -> dict[str, Any]:
        self.calls.append("describe_vpcs")
        return {"Vpcs": [
            {"VpcId": "vpc-1", "Tags": [{"Key": "Name", "Value": "legacy-core"}],
             "CidrBlockAssociationSet": [{"CidrBlock": "10.42.0.0/24", "CidrBlockState": {"State": "associated"}},
                                         {"CidrBlock": "10.42.8.0/22", "CidrBlockState": {"State": "disassociated"}}]},
            {"VpcId": "vpc-2", "CidrBlockAssociationSet": [{"CidrBlock": "10.42.3.0/24",
                                                             "CidrBlockState": {"State": "associated"}}]}]}

    def describe_vpn_connections(self) -> dict[str, Any]:
        self.calls.append("describe_vpn_connections")
        return {"VpnConnections": [{"VpnConnectionId": "vpn-1", "Routes": [
            {"DestinationCidrBlock": "192.168.0.0/16", "State": "available"},
            {"DestinationCidrBlock": "172.16.0.0/12", "State": "deleted"}]}]}

    def describe_transit_gateway_route_tables(self) -> dict[str, Any]:
        self.calls.append("describe_transit_gateway_route_tables")
        return {"TransitGatewayRouteTables": [{"TransitGatewayRouteTableId": "tgw-rtb-1"}]}

    def search_transit_gateway_routes(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("search_transit_gateway_routes")
        return {"Routes": [{"DestinationCidrBlock": "0.0.0.0/0"}, {"DestinationCidrBlock": "10.42.0.0/24"}]}


class DiscoveryTests(unittest.TestCase):
    def test_only_read_only_calls_and_expected_ranges(self) -> None:
        fake = FakeEC2()
        rows = d.discover_region(lambda svc, reg: fake, "111122223333", "ap-south-1")
        self.assertTrue(all(c.startswith(("describe_", "search_")) for c in fake.calls))
        final, skipped = d.normalize(rows)
        self.assertEqual([r["cidr"] for r in final], ["10.42.0.0/24", "10.42.3.0/24", "192.168.0.0/16"])
        self.assertIn("legacy-core", final[0]["description"])     # first description wins on duplicates
        self.assertIn("default route 0.0.0.0/0 ignored", skipped)

    def test_exported_csv_feeds_the_workflow(self) -> None:
        fake = FakeEC2()
        final, _ = d.normalize(d.discover_region(lambda svc, reg: fake, "111122223333", "ap-south-1"))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "inv.csv"
            d.write_csv(final, out)
            text = out.read_text(encoding="utf-8")
            self.assertEqual(len(parse_inventory(text)), 3)
            a = run_attempt({"request_text": "Create Finance dev and prod accounts in ap-south-1.",
                             "supernet": "10.42.0.0/16", "vpc_prefix": "24", "inventory_csv": text}, Path(tmp))
            self.assertEqual(a.status, READY)
            cidrs = [line for line in a.read("proposal/network.json").splitlines() if '"cidr": "10.42.' in line]
            # 10.42.0.0/24 and 10.42.3.0/24 are occupied -> dev 10.42.1.0/24, prod 10.42.2.0/24
            self.assertTrue(any("10.42.1.0/24" in c for c in cidrs) and any("10.42.2.0/24" in c for c in cidrs))


if __name__ == "__main__":
    unittest.main()
