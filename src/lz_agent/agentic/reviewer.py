"""Reviewer agent: an independent, advisory critique of an audited proposal.

It never changes the proposal; its comments go to the human approver. With a model it
asks the LLM for structured JSON; without one (or if the model fails or answers badly)
it falls back to transparent heuristic checks, and says so.
"""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any

SYSTEM = """You are a senior AWS security and network reviewer. You review a PROPOSED landing-zone change that already
passed automated checks. Give advisory comments only; you cannot change the proposal.
Respond with ONLY a JSON object: {"verdict": "no-concerns" | "concerns", "comments": [{"severity": "info" | "warning",
"comment": "..."}]} with at most 6 comments. Base comments strictly on the data provided."""


def heuristic_review(req: dict[str, Any], design: dict[str, Any], network: dict[str, Any]) -> list[dict[str, str]]:
    comments: list[dict[str, str]] = []
    if not network.get("inventory"):
        comments.append({"severity": "warning", "comment": "No occupied ranges were supplied; the collision check is "
                         "only as good as the inventory. Confirm with the network team before approval."})
    vpcs = network.get("vpcs", [])
    prod = [ipaddress.IPv4Network(v["cidr"]) for v in vpcs if v["environment"] == "prod"]
    nonprod = [ipaddress.IPv4Network(v["cidr"]) for v in vpcs if v["environment"] != "prod"]
    if prod and nonprod:
        comments.append({"severity": "info", "comment": "Prod and non-prod VPCs come from the same supernet. Consider "
                         "separate summarizable blocks per environment if route tables or firewalls filter by environment."})
    small = [v["name"] for v in vpcs if v["prefix"] >= 24]
    if small:
        comments.append({"severity": "info", "comment": f"{', '.join(small)} are /24 or smaller (about 250 usable "
                         "addresses before AWS reservations). Confirm this is enough, e.g. for EKS or many subnets."})
    comments.append({"severity": "warning", "comment": "Foundation controls FND-01 and FND-02 are assumed attached at "
                     "Root. Verify in the organization before approving; this prototype cannot check them."})
    if any("pci-dss" in a.get("compliance", []) for a in design.get("accounts", [])):
        comments.append({"severity": "warning", "comment": "PCI scope detected: an inspection VPC and segmentation "
                         "evidence are required before workloads are deployed."})
    return comments


def review(model: Any, req: dict[str, Any], design: dict[str, Any], network: dict[str, Any],
           audit: dict[str, Any]) -> dict[str, Any]:
    if model is not None:
        payload = {"accounts": [{k: a[k] for k in ("name", "ou", "environment")} for a in design["accounts"]],
                   "controls": [{k: c[k] for k in ("id", "name", "selected", "targets")} for c in design["controls"]],
                   "vpcs": [{k: v[k] for k in ("name", "cidr", "reason")} for v in network["vpcs"]],
                   "inventory": network["inventory"], "audit_passed": audit["passed"],
                   "region": req["home_region"]}
        try:
            turn = model.respond(SYSTEM, [{"role": "user", "content": [{"type": "text", "text": json.dumps(payload)}]}], [])
            match = re.search(r"\{.*\}", turn.text, re.DOTALL)
            data = json.loads(match.group(0)) if match else {}
            comments = [{"severity": str(c.get("severity", "info"))[:10], "comment": str(c.get("comment", ""))[:600]}
                        for c in data.get("comments", [])[:6] if isinstance(c, dict) and c.get("comment")]
            if data.get("verdict") in {"no-concerns", "concerns"}:
                return {"reviewer": f"LLM reviewer ({getattr(model, 'label', 'model')})", "verdict": data["verdict"],
                        "comments": comments, "advisory": True}
        except Exception as exc:  # fall back, but record why
            fallback_note = f"LLM reviewer unavailable ({type(exc).__name__}); heuristic review used."
        else:
            fallback_note = "LLM reviewer returned an unusable answer; heuristic review used."
    else:
        fallback_note = "No model configured; heuristic review used."
    comments = heuristic_review(req, design, network)
    return {"reviewer": "heuristic reviewer (no LLM)", "note": fallback_note,
            "verdict": "concerns" if any(c["severity"] == "warning" for c in comments) else "no-concerns",
            "comments": comments, "advisory": True}
