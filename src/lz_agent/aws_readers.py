"""Read-only AWS readers used by the agent tools and the post-deployment phase.

Every function takes a ``client_for(service, region=None)`` factory, so tests inject fakes
and production passes a boto3 session. Only List/Describe/Get calls are made here; the
IAM policy in ``deploy/iam/agent-readonly-policy.json`` grants exactly these.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from .profile import OrgSnapshot

ClientFor = Callable[..., Any]


def _pages(client: Any, operation: str, key: str, **kwargs: Any) -> Iterable[dict[str, Any]]:
    if hasattr(client, "can_paginate") and client.can_paginate(operation):
        for page in client.get_paginator(operation).paginate(**kwargs):
            yield from page.get(key, [])
    else:
        token = None
        while True:
            call = dict(kwargs, **({"NextToken": token} if token else {}))
            resp = getattr(client, operation)(**call)
            yield from resp.get(key, [])
            token = resp.get("NextToken")
            if not token:
                break


def read_org_snapshot(client_for: ClientFor, max_depth: int = 5) -> OrgSnapshot:
    """OU names -> ids (whole tree, breadth-first) and all accounts. Read-only."""
    org = client_for("organizations")
    roots = list(_pages(org, "list_roots", "Roots"))
    ous: dict[str, str] = {}
    frontier = [(r["Id"], 0) for r in roots]
    while frontier:
        parent, depth = frontier.pop(0)
        if depth >= max_depth:
            continue
        for ou in _pages(org, "list_organizational_units_for_parent", "OrganizationalUnits", ParentId=parent):
            ous.setdefault(ou["Name"], ou["Id"])  # first (shallowest) wins on duplicate names
            frontier.append((ou["Id"], depth + 1))
    accounts = [{"name": a.get("Name", ""), "email": a.get("Email", ""), "id": a.get("Id", ""), "status": a.get("Status", "")}
                for a in _pages(org, "list_accounts", "Accounts")]
    return OrgSnapshot(ous=ous, accounts=accounts, source="aws-organizations")


def find_account(client_for: ClientFor, name: str, email: str) -> dict[str, Any] | None:
    org = client_for("organizations")
    for a in _pages(org, "list_accounts", "Accounts"):
        if a.get("Email", "").lower() == email.lower() or a.get("Name", "").lower() == name.lower():
            return dict(a)
    return None


def account_parent_ou(client_for: ClientFor, account_id: str) -> dict[str, str] | None:
    org = client_for("organizations")
    parents = org.list_parents(ChildId=account_id).get("Parents", [])
    if not parents:
        return None
    pid = parents[0]["Id"]
    if parents[0].get("Type") == "ORGANIZATIONAL_UNIT":
        ou = org.describe_organizational_unit(OrganizationalUnitId=pid)["OrganizationalUnit"]
        return {"id": pid, "name": ou.get("Name", "")}
    return {"id": pid, "name": "Root"}


def account_tags(client_for: ClientFor, account_id: str) -> dict[str, str]:
    org = client_for("organizations")
    return {t["Key"]: t["Value"] for t in _pages(org, "list_tags_for_resource", "Tags", ResourceId=account_id)}


def vpc_cidrs(ec2: Any) -> list[str]:
    out = []
    for vpc in _pages(ec2, "describe_vpcs", "Vpcs"):
        for assoc in vpc.get("CidrBlockAssociationSet", []):
            if assoc.get("CidrBlockState", {}).get("State") in {"associated", None}:
                out.append(assoc["CidrBlock"])
    return out
