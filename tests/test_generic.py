"""W1/W3: organization profiles, multi-BU, brownfield reuse, read-only org discovery, artifact import."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lz_agent.agentic.agent import AgentRunner
from lz_agent.agentic.session import READY
from lz_agent.aws_readers import read_org_snapshot
from lz_agent.contracts import ContractViolation
from lz_agent.netimport import ArtifactError, extract_ranges
from lz_agent.profile import DEMO_PROFILE, OrgSnapshot, load_profile, make_profile
from lz_agent.workflow import BLOCKED, run_attempt
from lz_agent.workflow import READY as MANUAL_READY

INVENTORY = (ROOT / "examples" / "finance_inventory.csv").read_text(encoding="utf-8")
ACME = load_profile(ROOT / "examples" / "profiles-acme.json")
ART = ROOT / "examples" / "artifacts"


class Tmp(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="lz-generic-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


class Profiles(Tmp):
    def test_profile_validation(self) -> None:
        with self.assertRaises(ContractViolation):
            make_profile({"schema_version": "1.0", "org_name": "Bad Name", "email_domain": "x.com"})
        with self.assertRaises(ContractViolation):
            make_profile({"schema_version": "1.0", "org_name": "ok", "email_domain": "x.com", "ou_strategy": "random"})
        self.assertTrue(DEMO_PROFILE.uses_example_values)

    def test_acme_multi_bu_naming_sizes_and_compliance(self) -> None:
        a = run_attempt({"request_text": "Create finance and payments dev and prod accounts in ap-south-1",
                         "supernet": "10.42.0.0/16", "inventory_csv": INVENTORY}, self.root, profile=ACME)
        self.assertEqual(a.status, MANUAL_READY, a.issues)
        design = json.loads(a.read("proposal/design.json"))
        self.assertEqual([x["name"] for x in design["accounts"]],
                         ["acme-finance-dev", "acme-finance-prod", "acme-payments-dev", "acme-payments-prod"])
        self.assertEqual(design["accounts"][0]["email"], "aws-finance-dev@acme.example.com")
        self.assertIn("PciControls", [c["name"] for c in design["controls"] if c["selected"]])
        net = json.loads(a.read("proposal/network.json"))
        sizes = {v["account"]: v["prefix"] for v in net["vpcs"]}
        self.assertEqual((sizes["acme-finance-prod"], sizes["acme-finance-dev"]), (22, 24))
        req_tf = a.read("proposal/account-requests/acme-finance-dev.tf")
        self.assertNotIn("EXAMPLE VALUES", req_tf)  # real domain: no example banner
        self.assertIn("payments", a.read("proposal/REVIEW.md"))

    def test_demo_profile_still_rejects_two_bus(self) -> None:
        a = run_attempt({"request_text": "Create finance and hr dev accounts", "supernet": "10.42.0.0/16",
                         "inventory_csv": INVENTORY, "region": "ap-south-1"}, self.root)
        self.assertEqual({i["code"] for i in a.issues}, {"REQ-AMBIGUOUS"})

    def test_env_ou_strategy(self) -> None:
        prof = make_profile({**ACME.raw, "ou_strategy": "env"})
        a = run_attempt({"request_text": "Create finance dev and prod accounts", "supernet": "10.42.0.0/16",
                         "inventory_csv": INVENTORY}, self.root, profile=prof)
        self.assertEqual(a.status, MANUAL_READY, a.issues)
        design = json.loads(a.read("proposal/design.json"))
        self.assertEqual({o["name"] for o in design["organizational_units"]}, {"NonProd", "Prod"})


class Brownfield(Tmp):
    def test_existing_ou_is_reused_with_aft_id_format(self) -> None:
        org = OrgSnapshot(ous={"Finance-Prod": "ou-ab12-cd34ef56", "Workloads": "ou-ab12-00000000"}, source="test")
        a = run_attempt({"request_text": "Create finance dev and prod accounts", "supernet": "10.42.0.0/16",
                         "inventory_csv": INVENTORY}, self.root, profile=ACME, org=org)
        self.assertEqual(a.status, MANUAL_READY, a.issues)
        tf = a.read("proposal/account-requests/acme-finance-prod.tf")
        self.assertIn('"Finance-Prod (ou-ab12-cd34ef56)"', tf)
        review = a.read("proposal/REVIEW.md")
        self.assertIn("Existing OUs reused: Finance-Prod (ou-ab12-cd34ef56)", review)
        self.assertIn("New OUs (under existing `Workloads`): Finance-NonProd", review)

    def test_existing_account_blocks_proposal(self) -> None:
        org = OrgSnapshot(accounts=[{"name": "acme-finance-prod", "email": "x@y.com", "id": "111111111111"}])
        a = run_attempt({"request_text": "Create finance dev and prod accounts", "supernet": "10.42.0.0/16",
                         "inventory_csv": INVENTORY}, self.root, profile=ACME, org=org)
        self.assertEqual((a.status, {i["code"] for i in a.issues}), (BLOCKED, {"ORG-ACCOUNT-EXISTS"}))

    def test_read_org_snapshot_read_only_calls(self) -> None:
        calls: list[str] = []

        class FakeOrg:
            def can_paginate(self, op: str) -> bool:
                return False

            def list_roots(self, **kw: Any) -> dict[str, Any]:
                calls.append("list_roots")
                return {"Roots": [{"Id": "r-1"}]}

            def list_organizational_units_for_parent(self, ParentId: str, **kw: Any) -> dict[str, Any]:
                calls.append("list_organizational_units_for_parent")
                tree = {"r-1": [{"Id": "ou-w", "Name": "Workloads"}], "ou-w": [{"Id": "ou-fp", "Name": "Finance-Prod"}]}
                return {"OrganizationalUnits": tree.get(ParentId, [])}

            def list_accounts(self, **kw: Any) -> dict[str, Any]:
                calls.append("list_accounts")
                if not kw.get("NextToken"):
                    return {"Accounts": [{"Id": "1", "Name": "a", "Email": "a@x"}], "NextToken": "t"}
                return {"Accounts": [{"Id": "2", "Name": "b", "Email": "b@x"}]}

        snap = read_org_snapshot(lambda svc, *a, **k: FakeOrg())
        self.assertEqual(snap.ous, {"Workloads": "ou-w", "Finance-Prod": "ou-fp"})
        self.assertEqual([x["id"] for x in snap.accounts], ["1", "2"])  # pagination followed
        self.assertTrue(all(c.startswith("list_") for c in calls))


class ArtifactImport(Tmp):
    def test_formats(self) -> None:
        lza = [r["cidr"] for r in extract_ranges((ART / "lza-network-config.yaml").read_text(), "lza")]
        cfn = [r["cidr"] for r in extract_ranges((ART / "cfn-network.json").read_text(), "cfn")]
        tf = [r["cidr"] for r in extract_ranges((ART / "terraform-network.tf").read_text(), "tf")]
        self.assertEqual(lza, ["10.42.3.0/24", "10.42.3.0/26", "10.42.4.0/24", "10.42.5.0/24"])
        self.assertEqual(cfn, ["10.42.6.0/24", "10.42.6.0/25", "10.42.7.0/24"])
        self.assertEqual(tf, ["10.42.8.0/24", "10.42.8.0/26"])
        with self.assertRaises(ArtifactError):
            extract_ranges("nothing here", "empty")

    def test_agent_imports_artifacts_and_avoids_them(self) -> None:
        artifacts = {"lza.yaml": (ART / "lza-network-config.yaml").read_text(),
                     "cfn.json": (ART / "cfn-network.json").read_text()}
        s = AgentRunner(None, self.root).start(
            "Create Finance dev and prod accounts in ap-south-1 using 10.42.0.0/16", INVENTORY, artifacts=artifacts)
        self.assertEqual(s.status, READY, s.outcome)
        tools = [e["name"] for e in s.trace if e["kind"] == "tool" and e.get("name")]
        self.assertEqual(tools[:2], ["import_network_artifact", "import_network_artifact"])
        net = json.loads((s.directory(self.root) / "proposal" / "network.json").read_text())
        # Occupied: 10.42.0/24 (inventory) and 10.42.3-7.x (artifacts); 10.42.1/24 and 10.42.2/24 stay free.
        self.assertEqual([v["cidr"] for v in net["vpcs"]], ["10.42.1.0/24", "10.42.2.0/24"])
        occupied = {r["cidr"] for r in net["inventory"]}
        self.assertTrue({"10.42.3.0/24", "10.42.6.0/24"} <= occupied)

    def test_agent_uses_org_reader_and_profile(self) -> None:
        reader_calls = []

        def reader() -> OrgSnapshot:
            reader_calls.append(1)
            return OrgSnapshot(ous={"Finance-NonProd": "ou-zz99-11112222"}, source="fake")

        s = AgentRunner(None, self.root, profile=ACME, org_reader=reader).start(
            "Create finance dev accounts using 10.42.0.0/16", INVENTORY)
        self.assertEqual(s.status, READY, s.outcome)
        self.assertEqual(reader_calls, [1])
        tf = (s.directory(self.root) / "proposal" / "account-requests" / "acme-finance-dev.tf").read_text()
        self.assertIn("Finance-NonProd (ou-zz99-11112222)", tf)


if __name__ == "__main__":
    unittest.main()
