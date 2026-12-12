"""Acceptance tests for the two-day brief (standard-library unittest only).

Run:  python -m unittest discover -s tests -p "test_*.py" -v
Each test class maps to one acceptance criterion in ACCEPTANCE_REPORT.md.
"""

from __future__ import annotations

import copy
import http.client
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lz_agent import contracts
from lz_agent.web import FINANCE_REQUEST, make_server
from lz_agent.workflow import (
    BLOCKED,
    DETERMINISTIC_FILES,
    NEEDS_INPUT,
    READY,
    REJECTED,
    audit_proposal,
    run_attempt,
    safe_run_file,
)

INVENTORY = (ROOT / "examples" / "finance_inventory.csv").read_text(encoding="utf-8")
BASE = {"request_text": FINANCE_REQUEST, "vpc_prefix": "24", "inventory_csv": INVENTORY}
FINANCE = {**BASE, "supernet": "10.42.0.0/16"}


class TempDirCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="lz-at-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def codes(self, attempt) -> set[str]:  # type: ignore[no-untyped-def]
        return {i["code"] for i in attempt.issues}


class AT01Clarification(TempDirCase):
    def test_missing_supernet_asks_specific_question_and_publishes_nothing(self) -> None:
        a = run_attempt(BASE, self.tmp)
        self.assertEqual(a.status, NEEDS_INPUT)
        self.assertEqual(list(a.questions), ["network.supernet"])
        self.assertIn("CIDR", a.questions["network.supernet"])
        self.assertFalse((a.run_dir / "proposal").exists())
        self.assertFalse(any(f.startswith("proposal/") for f in a.files))

    def test_supplying_supernet_resumes_with_prior_answers_intact(self) -> None:
        first = run_attempt(BASE, self.tmp)
        self.assertEqual((first.resolved["business_unit"], first.resolved["environments"], first.resolved["region"]),
                         ("finance", "dev, prod", "ap-south-1"))
        second = run_attempt({**first.resolved, "supernet": "10.42.0.0/16"}, self.tmp)
        self.assertEqual(second.status, READY)
        req = json.loads(second.read("proposal/requirement.json"))
        self.assertEqual(req["business_units"][0]["name"], "finance")
        self.assertEqual(req["business_units"][0]["environments"], ["dev", "prod"])
        self.assertEqual(req["home_region"], "ap-south-1")
        self.assertNotEqual(first.run_dir, second.run_dir)


class AT02SuccessfulProposal(TempDirCase):
    def setUp(self) -> None:
        super().setUp()
        self.a = run_attempt(FINANCE, self.tmp)
        self.assertEqual(self.a.status, READY, self.a.issues)

    def test_exactly_two_unique_workload_requests(self) -> None:
        reqs = [f for f in self.a.files if f.startswith("proposal/account-requests/")]
        self.assertEqual(sorted(reqs), ["proposal/account-requests/finance-dev.tf",
                                        "proposal/account-requests/finance-prod.tf"])
        for f in reqs:
            body = self.a.read(f)
            self.assertIn("PROPOSED", body)
            self.assertIn("example.com", body)  # clearly marked example e-mail / SSO values
        design = json.loads(self.a.read("proposal/design.json"))
        self.assertEqual({a["name"]: a["ou"] for a in design["accounts"]},
                         {"finance-dev": "Finance-NonProd", "finance-prod": "Finance-Prod"})
        self.assertIn("log-archive", {d["name"] for d in design["foundation_dependencies"]})

    def test_expected_cidrs_in_documented_order(self) -> None:
        net = json.loads(self.a.read("proposal/network.json"))
        self.assertEqual([(v["environment"], v["cidr"]) for v in net["vpcs"]],
                         [("dev", "10.42.1.0/24"), ("prod", "10.42.2.0/24")])
        self.assertIn("Skipped: 10.42.0.0/24", net["vpcs"][0]["reason"])

    def test_review_reports_occupied_range_controls_and_prerequisites(self) -> None:
        review = self.a.read("proposal/REVIEW.md")
        for needle in ("10.42.0.0/24", "occupied inside supernet", "RegionRestriction", "WorkloadHardening",
                       "Outstanding deployment prerequisites", "Reviewer checklist", "Enforcement tested",
                       "READY FOR REVIEW"):
            self.assertIn(needle, review)
        controls = json.loads(self.a.read("proposal/controls.json"))
        self.assertTrue(all(not c["enforcement_tested"] for c in controls))
        self.assertTrue(all(c["statically_validated"] == c["selected"] for c in controls))


class AT03FailureHandling(TempDirCase):
    def test_fully_consumed_supernet_is_blocked(self) -> None:
        a = run_attempt({**BASE, "supernet": "10.42.0.0/24"}, self.tmp)
        self.assertEqual(a.status, BLOCKED)
        self.assertEqual(self.codes(a), {"ALLOC-EXHAUSTED"})
        self.assertIn("inventory line 2", a.issues[0]["message"])
        self.assertFalse((a.run_dir / "proposal").exists())

    def test_malformed_supernet(self) -> None:
        a = run_attempt({**BASE, "supernet": "10.42.0.1/16"}, self.tmp)
        self.assertEqual((a.status, self.codes(a)), (BLOCKED, {"INPUT-CIDR-SYNTAX"}))

    def test_malformed_inventory_names_the_line(self) -> None:
        a = run_attempt({**FINANCE, "inventory_csv": "cidr,description\n10.42.0.0/24,ok\n10.42.300.0/24,bad\n"}, self.tmp)
        self.assertEqual((a.status, self.codes(a)), (BLOCKED, {"INPUT-INVENTORY-CIDR"}))
        self.assertIn("line 3", a.issues[0]["message"])

    def test_duplicate_account_identity(self) -> None:
        a = run_attempt({**FINANCE, "environments": "dev, development, prod"}, self.tmp)
        self.assertEqual((a.status, self.codes(a)), (BLOCKED, {"INPUT-DUPLICATE-ACCOUNT"}))
        self.assertIn("finance-dev", a.issues[0]["message"])

    def test_unsupported_and_ambiguous_requests_rejected(self) -> None:
        a = run_attempt({"request_text": "Delete the Finance prod account"}, self.tmp)
        b = run_attempt({**FINANCE, "request_text": "Create Finance and HR dev accounts"}, self.tmp)
        self.assertEqual((a.status, self.codes(a)), (REJECTED, {"REQ-UNSUPPORTED"}))
        self.assertEqual((b.status, self.codes(b)), (REJECTED, {"REQ-AMBIGUOUS"}))

    def test_auditor_independently_rejects_overlapping_design(self) -> None:
        ok = run_attempt(FINANCE, self.tmp)
        req = json.loads(ok.read("proposal/requirement.json"))
        design = json.loads(ok.read("proposal/design.json"))
        network = json.loads(ok.read("proposal/network.json"))
        inventory = [r for r in network["inventory"]]
        self.assertTrue(audit_proposal(req, design, network, inventory)["passed"])

        bad = copy.deepcopy(network)
        bad["vpcs"][1]["cidr"] = "10.42.1.0/24"  # prod overlaps dev
        failed = {c["id"] for c in audit_proposal(req, design, bad, inventory)["checks"] if not c["passed"]}
        self.assertIn("AUD-05", failed)

        bad2 = copy.deepcopy(network)
        bad2["vpcs"][0]["cidr"] = "10.42.0.0/24"  # collides with inventory
        failed2 = {c["id"] for c in audit_proposal(req, design, bad2, inventory)["checks"] if not c["passed"]}
        self.assertIn("AUD-06", failed2)

        dup = copy.deepcopy(design)
        dup["accounts"][1]["email"] = dup["accounts"][0]["email"]
        failed3 = {c["id"] for c in audit_proposal(req, dup, network, inventory)["checks"] if not c["passed"]}
        self.assertIn("AUD-07", failed3)


class AT04Reproducibility(TempDirCase):
    def test_same_input_gives_identical_proposal_bytes(self) -> None:
        a = run_attempt(FINANCE, self.tmp / "one")
        b = run_attempt(FINANCE, self.tmp / "two")
        self.assertEqual((a.status, b.status), (READY, READY))
        compared = list(DETERMINISTIC_FILES) + [f for f in a.files if f.startswith(("proposal/account-requests/", "proposal/policies/"))]
        for rel in compared:
            self.assertEqual((a.run_dir / rel).read_bytes(), (b.run_dir / rel).read_bytes(), rel)
            self.assertNotIn(a.run_id, (a.run_dir / rel).read_text(encoding="utf-8"), rel)
        self.assertNotEqual(a.read("run.json"), b.read("run.json"))  # timestamps/ids live only in run.json

    def test_failed_attempt_cannot_show_earlier_success(self) -> None:
        ok = run_attempt(FINANCE, self.tmp)
        failed = run_attempt({**BASE, "supernet": "10.42.0.0/24"}, self.tmp)
        self.assertNotEqual(ok.run_dir, failed.run_dir)
        self.assertEqual(sorted(failed.files), ["STATUS.md", "run.json"])
        self.assertIsNone(safe_run_file(self.tmp, failed.run_id, "proposal/REVIEW.md"))
        self.assertIsNotNone(safe_run_file(self.tmp, ok.run_id, "proposal/REVIEW.md"))
        self.assertEqual(json.loads(failed.read("run.json"))["status"], BLOCKED)

    def test_artifact_access_is_confined(self) -> None:
        ok = run_attempt(FINANCE, self.tmp)
        for rel in ("../../../etc/passwd", "proposal/../../x", "/etc/passwd", "proposal\\REVIEW.md"):
            self.assertIsNone(safe_run_file(self.tmp, ok.run_id, rel), rel)
        self.assertIsNone(safe_run_file(self.tmp, "../runs", "run.json"))


class AT05BrowserHttp(TempDirCase):
    """HTTP-level rehearsal of the browser paths against the real server."""

    def setUp(self) -> None:
        super().setUp()
        self.server = make_server("127.0.0.1", 0, self.tmp, INVENTORY)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def request(self, method: str, path: str, form: dict[str, str] | None = None) -> tuple[int, dict[str, str], str]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        body = urlencode(form) if form is not None else None
        headers = {"Content-Type": "application/x-www-form-urlencoded"} if form is not None else {}
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        text = resp.read().decode("utf-8")
        conn.close()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, text

    def test_form_clarify_success_and_blocked(self) -> None:
        status, headers, text = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Intake mode: template-based", text)
        self.assertIn("default-src 'none'", headers["content-security-policy"])  # no scripts allowed

        _, _, text = self.request("POST", "/plan", BASE)
        self.assertIn("NEEDS INPUT", text)
        self.assertIn('value="finance"', text)          # prior answers retained in the form
        self.assertIn('id="supernet" name="supernet" value="" class="ask"', text)

        _, _, text = self.request("POST", "/plan", {**BASE, "business_unit": "finance", "environments": "dev, prod",
                                                     "region": "ap-south-1", "supernet": "10.42.0.0/16"})
        self.assertIn("READY FOR REVIEW", text)
        self.assertIn("10.42.1.0/24", text)
        self.assertIn("10.42.2.0/24", text)
        link = text.split('href="/runs/', 1)[1].split('"', 1)[0]
        run_id = link.split("/", 1)[0]
        status, headers, review = self.request("GET", f"/runs/{run_id}/proposal/REVIEW.md")
        self.assertEqual((status, headers["content-type"]), (200, "text/plain; charset=utf-8"))
        self.assertTrue(review.startswith("# REVIEW"))

        _, _, text = self.request("POST", "/plan", {**BASE, "supernet": "10.42.0.0/24"})
        self.assertIn("BLOCKED", text)
        self.assertIn("ALLOC-EXHAUSTED", text)
        self.assertNotIn("<pre>", text)

    def test_input_is_escaped_and_paths_confined(self) -> None:
        _, _, text = self.request("POST", "/plan", {**FINANCE, "request_text": "<script>alert(1)</script> finance dev"})
        self.assertNotIn("<script>alert(1)</script>", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertEqual(self.request("GET", "/runs/../../etc/passwd")[0], 404)
        self.assertEqual(self.request("GET", "/runs/20990101T000000Z-abcdef/run.json")[0], 404)


class AT06StdlibOnlyAndCli(TempDirCase):
    def test_builtin_validator_agrees_with_contract(self) -> None:
        a = run_attempt(FINANCE, self.tmp)
        req = json.loads(a.read("proposal/requirement.json"))
        schema = contracts._load_schema("requirement")
        self.assertEqual(contracts._schema_errors(schema, req, force_builtin=True), [])
        broken = {**req, "home_region": "Mumbai", "surprise": 1}
        errors = contracts._schema_errors(schema, broken, force_builtin=True)
        self.assertTrue(any("home_region" in e for e in errors) and any("surprise" in e for e in errors))

    def test_workflow_runs_without_third_party_packages(self) -> None:
        code = ("import sys; sys.modules['jsonschema'] = None; sys.modules['yaml'] = None; "
                f"sys.path.insert(0, {str(ROOT / 'src')!r}); "
                "from pathlib import Path; from lz_agent.workflow import run_attempt; "
                f"import json; form = json.loads({json.dumps(json.dumps(FINANCE))}); "
                f"print(run_attempt(form, Path({str(self.tmp)!r})).status)")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), READY)

    def test_demo_cli_examples(self) -> None:
        for example, expected in (("finance", READY), ("missing-supernet", NEEDS_INPUT), ("blocked", BLOCKED)):
            out = subprocess.run([sys.executable, str(ROOT / "demo.py"), "--example", example, "--out", str(self.tmp)],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout)["status"], expected)


if __name__ == "__main__":
    unittest.main()
