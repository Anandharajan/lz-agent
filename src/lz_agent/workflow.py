"""Two-day prototype workflow: workload-account vending proposal for one business unit.

Stages (each recorded with timestamps in the run's ``run.json``):

    intake -> design -> allocation -> rendering -> audit -> publish

* **intake**   merges the free-text request (template-based vocabulary) with the editable
               form fields, asks for missing required values and rejects unsupported or
               ambiguous requests with an actionable message.
* **design**   proposes Finance OUs and one workload account per environment; Control Tower
               shared accounts are listed as existing foundation dependencies.
* **allocation** first-fit IPAM in the documented order dev, test, staging, prod, skipping
               ranges listed in the occupied-CIDR inventory.
* **rendering** produces deterministic proposal files (AFT account-request examples,
               machine-readable design/network/controls, REVIEW.md).
* **audit**    re-checks the rendered proposal with code that shares nothing with the allocator.
* **publish**  writes ``proposal/`` only when every audit check passes.

Every attempt gets its own run directory, so a failed attempt can never show an earlier
successful bundle as its own. Nothing here calls AWS.
"""

from __future__ import annotations

import csv
import io
import ipaddress
import itertools
import json
import re
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import scp_library
from .agents.iac_coder import render_account_request
from .agents.intake import (
    ENV_ORDER,
    INTAKE_MODE,
    QUESTIONS,
    ClarificationNeeded,
    extract_facts,
    split_environments,
)
from .contracts import ContractViolation, digest, validate
from .ipam import Allocator, IPAMExhausted
from .profile import DEMO_PROFILE, OrgProfile, OrgSnapshot

# ---------------------------------------------------------------- statuses and issues

NEEDS_INPUT = "NEEDS_INPUT"
REJECTED = "REJECTED"
BLOCKED = "BLOCKED"
READY = "READY_FOR_REVIEW"

FORM_FIELDS = ("request_text", "business_unit", "environments", "region", "supernet", "vpc_prefix", "inventory_csv")
EXAMPLE_DOMAIN = "example.com"  # RFC 2606 reserved domain: unmistakably an example
DEFAULT_PREFIX = 24
SCP_MAX_CHARS = 5120
SCP_MAX_PER_TARGET = 5  # includes the default FullAWSAccess policy
RUN_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}$")

# Deterministic proposal files: identical bytes for identical normalized input.
DETERMINISTIC_FILES = (
    "proposal/requirement.json",
    "proposal/design.json",
    "proposal/network.json",
    "proposal/controls.json",
    "proposal/audit.json",
    "proposal/AFT_MODULE_CONTRACT.md",
    "proposal/REVIEW.md",
)


@dataclass(frozen=True)
class Issue:
    code: str
    field: str
    message: str
    fix: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


class Stop(Exception):
    """Ends an attempt with a non-ready status and specific, actionable issues."""

    def __init__(self, status: str, issues: list[Issue]) -> None:
        self.status = status
        self.issues = issues
        super().__init__("; ".join(i.message for i in issues))


# ---------------------------------------------------------------- inventory

def parse_inventory(csv_text: str) -> list[dict[str, Any]]:
    """Parse the occupied-CIDR inventory.

    Format (documented in README): CSV with header ``cidr,description``; one occupied
    IPv4 range per row; blank lines and lines starting with ``#`` are ignored.
    Raises ``Stop(BLOCKED)`` naming every malformed line.
    """
    rows: list[dict[str, Any]] = []
    issues: list[Issue] = []
    text = csv_text.strip()
    if not text:
        return rows
    reader = csv.reader(io.StringIO(text))
    header: list[str] | None = None
    for line_no, raw in enumerate(reader, start=1):
        if not raw or not "".join(raw).strip() or raw[0].lstrip().startswith("#"):
            continue
        cells = [c.strip() for c in raw]
        if header is None:
            header = [c.lower() for c in cells]
            if "cidr" not in header:
                issues.append(Issue("INPUT-INVENTORY-HEADER", "inventory_csv",
                                    f"Inventory line {line_no}: header must contain a 'cidr' column (found {cells}).",
                                    "Use the header 'cidr,description'."))
                break
            continue
        record = dict(zip(header, cells, strict=False))
        value = record.get("cidr", "")
        try:
            net = ipaddress.IPv4Network(value, strict=True)
        except ValueError as exc:
            issues.append(Issue("INPUT-INVENTORY-CIDR", "inventory_csv",
                                f"Inventory line {line_no}: {value!r} is not a valid IPv4 CIDR ({exc}).",
                                f"Correct line {line_no}, e.g. 10.42.0.0/24 (no host bits set)."))
            continue
        rows.append({"line": line_no, "cidr": str(net), "description": record.get("description", "")})
    if issues:
        raise Stop(BLOCKED, issues)
    return rows


# ---------------------------------------------------------------- intake

def _clean(form: Mapping[str, str], key: str) -> str:
    return str(form.get(key, "") or "").strip()


def normalize(form: Mapping[str, str], profile: OrgProfile = DEMO_PROFILE
              ) -> tuple[dict[str, Any], list[dict[str, Any]], list[str], dict[str, str]]:
    """Return ``(requirement, inventory, assumptions, resolved_form)``.

    Form fields take precedence over facts found in the request text. Raises
    ``ClarificationNeeded`` (with the resolved values, so the UI can retain them) or ``Stop``.
    """
    text = _clean(form, "request_text")
    facts = extract_facts(text)
    resolved = {k: _clean(form, k) for k in FORM_FIELDS}
    issues: list[Issue] = []

    if facts["unsupported_actions"]:
        raise Stop(REJECTED, [Issue(
            "REQ-UNSUPPORTED", "request_text",
            f"Unsupported action requested: {', '.join(facts['unsupported_actions'])}. "
            "This prototype only proposes NEW workload accounts.",
            "Rephrase as a create request, e.g. 'Create Finance dev and prod accounts in ap-south-1'.")])

    # business unit(s)
    bus = [b for b in re.split(r"[\s,;]+", resolved["business_unit"].lower()) if b]
    if not bus:
        if len(facts["business_units"]) > 1 and not profile.allow_multiple_business_units:
            raise Stop(REJECTED, [Issue(
                "REQ-AMBIGUOUS", "business_unit",
                f"The request names several business units ({', '.join(facts['business_units'])}).",
                "Submit one business unit per request, or type the intended one in the Business unit field.")])
        bus = list(facts["business_units"])
    invalid = [name for name in bus if not re.fullmatch(r"[a-z][a-z0-9-]{1,20}", name)]
    issues += [Issue("INPUT-BUSINESS-UNIT", "business_unit",
                     f"Business unit {name!r} must be 2-21 characters: lowercase letters, digits, hyphens.",
                     "Use a short name such as 'finance'.") for name in invalid]
    if not invalid and len(bus) > 1 and not profile.allow_multiple_business_units:
        raise Stop(REJECTED, [Issue("REQ-AMBIGUOUS", "business_unit", f"Several business units given: {', '.join(bus)}.",
                                    "This organization profile allows one business unit per request.")])
    if len(set(bus)) != len(bus):
        issues.append(Issue("INPUT-DUPLICATE-ACCOUNT", "business_unit", f"Business unit listed twice: {', '.join(bus)}.",
                            "List each business unit once."))
    resolved["business_unit"] = ", ".join(bus)
    bu = bus[0] if bus else ""

    # environments (duplicates preserved so duplicate account identities are reported, not hidden)
    envs = split_environments(resolved["environments"]) if resolved["environments"] else list(facts["environments"])
    unknown = [e for e in envs if e not in ENV_ORDER]
    if unknown:
        issues.append(Issue("INPUT-ENVIRONMENT", "environments",
                            f"Unsupported environment(s): {', '.join(unknown)}.",
                            f"Use only: {', '.join(ENV_ORDER)}."))
    dupes = sorted({e for e in envs if envs.count(e) > 1})
    if dupes and bu:
        issues.append(Issue("INPUT-DUPLICATE-ACCOUNT", "environments",
                            "Duplicate account identity: " + ", ".join(
                                profile.fmt("account_name_pattern", bu=b, env=e) for b in bus for e in dupes)
                            + f" would be requested more than once (environments given: {resolved['environments']!r}).",
                            "List each environment once; aliases such as 'development' and 'dev' are the same environment."))
    envs = [e for e in ENV_ORDER if e in envs]
    resolved["environments"] = ", ".join(envs) if not (unknown or dupes) else resolved["environments"]

    # region (design intent only; nothing is deployed)
    region = resolved["region"].lower() or (facts["regions"][0] if len(facts["regions"]) == 1 else "") \
        or (profile.default_region if not facts["regions"] else "")
    if not resolved["region"] and len(facts["regions"]) > 1:
        issues.append(Issue("REQ-AMBIGUOUS", "region", f"Several regions mentioned: {', '.join(facts['regions'])}.",
                            "Choose one home region in the Region field."))
    resolved["region"] = region
    if region and not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-\d", region):
        issues.append(Issue("INPUT-REGION", "region", f"{region!r} is not an AWS region code.",
                            "Use a region code such as ap-south-1."))

    # supernet
    supernet = resolved["supernet"] or (facts["cidrs"][0] if len(facts["cidrs"]) == 1 else "")
    resolved["supernet"] = supernet
    super_net: ipaddress.IPv4Network | None = None
    if supernet:
        try:
            super_net = ipaddress.IPv4Network(supernet, strict=True)
        except ValueError as exc:
            issues.append(Issue("INPUT-CIDR-SYNTAX", "supernet", f"VPC supernet {supernet!r} is not a valid IPv4 CIDR ({exc}).",
                                "Enter a network address such as 10.42.0.0/16 (no host bits set)."))

    # VPC size
    per_env = dict(profile.vpc_prefix_by_environment)
    prefix_raw = resolved["vpc_prefix"].lstrip("/") or str(DEFAULT_PREFIX)
    resolved["vpc_prefix"] = prefix_raw
    prefix = int(prefix_raw) if prefix_raw.isdigit() else -1
    if not 16 <= prefix <= 28:
        issues.append(Issue("INPUT-VPC-SIZE", "vpc_prefix", f"VPC size /{prefix_raw} is outside /16-/28 (AWS VPC limits).",
                            "Use a prefix between 16 and 28, e.g. 24."))
    elif super_net is not None and prefix < super_net.prefixlen:
        issues.append(Issue("INPUT-CIDR-CONTAINMENT", "vpc_prefix",
                            f"A /{prefix} VPC cannot fit inside supernet {super_net}.",
                            f"Use a VPC prefix of /{super_net.prefixlen} or longer, or a larger supernet."))

    inventory: list[dict[str, Any]] = []
    try:
        inventory = parse_inventory(resolved["inventory_csv"])
    except Stop as stop:
        issues += stop.issues

    prefixes = {e: (prefix if (resolved["vpc_prefix"] and resolved["vpc_prefix"] != str(DEFAULT_PREFIX)) or e not in per_env
                    else int(per_env[e])) for e in envs}
    if super_net is not None:
        for e, pfx in prefixes.items():
            if pfx < super_net.prefixlen:
                issues.append(Issue("INPUT-CIDR-CONTAINMENT", "vpc_prefix",
                                    f"A /{pfx} VPC for {e} cannot fit inside supernet {super_net}.",
                                    "Use a longer VPC prefix or a larger supernet."))
    missing = [f for f, v in (("business_units", bu), ("business_units.environments", envs or unknown),
                              ("region", region), ("network.supernet", supernet)) if not v]
    if missing:
        raise ClarificationNeeded(missing, partial=resolved)
    if issues:
        raise Stop(BLOCKED, issues)

    assumptions = [
        "Region is design intent for the proposal; nothing is deployed by this prototype.",
        "Control Tower, its shared accounts and the Workloads OU are assumed to exist already (foundation dependencies).",
    ]
    if profile.uses_example_values:
        assumptions.insert(1, f"Account root and SSO e-mails use the reserved example domain {profile.email_domain} "
                              "and must be substituted.")
    business_units = []
    for name in bus:
        compliance = sorted(set(profile.compliance_by_business_unit.get(name, [])) | ({"pci-dss"} if facts["pci"] else set()))
        business_units.append({"name": name, "environments": envs, "compliance": compliance,
                               "owner_email": profile.fmt("owner_email_pattern", bu=name)})
    try:
        req = validate("requirement", {
            "schema_version": "1.0",
            "org_name": profile.org_name,
            "home_region": region,
            "governed_regions": [region],
            "account_email_domain": profile.email_domain,
            "business_units": business_units,
            "network": {"supernet": str(super_net), "topology": "hub_spoke", "inspection": False,
                        "centralized_egress": False, "onprem_cidrs": [r["cidr"] for r in inventory],
                        "prefix_by_environment": prefixes},
            "tags": {"mandatory": list(profile.mandatory_tags)},
            "change": {"requested_by": "demo-operator", "reason": text[:200] or "workload account request"},
        })
    except ContractViolation as exc:  # defensive: inputs above are pre-validated
        raise Stop(BLOCKED, [Issue("INPUT-CONTRACT", "form", str(exc), "Correct the highlighted fields.")]) from exc
    return req, inventory, assumptions, resolved


# ---------------------------------------------------------------- design

FOUNDATION_DEPENDENCIES = [
    {"name": "AWS Control Tower landing zone", "kind": "service", "status": "assumed existing"},
    {"name": "log-archive", "kind": "Control Tower shared account", "status": "assumed existing"},
    {"name": "audit", "kind": "Control Tower shared account", "status": "assumed existing"},
    {"name": "AFT management account + AFT pipeline", "kind": "account", "status": "assumed existing"},
    {"name": "Workloads", "kind": "organizational unit", "status": "assumed existing (parent of proposed OUs)"},
]

# Short curated catalog. Policy text comes from the reviewed library in scp_library.py.
CONTROL_CATALOG = [
    {"id": "FND-01", "name": "DenyLeaveOrganization", "layer": "foundation",
     "purpose": "Accounts cannot leave the organization."},
    {"id": "FND-02", "name": "ProtectSecurityBaseline", "layer": "foundation",
     "purpose": "CloudTrail, Config, GuardDuty and Security Hub cannot be disabled; root user denied."},
    {"id": "WL-01", "name": "RegionRestriction", "layer": "workload",
     "purpose": "Regional services limited to the requested region (global services exempt)."},
    {"id": "WL-02", "name": "WorkloadHardening", "layer": "workload",
     "purpose": "IMDSv2 required; no internet gateways or VPC peering outside the network team."},
    {"id": "WL-03", "name": "PciControls", "layer": "workload",
     "purpose": "Encrypted EBS required; S3 public-access settings protected (PCI scope only)."},
]


def _ou_for(bu: str, env: str) -> str:
    return DEMO_PROFILE.ou_for(bu, env)


def design_stage(req: dict[str, Any], profile: OrgProfile = DEMO_PROFILE, org: OrgSnapshot | None = None) -> dict[str, Any]:
    """Propose OUs, accounts and controls. Existing OUs are reused; existing accounts block the proposal."""
    org = org or OrgSnapshot()
    ous: list[dict[str, str]] = []
    accounts: list[dict[str, Any]] = []
    for bu in req["business_units"]:
        name, envs = bu["name"], bu["environments"]
        for env in envs:
            ou = profile.ou_for(name, env)
            if ou not in [o["name"] for o in ous]:
                entry = {"name": ou, "parent": profile.workloads_parent,
                         "status": "existing" if ou in org.ous else "proposed"}
                if ou in org.ous:
                    entry["id"] = org.ous[ou]
                ous.append(entry)
            tags = {"CostCenter": name, "DataClassification": profile.classification(env), "Environment": env,
                    "ManagedBy": "lz-agent", "Owner": bu["owner_email"]}
            for key in profile.mandatory_tags:
                tags.setdefault(key, "unset")
            accounts.append({
                "name": profile.fmt("account_name_pattern", bu=name, env=env),
                "ou": ou,
                "email": profile.fmt("account_email_pattern", bu=name, env=env),
                "kind": "workload",
                "business_unit": name,
                "environment": env,
                "compliance": list(bu.get("compliance", [])),
                "status": "proposed",
                "tags": tags,
            })
    clashes = [a["name"] for a in accounts if a["name"].lower() in org.account_names()
               or a["email"].lower() in org.account_emails()]
    if clashes:
        raise Stop(BLOCKED, [Issue("ORG-ACCOUNT-EXISTS", "business_unit",
                                   f"These accounts already exist in the organization: {', '.join(clashes)}.",
                                   "Choose different environments or business units, or adjust the naming pattern.")])
    targets = [o["name"] for o in ous]
    any_pci = any("pci-dss" in bu.get("compliance", []) for bu in req["business_units"])
    controls = []
    for c in CONTROL_CATALOG:
        if c["layer"] == "foundation":
            controls.append({**c, "selected": False, "targets": ["Root"],
                             "status": "foundation dependency: expected to be attached already",
                             "statically_validated": False, "enforcement_tested": False})
        elif c["name"] != "PciControls" or any_pci:
            controls.append({**c, "selected": True, "targets": targets, "status": "proposed",
                             "statically_validated": False, "enforcement_tested": False})
    return {
        "schema_version": "1.0",
        "status": "PROPOSED",
        "requirement_digest": digest(req),
        "workloads_parent": profile.workloads_parent,
        "account_customizations_name": profile.account_customizations_name,
        "sso": {"first_name": profile.sso_first_name, "last_name": profile.sso_last_name},
        "example_values": profile.uses_example_values,
        "organizational_units": ous,
        "accounts": accounts,
        "foundation_dependencies": FOUNDATION_DEPENDENCIES,
        "controls": controls,
        "org_snapshot_source": org.source,
    }


def policy_document(control: Mapping[str, Any], req: Mapping[str, Any]) -> dict[str, Any]:
    if control["name"] == "RegionRestriction":
        return scp_library.region_restriction(list(req["governed_regions"]))
    return scp_library.LIBRARY[control["name"]]()


# ---------------------------------------------------------------- allocation

def allocation_stage(req: dict[str, Any], design: dict[str, Any], inventory: list[dict[str, Any]]) -> dict[str, Any]:
    supernet = ipaddress.IPv4Network(req["network"]["supernet"])
    inside = [r for r in inventory if ipaddress.IPv4Network(r["cidr"]).overlaps(supernet)]
    outside = [r for r in inventory if r not in inside]
    alloc = Allocator(supernet, [ipaddress.IPv4Network(r["cidr"]) for r in inside])
    taken_labels = {r["cidr"]: f"inventory line {r['line']}" + (f": {r['description']}" if r["description"] else "")
                    for r in inside}
    vpcs = []
    for acct in design["accounts"]:  # already in documented order: dev, test, staging, prod
        prefix = int(req["network"]["prefix_by_environment"][acct["environment"]])
        label = f"{acct['name']}-vpc"
        try:
            cidr = alloc.allocate(label, prefix)
        except IPAMExhausted as exc:
            occupied = ", ".join(f"{c} [{why}]" for c, why in taken_labels.items()) or "none"
            raise Stop(BLOCKED, [Issue(
                "ALLOC-EXHAUSTED", "supernet",
                f"No free /{prefix} remains in supernet {supernet} for {label}. Occupied: {occupied}.",
                "Provide a larger supernet, a smaller VPC size, or correct the inventory if a range is no longer in use.",
            )]) from exc
        start = int(ipaddress.IPv4Network(cidr).network_address)
        skipped = [f"{c} [{why}]" for c, why in taken_labels.items() if int(ipaddress.IPv4Network(c).network_address) < start]
        vpcs.append({
            "name": label, "account": acct["name"], "environment": acct["environment"], "cidr": cidr, "prefix": prefix,
            "reason": f"First free /{prefix} in {supernet} (order: {', '.join(ENV_ORDER)})."
                      + (f" Skipped: {'; '.join(skipped)}." if skipped else ""),
        })
        taken_labels[cidr] = f"proposed {label}"
    return {
        "status": "PROPOSED",
        "supernet": str(supernet),
        "allocation_policy": "first-fit, environments in order " + ", ".join(ENV_ORDER),
        "inventory": [{**r, "relation": "occupied inside supernet (skipped)"} for r in inside]
                     + [{**r, "relation": "outside supernet (not relevant)"} for r in outside],
        "vpcs": vpcs,
    }


# ---------------------------------------------------------------- independent audit

def audit_proposal(req: Mapping[str, Any], design: Mapping[str, Any], network: Mapping[str, Any],
                   inventory: Sequence[Mapping[str, Any]], files: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Re-check the proposal from scratch. Shares no code with the allocator (pairwise checks only).

    Returns ``{"passed": bool, "checks": [{id, description, passed, details}]}``.
    """
    checks: list[dict[str, Any]] = []

    def check(cid: str, description: str, problems: list[str]) -> None:
        checks.append({"id": cid, "description": description, "passed": not problems, "details": problems})

    supernet_ok, nets = True, {}
    try:
        supernet = ipaddress.IPv4Network(str(network["supernet"]), strict=True)
        check("AUD-01", "Supernet is a valid IPv4 network", [])
    except ValueError as exc:
        supernet_ok = False
        check("AUD-01", "Supernet is a valid IPv4 network", [str(exc)])
    syntax = []
    for v in network["vpcs"]:
        try:
            nets[v["name"]] = ipaddress.IPv4Network(str(v["cidr"]), strict=True)
        except ValueError as exc:
            syntax.append(f"{v['name']}: {exc}")
    check("AUD-02", "Every VPC CIDR is syntactically valid", syntax)
    if supernet_ok:
        check("AUD-03", "Every VPC lies inside the supernet",
              [f"{n} {c} is outside {supernet}" for n, c in nets.items() if not c.subnet_of(supernet)])
    requested = req["network"]["prefix_by_environment"]
    check("AUD-04", "Every VPC has the requested size",
          [f"{v['name']} is /{nets[v['name']].prefixlen}, requested /{requested.get(v['environment'])}"
           for v in network["vpcs"] if v["name"] in nets and nets[v["name"]].prefixlen != requested.get(v["environment"])])
    check("AUD-05", "No two proposed VPCs overlap",
          [f"{a} {nets[a]} overlaps {b} {nets[b]}" for a, b in itertools.combinations(sorted(nets), 2) if nets[a].overlaps(nets[b])])
    collisions = []
    for item in inventory:
        occ = ipaddress.IPv4Network(str(item["cidr"]))
        collisions += [f"{n} {c} collides with inventory line {item.get('line', '?')} {occ}" for n, c in nets.items() if c.overlaps(occ)]
    check("AUD-06", "No proposed VPC collides with the occupied-CIDR inventory", collisions)
    names = [a["name"] for a in design["accounts"]]
    emails = [a["email"] for a in design["accounts"]]
    check("AUD-07", "Account names and e-mails are unique",
          [f"duplicate {kind}: {v}" for kind, vals in (("name", names), ("email", emails)) for v in sorted(set(vals)) if vals.count(v) > 1])
    ous = {o["name"] for o in design["organizational_units"]}
    parent = design.get("workloads_parent", "Workloads")
    bus = {b["name"] for b in req["business_units"]}
    check("AUD-08", f"Each account is in a proposed or existing OU under {parent}, for a requested business unit",
          [f"{a['name']} -> {a['ou']}" for a in design["accounts"]
           if a["ou"] not in ous or a.get("business_unit") not in bus]
          + [f"OU {o['name']} parent {o['parent']}" for o in design["organizational_units"] if o["parent"] != parent])
    vpc_owners = [v["account"] for v in network["vpcs"]]
    check("AUD-09", "Each account has exactly one VPC",
          [f"{n}: {vpc_owners.count(n)} VPCs" for n in names if vpc_owners.count(n) != 1])
    if files is not None:
        req_files = {p: c for p, c in files.items() if p.startswith("proposal/account-requests/")}
        coverage = [f"{n}: missing request file" for n in names if f"proposal/account-requests/{n}.tf" not in req_files]
        coverage += [f"{p}: AccountName mismatch" for p, c in req_files.items()
                     if f'"{Path(p).stem}"' not in c or "AccountName" not in c]
        coverage += [f"{p}: not linked to an account" for p in req_files if Path(p).stem not in names]
        check("AUD-10", "Exactly one AFT request per account, matching its name", coverage)
    sizes: list[str] = []
    per_target: dict[str, int] = {}
    for c in design["controls"]:
        if not c["selected"]:
            continue
        doc = policy_document(c, req)
        n = len(json.dumps(doc, separators=(",", ":")))
        if n > SCP_MAX_CHARS:
            sizes.append(f"{c['name']} is {n} characters (> {SCP_MAX_CHARS})")
        for t in c["targets"]:
            per_target[t] = per_target.get(t, 0) + 1
    sizes += [f"{t}: {k + 1} SCPs incl. FullAWSAccess (> {SCP_MAX_PER_TARGET})"
              for t, k in per_target.items() if k + 1 > SCP_MAX_PER_TARGET]
    check("AUD-11", "Selected policies respect AWS Organizations size and per-target quotas", sizes)
    return {"passed": all(c["passed"] for c in checks), "checks": checks}


# ---------------------------------------------------------------- rendering

AFT_CONTRACT = """# AFT module contract used by the account-request examples (PROPOSED)

Module: `aft-account-request` in the AFT *account request* repository
(github.com/aws-ia/terraform-aws-control_tower_account_factory, examples/account-request).

| Input | Value in these examples | Required substitution before use |
|---|---|---|
| `control_tower_parameters.AccountEmail` | `aws+<bu>-<env>@example.com` | Real, unique root mailbox per account |
| `control_tower_parameters.AccountName` | `<bu>-<env>` | Confirm naming standard |
| `control_tower_parameters.ManagedOrganizationalUnit` | `Finance-Prod` | Nested OU form `Finance-Prod (ou-xxxx-xxxxxxxx)`, real OU id |
| `control_tower_parameters.SSOUserEmail` | `<bu>-owner@example.com` | Real IAM Identity Center user |
| `control_tower_parameters.SSOUserFirstName` / `SSOUserLastName` | `Platform` / `Owner` | Real user names |
| `account_tags` | CostCenter, DataClassification, Environment, ManagedBy, Owner | Confirm tag values with FinOps |
| `change_management_parameters` | requester + request text | Ticket reference |
| `custom_fields.vpc_cidr` | allocated CIDR | Consumed by your account-customization Terraform (not by AFT itself) |
| `account_customizations_name` | `workload-baseline` | Name of an existing folder in the AFT account-customizations repository |
| `source` | `./modules/aft-account-request` | Path used in your account-request repository |

Prerequisites outside this proposal: Control Tower landing zone, AFT management account and pipeline,
the proposed OUs created and registered with Control Tower, and the selected SCPs attached.
"""


def _json(obj: Any) -> str:
    return json.dumps(obj, indent=2, sort_keys=True) + "\n"


def render_account_requests(req: dict[str, Any], design: dict[str, Any], network: dict[str, Any]) -> dict[str, str]:
    cidr_by_account = {v["account"]: v["cidr"] for v in network["vpcs"]}
    files = {}
    ou_ids = {o["name"]: o.get("id") for o in design["organizational_units"]}
    sso = design.get("sso", {"first_name": "Platform", "last_name": "Owner"})
    example = design.get("example_values", True)
    for acct in design["accounts"]:
        ou_id = ou_ids.get(acct["ou"])
        if example:
            header = ("# PROPOSED account request - EXAMPLE VALUES, NOT DEPLOYABLE AS-IS.\n"
                      "# Substitute e-mails, SSO user and OU id first: see ../AFT_MODULE_CONTRACT.md\n\n")
        else:
            header = ("# PROPOSED account request generated by LZ-Agent. Review before merging.\n"
                      + ("" if ou_id else "# The OU does not exist yet: create and register it, then use 'Name (ou-id)'.\n")
                      + "\n")
        files[f"proposal/account-requests/{acct['name']}.tf"] = header + render_account_request(
            acct, req, cidr_by_account.get(acct["name"]),
            managed_ou=f"{acct['ou']} ({ou_id})" if ou_id else None,
            sso_first_name=sso["first_name"], sso_last_name=sso["last_name"],
            customization=design.get("account_customizations_name"))
    return files


def render_review(req: dict[str, Any], design: dict[str, Any], network: dict[str, Any], *,
                  controls: list[dict[str, Any]], audit: dict[str, Any], assumptions: list[str],
                  intake_mode: str = INTAKE_MODE) -> str:
    bu = req["business_units"][0]
    bu_names = ", ".join(f"`{b['name']}`" for b in req["business_units"])
    new_ous = [o["name"] for o in design["organizational_units"] if o.get("status") != "existing"]
    reused = [f"{o['name']} ({o['id']})" for o in design["organizational_units"] if o.get("status") == "existing"]
    parent = design.get("workloads_parent", "Workloads")
    rows = [
        f"# REVIEW: proposed workload accounts for {bu_names}",
        "",
        "**Status: READY FOR REVIEW (PROPOSED - nothing has been deployed)**  ",
        f"**Requirement digest:** `{design['requirement_digest'][:16]}`  ",
        f"**Intake mode:** {intake_mode}",
        "",
        "## Change summary",
        f"- New OUs (under existing `{parent}`): {', '.join(new_ous) or 'none'}",
        *([f"- Existing OUs reused: {', '.join(reused)}"] if reused else []),
        f"- New workload accounts: {', '.join(a['name'] for a in design['accounts'])}",
        f"- New VPC allocations: {', '.join(v['cidr'] for v in network['vpcs'])}",
        f"- Policies selected: {', '.join(c['name'] for c in controls if c['selected'])}",
        "",
        "## Inputs",
        f"- Request: {req['change']['reason']}",
        f"- Business unit(s): {bu_names}; environments: {', '.join(bu['environments'])}; region (design intent): "
        f"`{req['home_region']}`",
        f"- VPC supernet: `{network['supernet']}`; VPC size per environment: "
        + ", ".join(f"{e} /{p}" for e, p in req["network"]["prefix_by_environment"].items()),
        "",
        "### Occupied-CIDR inventory",
        "| Line | CIDR | Description | Relation |",
        "|---|---|---|---|",
        *[f"| {r['line']} | {r['cidr']} | {r['description'] or '-'} | {r['relation']} |" for r in network["inventory"]],
        *([] if network["inventory"] else ["| - | - | (empty inventory) | - |"]),
        "",
        "## Network allocation",
        f"Policy: {network['allocation_policy']}.",
        "",
        "| VPC | Account | CIDR | Reason |",
        "|---|---|---|---|",
        *[f"| {v['name']} | {v['account']} | {v['cidr']} | {v['reason']} |" for v in network["vpcs"]],
        "",
        "## Proposed accounts",
        "| Account | OU | Root e-mail (EXAMPLE) | VPC | AFT request |",
        "|---|---|---|---|---|",
        *[f"| {a['name']} | {a['ou']} | {a['email']} | "
          f"{next(v['cidr'] for v in network['vpcs'] if v['account'] == a['name'])} | account-requests/{a['name']}.tf |"
          for a in design["accounts"]],
        "",
        "## Foundation dependencies (not proposed here; must already exist)",
        *[f"- {d['name']} ({d['kind']}): {d['status']}" for d in design["foundation_dependencies"]],
        "",
        "## Governance controls",
        "| ID | Control | Targets | Selected | Statically validated | Enforcement tested |",
        "|---|---|---|---|---|---|",
        *[f"| {c['id']} | {c['name']} | {', '.join(c['targets'])} | {'yes' if c['selected'] else 'no (foundation)'} | "
          f"{'yes' if c['statically_validated'] else 'no'} | no (requires a sandbox AWS organization) |" for c in controls],
        "",
        "## Independent audit",
        "| Check | Description | Result |",
        "|---|---|---|",
        *[f"| {c['id']} | {c['description']} | {'PASS' if c['passed'] else 'FAIL: ' + '; '.join(c['details'])} |"
          for c in audit["checks"]],
        "",
        "## Assumptions",
        *[f"- {a}" for a in assumptions],
        "",
        "## Outstanding deployment prerequisites",
        "- Substitute example e-mails, SSO user and OU ids (see AFT_MODULE_CONTRACT.md).",
        "- Create the proposed OUs and register them with Control Tower.",
        "- Commit the account requests to the AFT account-request repository through the normal PR process.",
        "- Attach the selected SCPs and confirm the foundation controls (FND-01, FND-02) are attached at Root.",
        "- Test control enforcement in a sandbox organization; not done by this prototype.",
        "- Live integrations not in this prototype: GitHub PR publishing, AWS Transform discovery, "
        "Bedrock/AgentCore hosting, AFT deployment.",
        "",
        "## Reviewer checklist",
        "- [ ] Business unit, environments and region match the request",
        "- [ ] Occupied ranges in the inventory are complete and current",
        "- [ ] Allocated CIDRs do not collide with networks outside this inventory",
        "- [ ] OU placement (prod vs non-prod) is correct",
        "- [ ] Selected controls are appropriate; foundation controls are confirmed in place",
        "- [ ] Example values will be substituted before any AFT commit",
        "",
    ]
    return "\n".join(rows)


def render_stage(req: dict[str, Any], design: dict[str, Any], network: dict[str, Any]) -> dict[str, str]:
    """Account-request examples plus the selected policy documents."""
    files = render_account_requests(req, design, network)
    files.update({f"proposal/policies/{c['name']}.json": _json(policy_document(c, req))
                  for c in design["controls"] if c["selected"]})
    return files


def proposal_files(req: dict[str, Any], design: dict[str, Any], network: dict[str, Any], audit: dict[str, Any],
                   assumptions: list[str], *, intake_mode: str = INTAKE_MODE) -> dict[str, str]:
    """Machine-readable proposal documents and REVIEW.md (deterministic)."""
    return {
        "proposal/requirement.json": _json(req),
        "proposal/design.json": _json(design),
        "proposal/network.json": _json(network),
        "proposal/controls.json": _json(design["controls"]),
        "proposal/audit.json": _json(audit),
        "proposal/AFT_MODULE_CONTRACT.md": AFT_CONTRACT,
        "proposal/REVIEW.md": render_review(req, design, network, controls=design["controls"], audit=audit,
                                            assumptions=assumptions, intake_mode=intake_mode),
    }


def build_proposal(req: dict[str, Any], inventory: list[dict[str, Any]], assumptions: list[str],
                   stage: Callable[[str], Any], *, profile: OrgProfile = DEMO_PROFILE,
                   org: OrgSnapshot | None = None) -> tuple[dict[str, str], dict[str, Any]]:
    """Run design -> allocation -> rendering -> audit. Returns ``(files, audit)``; raises Stop."""
    with stage("design") as s:
        design = design_stage(req, profile, org)
        s["summary"] = (f"{len(design['accounts'])} workload accounts in OUs "
                        f"{', '.join(o['name'] for o in design['organizational_units'])}; "
                        f"{sum(c['selected'] for c in design['controls'])} controls selected")
    with stage("allocation") as s:
        network = allocation_stage(req, design, inventory)
        s["summary"] = "; ".join(f"{v['account']} -> {v['cidr']}" for v in network["vpcs"])
    with stage("rendering") as s:
        files = render_stage(req, design, network)
        s["summary"] = f"{len(files)} files rendered (account requests + policies)"
    with stage("audit") as s:
        audit = audit_proposal(req, design, network, inventory, files)
        passed = sum(c["passed"] for c in audit["checks"])
        s["summary"] = f"{passed}/{len(audit['checks'])} independent checks passed"
        if not audit["passed"]:
            raise Stop(BLOCKED, [Issue(f"AUDIT-{c['id']}", "proposal", f"{c['description']}: {'; '.join(c['details'])}",
                                       "The proposal was not published. Correct the input or report a defect.")
                                 for c in audit["checks"] if not c["passed"]])
        # Policy size/quota checks passed above, so selected controls are statically validated.
        for c in design["controls"]:
            c["statically_validated"] = bool(c["selected"])
    files.update(proposal_files(req, design, network, audit, assumptions))
    return files, audit


# ---------------------------------------------------------------- attempts and run directories

@dataclass
class Attempt:
    run_id: str
    run_dir: Path
    status: str
    stages: list[dict[str, Any]] = field(default_factory=list)
    issues: list[dict[str, str]] = field(default_factory=list)
    questions: dict[str, str] = field(default_factory=dict)
    resolved: dict[str, str] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)

    def read(self, rel: str) -> str:
        return (self.run_dir / rel).read_text(encoding="utf-8")


def _utc(now: Callable[[], datetime]) -> str:
    return now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def run_attempt(form: Mapping[str, str], out_root: Path, now: Callable[[], datetime] | None = None,
                profile: OrgProfile = DEMO_PROFILE, org: OrgSnapshot | None = None) -> Attempt:
    """Execute one attempt into a fresh run directory and return its outcome."""
    clock = now or (lambda: datetime.now(UTC))
    run_id = clock().astimezone(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)
    run_dir = Path(out_root) / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    attempt = Attempt(run_id=run_id, run_dir=run_dir, status=BLOCKED)
    created = _utc(clock)

    class _Stage:
        def __init__(self, name: str) -> None:
            self.record: dict[str, Any] = {"name": name, "status": "running", "started_at": _utc(clock)}
            attempt.stages.append(self.record)

        def __enter__(self) -> dict[str, Any]:
            return self.record

        def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            self.record["finished_at"] = _utc(clock)
            if exc is None:
                self.record["status"] = "passed"
            elif isinstance(exc, ClarificationNeeded):
                self.record["status"] = "needs input"
            else:
                self.record["status"] = "failed"
                self.record.setdefault("summary", "; ".join(
                    i.code for i in exc.issues) if isinstance(exc, Stop) else type(exc).__name__)

    files: dict[str, str] = {}
    req: dict[str, Any] | None = None
    inventory: list[dict[str, Any]] = []
    try:
        with _Stage("intake") as s:
            s["summary"] = INTAKE_MODE
            req, inventory, assumptions, attempt.resolved = normalize(form, profile)
        files, _ = build_proposal(req, inventory, assumptions, _Stage, profile=profile, org=org)
        attempt.status = READY
    except ClarificationNeeded as need:
        attempt.status = NEEDS_INPUT
        attempt.questions = {f: QUESTIONS.get(f, f"Please provide {f}") for f in need.fields}
        attempt.resolved = dict(need.partial)
    except Stop as stop:
        attempt.status = stop.status
        attempt.issues = [i.to_dict() for i in stop.issues]
        if not attempt.resolved:
            attempt.resolved = {k: _clean(form, k) for k in FORM_FIELDS}

    if attempt.status == READY:
        with _Stage("publish") as s:
            for rel, content in files.items():
                p = run_dir / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(content.encode("utf-8"))
            s["summary"] = f"{len(files)} proposal files written"
    else:
        (run_dir / "STATUS.md").write_text(_status_md(attempt), encoding="utf-8")

    summary: dict[str, Any] = {k: v for k, v in attempt.resolved.items() if k != "inventory_csv"}
    summary["inventory_rows"] = [r["cidr"] for r in inventory] if req else None
    run_record = {
        "run_id": run_id, "status": attempt.status, "created_at": created, "finished_at": _utc(clock),
        "intake_mode": INTAKE_MODE, "input_summary": summary, "stages": attempt.stages,
        "questions": attempt.questions, "issues": attempt.issues,
    }
    (run_dir / "run.json").write_text(_json(run_record), encoding="utf-8")
    attempt.files = sorted(p.relative_to(run_dir).as_posix() for p in run_dir.rglob("*") if p.is_file())
    return attempt


def _status_md(attempt: Attempt) -> str:
    lines = [f"# Attempt {attempt.run_id}: {attempt.status}", "",
             "No review bundle was published for this attempt.", ""]
    if attempt.questions:
        lines += ["## Questions", *[f"- **{k}**: {q}" for k, q in attempt.questions.items()], ""]
    if attempt.issues:
        lines += ["## Issues", *[f"- **{i['code']}** ({i['field']}): {i['message']} Fix: {i['fix']}" for i in attempt.issues], ""]
    return "\n".join(lines)


def safe_run_file(out_root: Path, run_id: str, rel: str) -> Path | None:
    """Resolve a requested artifact path, confined to one generated run directory."""
    if not RUN_ID.fullmatch(run_id) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}", rel) or ".." in rel.split("/"):
        return None
    base = (Path(out_root) / "runs" / run_id).resolve()
    target = (base / rel).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        return None
    return target
