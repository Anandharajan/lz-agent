"""Architect agent: requirement -> organisational design (OUs, accounts, SCPs).

Design split (see ADR-004):
* Structure is produced by deterministic, reviewable rules aligned with the AWS
  Security Reference Architecture, so identical input always yields identical
  output and the result can be unit-tested.
* The LLM (optional) only contributes human-readable rationale for the PR.
  Its text never changes structure, so a hallucination cannot alter infrastructure.
"""

from __future__ import annotations

import logging
from typing import Any

from .. import scp_library
from ..contracts import digest, validate
from ..llm import LLMClient

log = logging.getLogger(__name__)

CORE_OUS = [("Security", "Root"), ("Infrastructure", "Root"), ("Workloads", "Root"),
            ("Sandbox", "Root"), ("Suspended", "Root")]


def _email(req: dict[str, Any], account: str) -> str:
    # Plus-addressing keeps one mailbox while giving every account a unique root email.
    return f"aws+{req['org_name']}-{account}@{req['account_email_domain']}"


def _tags(req: dict[str, Any], **values: str) -> dict[str, str]:
    owner = values.pop("Owner", f"platform@{req['account_email_domain']}")
    base = {"Owner": owner, "CostCenter": "platform", "Environment": "shared",
            "DataClassification": "internal", "ManagedBy": "lz-agent"}
    base.update(values)
    return {k: base.get(k, "unset") for k in sorted(set(req["tags"]["mandatory"]) | {"ManagedBy"})}


def design_organization(req: dict[str, Any], llm: LLMClient | None = None) -> dict[str, Any]:
    """Return a partial design (everything except ``network.vpcs``)."""
    ous: list[dict[str, str]] = [{"name": n, "parent": p} for n, p in CORE_OUS]
    accounts: list[dict[str, Any]] = [
        {"name": "log-archive", "ou": "Security", "kind": "security"},
        {"name": "audit", "ou": "Security", "kind": "security"},
        {"name": "network", "ou": "Infrastructure", "kind": "network"},
        {"name": "shared-services", "ou": "Infrastructure", "kind": "core"},
    ]
    for a in accounts:
        a.update(email=_email(req, a["name"]), business_unit=None, environment=None,
                 compliance=[], tags=_tags(req))

    rationale = [
        "Core OUs follow the AWS Security Reference Architecture (Security, Infrastructure, Workloads, Sandbox, Suspended).",
        "Log Archive and Audit accounts are isolated in the Security OU; Control Tower manages them.",
    ]
    pci_ous: list[str] = []
    env_ous: set[str] = set()
    for bu in req["business_units"]:
        compliant = "pci-dss" in bu.get("compliance", [])
        parent = "Workloads-PCI" if compliant else "Workloads"
        if compliant and "Workloads-PCI" not in [o["name"] for o in ous]:
            ous.append({"name": "Workloads-PCI", "parent": "Workloads"})
            rationale.append("PCI-scoped workloads get a dedicated OU so stricter SCPs and controls "
                             "apply only to the cardholder-data environment.")
        for env in bu["environments"]:
            ou_name = f"{parent}-{'Prod' if env == 'prod' else 'NonProd'}"
            if ou_name not in env_ous:
                env_ous.add(ou_name)
                ous.append({"name": ou_name, "parent": parent})
                if compliant:
                    pci_ous.append(ou_name)
            name = f"{bu['name']}-{env}"
            accounts.append({
                "name": name, "ou": ou_name, "kind": "workload", "email": _email(req, name),
                "business_unit": bu["name"], "environment": env,
                "compliance": list(bu.get("compliance", [])),
                "tags": _tags(req, Environment=env, CostCenter=bu["name"],
                              Owner=bu.get("owner_email", f"{bu['name']}@{req['account_email_domain']}"),
                              DataClassification="confidential" if compliant else "internal"),
            })

    scps = [
        {"name": "DenyLeaveOrganization", "targets": ["Root"], "document": scp_library.deny_leave_organization()},
        {"name": "ProtectSecurityBaseline", "targets": ["Root"], "document": scp_library.protect_security_baseline()},
        {"name": "RegionRestriction", "targets": ["Workloads", "Infrastructure", "Sandbox"],
         "document": scp_library.region_restriction(req["governed_regions"])},
        {"name": "WorkloadHardening", "targets": ["Workloads"], "document": scp_library.workload_hardening()},
    ]
    if pci_ous:
        scps.append({"name": "PciControls", "targets": ["Workloads-PCI"], "document": scp_library.pci_controls()})
    rationale.append(f"Region restriction limits workloads to {', '.join(req['governed_regions'])}; "
                     "global services and the Control Tower execution role are exempt.")

    if llm is not None:
        try:
            text = llm.complete(
                "You are a principal AWS architect. Explain design decisions concisely for a PR reviewer. "
                "Do not propose changes.",
                f"Requirement: {req}\nOUs: {ous}\nAccounts: {[a['name'] for a in accounts]}",
            )
            rationale.extend(line.strip("-* ").strip() for line in text.splitlines() if line.strip())
        except Exception as exc:  # rationale is best-effort; never block the pipeline on it
            log.warning("LLM rationale skipped: %s", exc)

    return {
        "schema_version": "1.0",
        "requirement_digest": digest(req),
        "organizational_units": ous,
        "accounts": accounts,
        "scps": scps,
        "rationale": rationale,
    }


def finalize(partial: dict[str, Any], network: dict[str, Any]) -> dict[str, Any]:
    """Merge the Network agent's output and enforce the design contract."""
    return validate("design", {**partial, "network": network})
