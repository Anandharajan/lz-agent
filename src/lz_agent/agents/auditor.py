"""SecOps Auditor agent: independent verification of a design and its change set.

The auditor re-derives facts (CIDR overlaps, SCP quotas, tag coverage) from
scratch instead of trusting upstream agents: the generator and the verifier
never share logic. Rules map to compliance controls so PRs show coverage.
CI runs the same checks again plus Checkov/tflint/OPA (see .github/workflows).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .. import scp_library
from ..ipam import find_overlaps, parse

SCP_MAX_CHARS = 5120          # AWS Organizations SCP document size quota
SCP_MAX_PER_TARGET = 5        # includes the default FullAWSAccess policy
OU_MAX_DEPTH = 5              # AWS Organizations nesting limit below Root


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str  # critical | high | medium | low
    message: str
    controls: tuple[str, ...] = ()
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["controls"] = list(self.controls)
        return d


Rule = Callable[[dict[str, Any], dict[str, Any]], list[Finding]]
RULES: list[Rule] = []


def rule(fn: Rule) -> Rule:
    RULES.append(fn)
    return fn


@rule
def mandatory_root_scps(design: dict[str, Any], req: dict[str, Any]) -> list[Finding]:
    attached = {s["name"] for s in design["scps"] if "Root" in s["targets"]}
    return [
        Finding("LZ-SCP-001", "critical", f"Mandatory SCP {p} is not attached at Root",
                ("CIS-AWS-1.x", "NIST-AC-3"), {"policy": p})
        for p in scp_library.MANDATORY_ROOT_POLICIES if p not in attached
    ]


@rule
def scp_quotas(design: dict[str, Any], req: dict[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    per_target: dict[str, int] = {}
    for s in design["scps"]:
        size = len(json.dumps(s["document"], separators=(",", ":")))
        if size > SCP_MAX_CHARS:
            out.append(Finding("LZ-SCP-002", "high", f"SCP {s['name']} is {size} chars (> {SCP_MAX_CHARS})"))
        for t in s["targets"]:
            per_target[t] = per_target.get(t, 0) + 1
    for t, n in per_target.items():
        if n + 1 > SCP_MAX_PER_TARGET:
            out.append(Finding("LZ-SCP-003", "high", f"{t} would have {n + 1} SCPs (> {SCP_MAX_PER_TARGET} incl. FullAWSAccess)"))
    return out


@rule
def ou_integrity(design: dict[str, Any], req: dict[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    parents = {o["name"]: o["parent"] for o in design["organizational_units"]}
    for name in parents:
        depth, cur, seen = 0, name, set()
        while cur != "Root":
            if cur in seen or cur not in parents:
                out.append(Finding("LZ-OU-001", "critical", f"OU {name} has a broken or cyclic parent chain"))
                break
            seen.add(cur)
            cur, depth = parents[cur], depth + 1
        if depth > OU_MAX_DEPTH:
            out.append(Finding("LZ-OU-002", "high", f"OU {name} is nested {depth} levels (> {OU_MAX_DEPTH})"))
    known = set(parents) | {"Root"}
    out += [Finding("LZ-OU-001", "critical", f"Account {a['name']} targets unknown OU {a['ou']}")
            for a in design["accounts"] if a["ou"] not in known]
    out += [Finding("LZ-OU-001", "critical", f"SCP {s['name']} targets unknown OU {t}")
            for s in design["scps"] for t in s["targets"] if t not in known]
    return out


@rule
def account_uniqueness(design: dict[str, Any], req: dict[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    for key in ("name", "email"):
        values = [a[key] for a in design["accounts"]]
        out += [Finding("LZ-ACC-001", "critical", f"Duplicate account {key}: {v}")
                for v in sorted({v for v in values if values.count(v) > 1})]
    return out


@rule
def tag_coverage(design: dict[str, Any], req: dict[str, Any]) -> list[Finding]:
    required = set(req["tags"]["mandatory"])
    return [Finding("LZ-TAG-001", "medium", f"Account {a['name']} missing tags {sorted(required - set(a['tags']))}",
                    ("FinOps-Allocation",))
            for a in design["accounts"] if not required <= set(a["tags"])]


@rule
def network_addressing(design: dict[str, Any], req: dict[str, Any]) -> list[Finding]:
    net = design["network"]
    supernet = parse(net["supernet"])
    out = [Finding("LZ-NET-002", "high", f"VPC {v['name']} {v['cidr']} lies outside supernet {supernet}")
           for v in net["vpcs"] if not parse(v["cidr"]).subnet_of(supernet)]
    labelled = [(v["name"], v["cidr"]) for v in net["vpcs"]] + [(f"onprem:{c}", c) for c in net.get("onprem_cidrs", [])]
    for a, ca, b, cb in find_overlaps(labelled):
        if a.startswith("onprem:") and b.startswith("onprem:"):
            continue  # overlapping on-prem ranges are a source-side fact, not our design
        out.append(Finding("LZ-NET-001", "critical", f"CIDR overlap: {a} {ca} <-> {b} {cb}", ("PCI-DSS-1.2",)))
    return out


@rule
def pci_isolation(design: dict[str, Any], req: dict[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    pci_accounts = [a for a in design["accounts"] if "pci-dss" in a.get("compliance", [])]
    if not pci_accounts:
        return out
    if not design["network"].get("inspection"):
        out.append(Finding("LZ-PCI-001", "critical", "PCI workloads require an inspection VPC (network firewall)",
                           ("PCI-DSS-1.3",)))
    out += [Finding("LZ-PCI-002", "critical", f"PCI account {a['name']} is outside the Workloads-PCI subtree",
                    ("PCI-DSS-2.2",))
            for a in pci_accounts if not a["ou"].startswith("Workloads-PCI")]
    if not any(s["name"] == "PciControls" for s in design["scps"]):
        out.append(Finding("LZ-PCI-003", "high", "PciControls SCP missing for PCI scope", ("PCI-DSS-3.4",)))
    return out


def audit(design: dict[str, Any], req: dict[str, Any]) -> list[dict[str, Any]]:
    findings = [f for r in RULES for f in r(design, req)]
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    return [f.to_dict() for f in sorted(findings, key=lambda f: (order[f.severity], f.rule, f.message))]


def run_checkov(files: dict[str, str]) -> list[dict[str, Any]] | None:
    """Run Checkov on the rendered change set if it is installed (CI always has it)."""
    if shutil.which("checkov") is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        for rel, content in files.items():
            p = Path(tmp, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        proc = subprocess.run(["checkov", "-d", tmp, "-o", "json", "--quiet", "--compact"],
                              capture_output=True, text=True, timeout=600, check=False)
        try:
            report = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            return [{"rule": "CHECKOV", "severity": "high", "message": "checkov output unparsable"}]
        reports = report if isinstance(report, list) else [report]
        return [{"rule": c["check_id"], "severity": "high", "message": f"{c['check_name']} ({c['file_path']})"}
                for r in reports for c in r.get("results", {}).get("failed_checks", [])]
