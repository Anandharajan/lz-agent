"""IaC Coder agent: design -> GitOps change set (AFT account requests, SCPs, network tfvars).

Code is rendered from templates, so output is byte-for-byte reproducible for
the same design (idempotent PRs, meaningful diffs). The ``repair`` step applies
deterministic fixes for auditor findings it knows how to resolve; anything else
is escalated to a human instead of letting a model improvise.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from .. import scp_library

ChangeSet = dict[str, str]  # relative path -> file content

# Shared accounts provisioned by the Control Tower landing zone itself (not by AFT).
CONTROL_TOWER_MANAGED = frozenset({"log-archive", "audit"})


def _hcl_str(value: str) -> str:
    return json.dumps(value)  # JSON string escaping is valid HCL string escaping


def _hcl_map(values: dict[str, str], indent: int = 4) -> str:
    pad = " " * indent
    width = max((len(k) for k in values), default=0)
    lines = [f"{pad}{k.ljust(width)} = {_hcl_str(v)}" for k, v in sorted(values.items())]
    return "{\n" + "\n".join(lines) + "\n" + " " * (indent - 2) + "}"


def render_account_request(acct: dict[str, Any], req: dict[str, Any], vpc_cidr: str | None, *,
                           managed_ou: str | None = None, sso_first_name: str = "Platform",
                           sso_last_name: str = "Owner", customization: str | None = None) -> str:
    """Render one AFT account request (aft-account-request repo, terraform/ folder).

    ``managed_ou`` overrides the OU value, e.g. the AFT nested-OU form ``Name (ou-xxxx-xxxxxxxx)``.
    """
    change = req.get("change", {})
    ct = {
        "AccountEmail": acct["email"],
        "AccountName": acct["name"],
        "ManagedOrganizationalUnit": managed_ou or acct["ou"],
        "SSOUserEmail": acct["tags"].get("Owner", acct["email"]),
        "SSOUserFirstName": sso_first_name,
        "SSOUserLastName": sso_last_name,
    }
    custom = {"business_unit": acct.get("business_unit") or "shared",
              "environment": acct.get("environment") or "shared"}
    if vpc_cidr:
        custom["vpc_cidr"] = vpc_cidr
    cm = {"change_requested_by": change.get("requested_by", "lz-agent"),
          "change_reason": change.get("reason", "landing zone change")}
    customization = customization or ("workload-baseline" if acct["kind"] == "workload" else f"{acct['kind']}-baseline")
    return (
        f'module "{acct["name"].replace("-", "_")}" {{\n'
        f'  source = "./modules/aft-account-request"\n\n'
        f"  control_tower_parameters = {_hcl_map(ct)}\n\n"
        f"  account_tags = {_hcl_map(acct['tags'])}\n\n"
        f"  change_management_parameters = {_hcl_map(cm)}\n\n"
        f"  custom_fields = {_hcl_map(custom)}\n\n"
        f"  account_customizations_name = {_hcl_str(customization)}\n"
        f"}}\n"
    )


def generate(design: dict[str, Any], req: dict[str, Any]) -> ChangeSet:
    vpc_by_account = {v["account"]: v["cidr"] for v in design["network"]["vpcs"] if v["role"] == "workload"}
    files: ChangeSet = {}
    for acct in design["accounts"]:
        if acct["name"] in CONTROL_TOWER_MANAGED:
            continue  # created by the Control Tower landing-zone setup, not vended through AFT
        files[f"aft-account-request/terraform/{acct['name']}.tf"] = render_account_request(
            acct, req, vpc_by_account.get(acct["name"])
        )
    attachments: dict[str, list[str]] = {}
    for scp in design["scps"]:
        files[f"scp/policies/{scp['name']}.json"] = json.dumps(scp["document"], indent=2, sort_keys=True) + "\n"
        attachments[scp["name"]] = scp["targets"]
    files["scp/attachments.auto.tfvars.json"] = json.dumps({"scp_attachments": attachments}, indent=2, sort_keys=True) + "\n"
    files["organization/ous.auto.tfvars.json"] = json.dumps(
        {"organizational_units": design["organizational_units"]}, indent=2) + "\n"
    files["network/network.auto.tfvars.json"] = json.dumps(design["network"], indent=2, sort_keys=True) + "\n"
    return files


# ---- deterministic repairs -------------------------------------------------------------

def _ensure_root_policy(design: dict[str, Any], name: str) -> None:
    if not any(s["name"] == name for s in design["scps"]):
        design["scps"].insert(0, {"name": name, "targets": ["Root"], "document": scp_library.LIBRARY[name]()})
    else:
        for s in design["scps"]:
            if s["name"] == name and "Root" not in s["targets"]:
                s["targets"].append("Root")


def _ensure_tags(design: dict[str, Any], req: dict[str, Any]) -> None:
    for acct in design["accounts"]:
        for key in req["tags"]["mandatory"]:
            acct["tags"].setdefault(key, "unset")


REPAIRS = {
    "LZ-SCP-001": lambda d, r, f: _ensure_root_policy(d, f["data"]["policy"]),
    "LZ-TAG-001": lambda d, r, f: _ensure_tags(d, r),
}


def repair(design: dict[str, Any], req: dict[str, Any], findings: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Apply known fixes. Returns ``(new_design, unrepairable_findings)``."""
    fixed = copy.deepcopy(design)
    unrepairable = []
    for f in findings:
        fixer = REPAIRS.get(f["rule"])
        if fixer is None:
            unrepairable.append(f)
        else:
            fixer(fixed, req, f)
    return fixed, unrepairable
