"""Import occupied address ranges from network artifacts (AWS Transform / LZA / IaC exports).

AWS Transform network migration can export the translated network as Landing Zone
Accelerator ``network-config``, CloudFormation (also what CDK synthesizes) or Terraform.
This module extracts every IPv4 CIDR those artifacts declare for VPCs and subnets, so
the agent never allocates over a network that is about to be (or already is) built.

Pure functions, standard library only; YAML is handled without PyYAML (CloudFormation
YAML uses custom tags such as ``!Ref`` that a plain YAML loader rejects anyway).
"""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any

CIDR_KEYS = {"cidrblock", "ipv4cidrblock", "cidr", "cidrs", "cidr_block", "cidr_blocks", "ipv4_cidr_block"}
_CIDR = r"(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})"
_KEYED = re.compile(r"(?i)\b(cidr_block|cidr_blocks|CidrBlock|ipv4CidrBlock|ipv4_cidr_block|cidrs?)\b\s*[:=]\s*\[?\s*[\"']?" + _CIDR)
_LIST_ITEM = re.compile(r"^\s*-\s*[\"']?" + _CIDR + r"[\"']?\s*$")
_NAME = re.compile(r"(?i)^\s*-?\s*name\s*:\s*[\"']?([A-Za-z0-9_.-]+)")
_TF_RESOURCE = re.compile(r'resource\s+"(aws_vpc|aws_subnet|aws_vpc_ipv4_cidr_block_association)"\s+"([^"]+)"')


class ArtifactError(ValueError):
    """The artifact could not be read or contains no IPv4 ranges."""


def _norm(cidr: str) -> str | None:
    try:
        net = ipaddress.ip_network(cidr.strip(), strict=False)
    except ValueError:
        return None
    return str(net) if net.version == 4 and net.prefixlen > 0 else None


def _walk(obj: Any, path: list[str], label: str, out: list[tuple[str, str]]) -> None:
    if isinstance(obj, dict):
        name = obj.get("name") or obj.get("Name")
        here = [*path, str(name)] if isinstance(name, str) else path
        for key, value in obj.items():
            if str(key).lower() in CIDR_KEYS:
                values = value if isinstance(value, list) else [value]
                for v in values:
                    if isinstance(v, str) and (c := _norm(v)):
                        out.append((c, f"{label}: {'/'.join([*here, str(key)])}"))
            else:
                under_resources = bool(here) and here[-1] == "Resources"
                keep = under_resources or str(key) == "Resources"
                _walk(value, [*here, str(key)] if keep else here, label, out)
    elif isinstance(obj, list):
        for item in obj:
            _walk(item, path, label, out)


def _from_text(text: str, label: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    context, in_cidr_list, list_indent = "", False, -1
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//")):
            continue
        indent = len(line) - len(line.lstrip())
        tf = _TF_RESOURCE.search(line)
        if tf:
            context = f"{tf.group(1)}.{tf.group(2)}"
        name = _NAME.match(line)
        if name:
            context = name.group(1)
        if in_cidr_list:
            item = _LIST_ITEM.match(line)
            if item and indent >= list_indent:
                if c := _norm(item.group(1)):
                    out.append((c, f"{label}: {context or 'cidrs'}"))
                continue
            in_cidr_list = False
        if re.match(r"(?i)^\s*-?\s*(cidrs|cidr_blocks)\s*:\s*$", line):
            in_cidr_list, list_indent = True, indent
            continue
        for match in _KEYED.finditer(line):
            if c := _norm(match.group(2)):
                out.append((c, f"{label}: {context or match.group(1)}"))
        if re.search(r"(?i)cidr_blocks\s*=\s*\[", line):  # Terraform list on one line
            for raw in re.findall(_CIDR, line.split("[", 1)[1]):
                if c := _norm(raw):
                    out.append((c, f"{label}: {context or 'cidr_blocks'}"))
    return out


def extract_ranges(text: str, name: str = "artifact") -> list[dict[str, str]]:
    """Return de-duplicated ``[{"cidr", "description"}]`` declared in the artifact."""
    label = re.sub(r"[^A-Za-z0-9_.-]", "_", name)[:60] or "artifact"
    found: list[tuple[str, str]] = []
    try:
        _walk(json.loads(text), [], label, found)
    except (ValueError, TypeError):
        found = _from_text(text, label)
    seen: dict[str, str] = {}
    for cidr, desc in found:
        seen.setdefault(cidr, desc)
    if not seen:
        raise ArtifactError(f"No IPv4 CIDR ranges found in {label}. Supported: LZA network-config (YAML/JSON), "
                            "CloudFormation/CDK templates (JSON/YAML), Terraform (.tf).")
    return [{"cidr": c, "description": d[:120]} for c, d in
            sorted(seen.items(), key=lambda kv: (int(ipaddress.ip_network(kv[0]).network_address), kv[0]))]


def to_inventory_rows(ranges: list[dict[str, str]]) -> str:
    """Render ranges as inventory CSV rows (no header) for appending to an inventory."""
    return "".join(f"{r['cidr']},{r['description'].replace(',', ' ')}\n" for r in ranges)
