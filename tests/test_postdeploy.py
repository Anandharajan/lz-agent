"""W4/W5/W6: deployment status, verification, SCP enforcement probes and Prowler parsing (fake AWS)."""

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
from lz_agent.agentic.publisher import app_jwt, approve_and_publish
from lz_agent.postdeploy import VERIFICATION_FAILED, VERIFIED, classify, parse_prowler_ocsf, post_deploy

INVENTORY = (ROOT / "examples" / "finance_inventory.csv").read_text(encoding="utf-8")
SCP_MSG = "User is not authorized to perform this operation with an explicit deny in a service control policy"


class AwsError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.response = {"Error": {"Code": code, "Message": message or code}}


class FakeOrg:
    def __init__(self, accounts: list[dict[str, Any]]) -> None:
        self.accounts = accounts

    def can_paginate(self, op: str) -> bool:
        return False

    def list_accounts(self, **kw: Any) -> dict[str, Any]:
        return {"Accounts": [{"Id": a["id"], "Name": a["name"], "Email": a["email"], "Status": "ACTIVE"} for a in self.accounts]}

    def list_parents(self, ChildId: str) -> dict[str, Any]:
        return {"Parents": [{"Id": f"ou-{ChildId}", "Type": "ORGANIZATIONAL_UNIT"}]}

    def describe_organizational_unit(self, OrganizationalUnitId: str) -> dict[str, Any]:
        acct = next(a for a in self.accounts if f"ou-{a['id']}" == OrganizationalUnitId)
        return {"OrganizationalUnit": {"Name": acct["ou"]}}

    def list_tags_for_resource(self, ResourceId: str, **kw: Any) -> dict[str, Any]:
        tags = next(a for a in self.accounts if a["id"] == ResourceId)["tags"]
        return {"Tags": [{"Key": k, "Value": v} for k, v in tags.items()]}


class FakeEc2:
    def __init__(self, region: str, cidrs: list[str], enforced: bool, governed: str) -> None:
        self.region, self.cidrs, self.enforced, self.governed = region, cidrs, enforced, governed

    def can_paginate(self, op: str) -> bool:
        return False

    def describe_vpcs(self, **kw: Any) -> dict[str, Any]:
        return {"Vpcs": [{"CidrBlockAssociationSet": [{"CidrBlock": c, "CidrBlockState": {"State": "associated"}}]}
                         for c in self.cidrs]}

    def describe_subnets(self, **kw: Any) -> dict[str, Any]:
        return {"Subnets": [{"SubnetId": "subnet-1"}]}

    def describe_availability_zones(self, DryRun: bool) -> None:
        assert DryRun is True
        if self.region != self.governed and self.enforced:
            raise AwsError("UnauthorizedOperation", SCP_MSG)
        raise AwsError("DryRunOperation")

    def create_internet_gateway(self, DryRun: bool) -> None:
        assert DryRun is True
        raise AwsError("UnauthorizedOperation", SCP_MSG) if self.enforced else AwsError("DryRunOperation")

    def run_instances(self, **kw: Any) -> None:
        assert kw["DryRun"] is True  # probes must never create resources
        imdsv2 = kw.get("MetadataOptions", {}).get("HttpTokens") == "required"
        if self.enforced and not imdsv2:
            raise AwsError("UnauthorizedOperation", SCP_MSG)
        raise AwsError("DryRunOperation")


class FakeSsm:
    def get_parameter(self, Name: str) -> dict[str, Any]:
        return {"Parameter": {"Value": "ami-0123456789abcdef0"}}


class FakeTrail:
    def __init__(self, enforced: bool) -> None:
        self.enforced = enforced

    def stop_logging(self, Name: str) -> None:
        assert Name == "lz-agent-probe-nonexistent"
        raise AwsError("AccessDeniedException", SCP_MSG) if self.enforced else AwsError("TrailNotFoundException")


class PostDeploy(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="lz-post-"))
        runner = AgentRunner(None, self.root)
        s = runner.start("Create Finance dev and prod accounts in ap-south-1 using 10.42.0.0/16", INVENTORY)
        self.assertEqual(s.status, "READY_FOR_REVIEW", s.outcome)
        self.session = approve_and_publish(s.session_id, self.root, "Reviewer", env={})
        tags = {"CostCenter": "finance", "DataClassification": "internal", "Environment": "dev", "Owner": "x"}
        self.world = [
            {"id": "111111111111", "name": "finance-dev", "email": "aws+finance-dev@example.com", "ou": "Finance-NonProd",
             "tags": tags, "cidrs": ["10.42.1.0/24"]},
            {"id": "222222222222", "name": "finance-prod", "email": "aws+finance-prod@example.com", "ou": "Finance-Prod",
             "tags": tags, "cidrs": ["10.42.2.0/24"]},
        ]

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def factories(self, enforced: bool = True) -> tuple[Any, Any]:
        org = FakeOrg(self.world)

        def client_for(service: str, region: str | None = None) -> Any:
            assert service == "organizations"
            return org

        def account_client_for(account_id: str, purpose: str) -> Any:
            cidrs = next(a["cidrs"] for a in self.world if a["id"] == account_id)

            def make(service: str, region: str | None = None) -> Any:
                if service == "ec2":
                    return FakeEc2(region or "ap-south-1", cidrs, enforced, "ap-south-1")
                if service == "ssm":
                    return FakeSsm()
                if service == "cloudtrail":
                    return FakeTrail(enforced)
                raise AssertionError(service)
            return make
        return client_for, account_client_for

    @staticmethod
    def prowler(critical: int = 0) -> Any:
        def runner(cmd: list[str], **kw: Any) -> Any:
            out = Path(cmd[cmd.index("--output-directory") + 1])
            acct = cmd[cmd.index("--output-filename") + 1]
            findings = [{"status_code": "PASS", "severity": "High", "finding_info": {"title": "ok"}}] * 5
            findings += [{"status_code": "FAIL", "severity": "Critical", "finding_info": {"title": "root MFA"}}] * critical
            findings += [{"status_code": "FAIL", "severity": "Low", "finding_info": {"title": "minor"}}]
            (out / f"{acct}.ocsf.json").write_text(json.dumps(findings))
            assert "--compliance" in cmd and "cis_4.0_aws" in cmd
            return type("P", (), {"returncode": 3, "stderr": ""})()
        return runner

    def test_verified_end_to_end(self) -> None:
        client_for, account_client_for = self.factories(enforced=True)
        s = post_deploy(self.session.session_id, self.root, client_for, account_client_for, env={},
                        prowler_runner=self.prowler())
        report = (s.directory(self.root) / "agent" / "post_deploy.json").read_text()
        self.assertEqual(s.status, VERIFIED, report[:2000])
        evidence = (s.directory(self.root) / "agent" / "EVIDENCE.md").read_text()
        self.assertIn("Verdict: VERIFIED", evidence)
        self.assertIn("explicit deny in a service control policy", evidence)
        self.assertIn("not a certification", evidence)
        self.assertTrue(all(c["enforcement_tested"] for c in s.state["design"]["controls"]))

    def test_unenforced_guardrail_fails_verification(self) -> None:
        client_for, account_client_for = self.factories(enforced=False)
        s = post_deploy(self.session.session_id, self.root, client_for, account_client_for, env={}, prowler_runner=None)
        self.assertEqual(s.status, VERIFICATION_FAILED)
        report = json.loads((s.directory(self.root) / "agent" / "post_deploy.json").read_text())
        failed = {p["probe"] for a in report["accounts"] for p in a["enforcement"] if not p["passed"]}
        self.assertIn("CreateInternetGateway", failed)
        self.assertIn("StopLogging on a non-existent trail", failed)

    def test_missing_accounts_and_critical_findings(self) -> None:
        self.world = self.world[:1]
        client_for, account_client_for = self.factories(enforced=True)
        s = post_deploy(self.session.session_id, self.root, client_for, account_client_for, env={},
                        prowler_runner=self.prowler(critical=2))
        self.assertEqual(s.status, VERIFICATION_FAILED)
        report = json.loads((s.directory(self.root) / "agent" / "post_deploy.json").read_text())
        prod = next(a for a in report["accounts"] if a["account"] == "finance-prod")
        self.assertEqual(prod["status"]["state"], "not created yet")
        dev = next(a for a in report["accounts"] if a["account"] == "finance-dev")
        self.assertEqual(dev["compliance"]["critical_failures"], 2)

    def test_requires_approved_session(self) -> None:
        s = AgentRunner(None, self.root).start("Create Finance dev and prod accounts in ap-south-1", INVENTORY)
        client_for, account_client_for = self.factories()
        with self.assertRaises(ValueError):
            post_deploy(s.session_id, self.root, client_for, account_client_for, env={}, prowler_runner=None)


class Units(unittest.TestCase):
    def test_classify(self) -> None:
        self.assertEqual(classify(AwsError("DryRunOperation"))[0], "allowed")
        self.assertEqual(classify(AwsError("TrailNotFoundException"))[0], "not-enforced")
        self.assertEqual(classify(AwsError("UnauthorizedOperation", SCP_MSG)),
                         ("denied", "explicit deny in a service control policy"))
        self.assertEqual(classify(AwsError("Throttling"))[0], "error")
        self.assertEqual(classify(None)[0], "error")

    def test_parse_prowler(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "x.ocsf.json"
            f.write_text(json.dumps([{"status_code": "FAIL", "severity": "critical", "finding_info": {"title": "a"}},
                                     {"status_code": "PASS", "severity": "low"}, {"status_code": "MANUAL"}]))
            r = parse_prowler_ocsf([f])
        self.assertEqual((r["total"], r["pass"], r["fail"], r["manual"], r["critical_failures"]), (3, 1, 1, 1, 1))

    @unittest.skipUnless(__import__("importlib.util").util.find_spec("cryptography"), "cryptography not installed")
    def test_github_app_jwt_is_valid_rs256(self) -> None:
        import base64

        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding, rsa
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        token = app_jwt("12345", pem, now=1_800_000_000)
        header, payload, sig = token.split(".")
        pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
        claims = json.loads(base64.urlsafe_b64decode(pad(payload)))
        self.assertEqual((claims["iss"], claims["exp"] - claims["iat"]), ("12345", 600))
        key.public_key().verify(base64.urlsafe_b64decode(pad(sig)), f"{header}.{payload}".encode(),
                                padding.PKCS1v15(), hashes.SHA256())  # raises if invalid


if __name__ == "__main__":
    unittest.main()
