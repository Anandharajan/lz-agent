"""Post-deployment phase: deployment status, verification, enforcement probes, compliance scan.

Run by a human after the approved PR has been merged and AFT has run:

    python demo.py --deployment-status <session-id> --aws-profile <mgmt-readonly>
    python demo.py --post-deploy <session-id> --aws-profile <tooling> [--skip-prowler]

Everything here is read-only or a *probe that cannot change anything*:
* EC2 probes use ``DryRun=True`` - AWS answers "would succeed" (DryRunOperation) or "denied";
* the CloudTrail probe targets a trail name that does not exist - an SCP refuses it before
  the service can say "not found", so ``AccessDenied`` proves the guardrail and
  ``TrailNotFoundException`` proves its absence.
The roles used are created by the ``workload-baseline`` AFT customization: ``lz-agent-verifier``
(SecurityAudit + ViewOnlyAccess) and ``lz-agent-enforcement-probe`` (only the probed actions).
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import aws_readers
from .agentic.session import APPROVED, Session, now_iso

VERIFIED = "VERIFIED"
VERIFICATION_FAILED = "VERIFICATION_FAILED"
ClientFor = Callable[..., Any]
AccountClientFor = Callable[[str, str], ClientFor]   # (account_id, role_purpose) -> client_for

DENIED_CODES = {"UnauthorizedOperation", "AccessDenied", "AccessDeniedException", "UnauthorizedAccess"}
NON_GOVERNED_CANDIDATES = ("us-east-1", "eu-west-1", "us-west-2", "eu-central-1")


# ---------------------------------------------------------------- deployment status

def deployment_status(session: Session, client_for: ClientFor) -> list[dict[str, Any]]:
    """Per proposed account: created yet? which OU? (Organizations, read-only)."""
    out = []
    for acct in session.state["design"]["accounts"]:
        found = aws_readers.find_account(client_for, acct["name"], acct["email"])
        if not found:
            out.append({"account": acct["name"], "state": "not created yet"})
            continue
        parent = aws_readers.account_parent_ou(client_for, found["Id"]) or {}
        out.append({"account": acct["name"], "state": found.get("Status", "UNKNOWN"), "account_id": found["Id"],
                    "ou": parent.get("name"), "expected_ou": acct["ou"]})
    return out


# ---------------------------------------------------------------- verification

def verify_account(acct: dict[str, Any], status: dict[str, Any], *, expected_cidr: str, mandatory_tags: list[str],
                   client_for: ClientFor, account_client_for: AccountClientFor, region: str) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def check(cid: str, desc: str, ok: bool, detail: str = "") -> None:
        checks.append({"id": cid, "description": desc, "passed": ok, "detail": detail})

    created = status.get("state") == "ACTIVE"
    check("VER-01", "Account exists and is ACTIVE", created, status.get("state", ""))
    if not created:
        return checks
    check("VER-02", f"Account is in OU {acct['ou']}", status.get("ou") == acct["ou"], f"actual: {status.get('ou')}")
    tags = aws_readers.account_tags(client_for, status["account_id"])
    missing = [t for t in mandatory_tags if t not in tags]
    check("VER-03", "Mandatory account tags present", not missing, f"missing: {missing}" if missing else "")
    try:
        ec2 = account_client_for(status["account_id"], "verifier")("ec2", region)
        cidrs = aws_readers.vpc_cidrs(ec2)
        check("VER-04", f"VPC with allocated CIDR {expected_cidr} exists", expected_cidr in cidrs, f"found: {cidrs}")
    except Exception as exc:
        check("VER-04", f"VPC with allocated CIDR {expected_cidr} exists", False, f"{type(exc).__name__}: {str(exc)[:200]}")
    return checks


# ---------------------------------------------------------------- enforcement probes

def classify(exc: Exception | None) -> tuple[str, str]:
    """Map a probe outcome to (verdict, detail). Verdicts: allowed | denied | not-enforced | error."""
    if exc is None:
        return "error", "call returned without DryRun signal (unexpected; nothing should be created)"
    err = getattr(exc, "response", {}).get("Error", {})
    code, message = str(err.get("Code", type(exc).__name__)), str(err.get("Message", exc))
    if code == "DryRunOperation":
        return "allowed", "DryRunOperation (would succeed)"
    if code == "TrailNotFoundException":
        return "not-enforced", "TrailNotFoundException: request reached CloudTrail (no SCP blocked it)"
    if code in DENIED_CODES:
        scp = "service control polic" in message.lower()
        return "denied", ("explicit deny in a service control policy" if scp else f"{code} (cause not stated)")
    return "error", f"{code}: {message[:200]}"


def _probe(name: str, control: str, expect: str, fn: Callable[[], Any]) -> dict[str, Any]:
    try:
        fn()
        verdict, detail = classify(None)
    except Exception as exc:
        verdict, detail = classify(exc)
    return {"probe": name, "control": control, "expected": expect, "verdict": verdict, "detail": detail,
            "passed": verdict == expect}


def run_probes(probe_client_for: ClientFor, governed_region: str, governed_regions: list[str],
               selected_controls: set[str]) -> list[dict[str, Any]]:
    forbidden = next((r for r in NON_GOVERNED_CANDIDATES if r not in governed_regions), "sa-east-1")
    ec2 = probe_client_for("ec2", governed_region)
    results = [_probe("allow-control: DescribeAvailabilityZones in governed region", "baseline", "allowed",
                      lambda: ec2.describe_availability_zones(DryRun=True))]
    if "RegionRestriction" in selected_controls:
        far = probe_client_for("ec2", forbidden)
        results.append(_probe(f"DescribeAvailabilityZones in non-governed region {forbidden}", "WL-01 RegionRestriction",
                              "denied", lambda: far.describe_availability_zones(DryRun=True)))
    if "WorkloadHardening" in selected_controls:
        results.append(_probe("CreateInternetGateway", "WL-02 WorkloadHardening", "denied",
                              lambda: ec2.create_internet_gateway(DryRun=True)))
        subnets = ec2.describe_subnets(Filters=[{"Name": "tag:Tier", "Values": ["private"]}]).get("Subnets", [])
        ami = probe_client_for("ssm", governed_region).get_parameter(
            Name="/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64")["Parameter"]["Value"]
        base = {"ImageId": ami, "InstanceType": "t3.micro", "MinCount": 1, "MaxCount": 1, "DryRun": True}
        if subnets:
            base["SubnetId"] = subnets[0]["SubnetId"]
        results.append(_probe("RunInstances without IMDSv2", "WL-02 WorkloadHardening", "denied",
                              lambda: ec2.run_instances(**base)))
        results.append(_probe("allow-control: RunInstances with IMDSv2 required", "WL-02 WorkloadHardening", "allowed",
                              lambda: ec2.run_instances(**base, MetadataOptions={"HttpTokens": "required"})))
    trail = probe_client_for("cloudtrail", governed_region)
    results.append(_probe("StopLogging on a non-existent trail", "FND-02 ProtectSecurityBaseline", "denied",
                          lambda: trail.stop_logging(Name="lz-agent-probe-nonexistent")))
    return results


# ---------------------------------------------------------------- compliance (Prowler)

def parse_prowler_ocsf(paths: list[Path]) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    for p in paths:
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        findings += data if isinstance(data, list) else data.get("findings", [])
    by_status = Counter(str(f.get("status_code", "UNKNOWN")).upper() for f in findings)
    failed = [f for f in findings if str(f.get("status_code", "")).upper() == "FAIL"]
    by_sev = Counter(str(f.get("severity", "Unknown")).capitalize() for f in failed)
    top = Counter((f.get("finding_info", {}) or {}).get("title") or f.get("message", "untitled") for f in failed)
    return {"total": len(findings), "pass": by_status.get("PASS", 0), "fail": by_status.get("FAIL", 0),
            "manual": by_status.get("MANUAL", 0), "failed_by_severity": dict(by_sev),
            "critical_failures": by_sev.get("Critical", 0), "top_failed_checks": top.most_common(10)}


def run_prowler(account_id: str, *, role_name: str, external_id: str, frameworks: list[str], region: str, out_dir: Path,
                runner: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    if runner is subprocess.run and shutil.which("prowler") is None:
        return {"skipped": True, "reason": "prowler is not installed (pip install prowler)"}
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = ["prowler", "aws", "--role", f"arn:aws:iam::{account_id}:role/{role_name}", "--external-id", external_id,
           "--region", region, "--output-formats", "json-ocsf", "--output-directory", str(out_dir),
           "--output-filename", f"prowler-{account_id}", "--compliance", *frameworks]
    proc = runner(cmd, capture_output=True, text=True, timeout=3600, check=False)
    files = [Path(p) for p in glob.glob(str(out_dir / f"prowler-{account_id}*.ocsf.json"))]
    if not files:
        return {"skipped": True, "reason": f"no Prowler output (exit {getattr(proc, 'returncode', '?')})",
                "stderr": str(getattr(proc, "stderr", ""))[-500:]}
    return {"skipped": False, "frameworks": frameworks, **parse_prowler_ocsf(files)}


# ---------------------------------------------------------------- orchestration + evidence

def post_deploy(session_id: str, root: Path, client_for: ClientFor, account_client_for: AccountClientFor, *,
                env: dict[str, str] | None = None, prowler_runner: Callable[..., Any] | None = subprocess.run,
                ) -> Session:
    env = dict(os.environ if env is None else env)
    session = Session.load(root, session_id)
    if session.status not in {APPROVED, VERIFIED, VERIFICATION_FAILED}:
        raise ValueError(f"post-deployment checks need an APPROVED session (status {session.status})")
    st = session.state
    design, network, req = st["design"], st["network"], st["requirement"]
    region = req["home_region"]
    cidr_by_account = {v["account"]: v["cidr"] for v in network["vpcs"]}
    selected = {c["name"] for c in design["controls"] if c["selected"]}
    frameworks = list(session.profile.get("prowler_frameworks", ["cis_4.0_aws"])) or ["cis_4.0_aws"]
    status = {s["account"]: s for s in deployment_status(session, client_for)}
    report: dict[str, Any] = {"generated_at": now_iso(), "region": region, "accounts": []}
    for acct in design["accounts"]:
        entry: dict[str, Any] = {"account": acct["name"], "status": status[acct["name"]]}
        entry["verification"] = verify_account(acct, status[acct["name"]], expected_cidr=cidr_by_account.get(acct["name"], ""),
                                               mandatory_tags=req["tags"]["mandatory"], client_for=client_for,
                                               account_client_for=account_client_for, region=region)
        account_id = status[acct["name"]].get("account_id")
        if account_id:
            try:
                entry["enforcement"] = run_probes(account_client_for(account_id, "probe"), region,
                                                  req["governed_regions"], selected)
            except Exception as exc:
                entry["enforcement"] = [{"probe": "setup", "control": "-", "expected": "-", "verdict": "error",
                                         "detail": f"{type(exc).__name__}: {str(exc)[:200]}", "passed": False}]
            if prowler_runner is None:
                entry["compliance"] = {"skipped": True, "reason": "--skip-prowler"}
            else:
                entry["compliance"] = run_prowler(account_id,
                                                  role_name=env.get("LZ_VERIFIER_ROLE_NAME", "lz-agent-verifier"),
                                                  external_id=env.get("LZ_VERIFIER_EXTERNAL_ID", "lz-agent-verifier"),
                                                  frameworks=frameworks, region=region,
                                                  out_dir=session.directory(root) / "agent" / "prowler",
                                                  runner=prowler_runner)
        report["accounts"].append(entry)
    ok = all(all(c["passed"] for c in a["verification"]) and all(p["passed"] for p in a.get("enforcement", [{"passed": False}]))
             and (a.get("compliance", {}).get("skipped") or a["compliance"].get("critical_failures", 1) == 0)
             for a in report["accounts"])
    report["verdict"] = VERIFIED if ok else VERIFICATION_FAILED
    out = session.directory(root) / "agent"
    out.mkdir(parents=True, exist_ok=True)
    (out / "post_deploy.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    (out / "EVIDENCE.md").write_text(render_evidence(session, report), encoding="utf-8")
    if ok:
        for c in design["controls"]:
            if c["selected"] or c["layer"] == "foundation":
                c["enforcement_tested"] = True
    session.status = report["verdict"]
    session.outcome = {**session.outcome, "post_deploy": {"verdict": report["verdict"], "at": report["generated_at"]}}
    session.log("system", text=f"Post-deployment verification: {report['verdict']}")
    session.save(root)
    return session


def render_evidence(session: Session, report: dict[str, Any]) -> str:
    lines = [f"# Deployment evidence: session {session.session_id}", "",
             f"**Verdict: {report['verdict']}** (generated {report['generated_at']}, region {report['region']})", "",
             "Evidence from read-only checks and non-mutating probes. Automated compliance checks support an "
             "assessment; they are not a certification.", ""]
    for a in report["accounts"]:
        st = a["status"]
        lines += [f"## {a['account']} ({st.get('account_id', 'not created')})", "",
                  "| Check | Result | Detail |", "|---|---|---|"]
        lines += [f"| {c['id']} {c['description']} | {'PASS' if c['passed'] else 'FAIL'} | {c['detail']} |"
                  for c in a["verification"]]
        if a.get("enforcement"):
            lines += ["", "**Guardrail enforcement probes**", "", "| Probe | Control | Expected | Observed | Result |",
                      "|---|---|---|---|---|"]
            lines += [f"| {p['probe']} | {p['control']} | {p['expected']} | {p['verdict']}: {p['detail']} | "
                      f"{'PASS' if p['passed'] else 'FAIL'} |" for p in a["enforcement"]]
        comp = a.get("compliance")
        if comp:
            lines += ["", "**Compliance scan (Prowler)**", ""]
            if comp.get("skipped"):
                lines.append(f"Skipped: {comp['reason']}")
            else:
                lines.append(f"Frameworks {', '.join(comp['frameworks'])}: {comp['pass']} pass, {comp['fail']} fail "
                             f"(critical {comp['critical_failures']}), {comp['manual']} manual. "
                             f"Failed by severity: {comp['failed_by_severity']}")
                lines += [f"- {title} ({n})" for title, n in comp["top_failed_checks"]]
        lines.append("")
    return "\n".join(lines)


def boto3_factories(profile: str | None, env: dict[str, str]) -> tuple[ClientFor, AccountClientFor]:
    """Production client factories: management/tooling session plus per-account role assumption."""
    import boto3  # noqa: PLC0415 (optional dependency)

    base = boto3.Session(profile_name=profile)

    def client_for(service: str, region: str | None = None) -> Any:
        return base.client(service, region_name=region or env.get("AWS_REGION", "us-east-1"))

    roles = {"verifier": (env.get("LZ_VERIFIER_ROLE_NAME", "lz-agent-verifier"), env.get("LZ_VERIFIER_EXTERNAL_ID", "lz-agent-verifier")),
             "probe": (env.get("LZ_PROBE_ROLE_NAME", "lz-agent-enforcement-probe"),
                       env.get("LZ_PROBE_EXTERNAL_ID", "lz-agent-enforcement-probe"))}

    def account_client_for(account_id: str, purpose: str) -> ClientFor:
        role, external_id = roles[purpose]
        creds = base.client("sts").assume_role(RoleArn=f"arn:aws:iam::{account_id}:role/{role}",
                                               RoleSessionName=f"lz-agent-{purpose}", ExternalId=external_id)["Credentials"]
        sess = boto3.Session(aws_access_key_id=creds["AccessKeyId"], aws_secret_access_key=creds["SecretAccessKey"],
                             aws_session_token=creds["SessionToken"])
        return lambda service, region=None: sess.client(service, region_name=region)

    return client_for, account_client_for
