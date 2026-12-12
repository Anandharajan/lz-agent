"""Orchestrator: explicit state machine driving the specialist agents.

    RECEIVED -> SPEC_VALIDATED -> DESIGNED -> NETWORK_PLANNED -> IAC_GENERATED
             -> AUDITED --(findings, repairable, < max_repairs)--> REPAIRING -> IAC_GENERATED
             -> READY_FOR_REVIEW | ESCALATED | FAILED

Properties a reviewer can rely on:
* Idempotent: run id = digest(requirement); same input -> same change set.
* Bounded: at most ``max_repairs`` auditor/coder iterations, then human escalation.
* Auditable: every transition is recorded with timestamps and document digests.
* No AWS writes: output is a change set for a Pull Request; only CI applies after approval.
"""

from __future__ import annotations

import enum
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .agents import architect, auditor, iac_coder, network
from .contracts import ContractViolation, digest, validate
from .ipam import IPAMError
from .llm import LLMClient

log = logging.getLogger(__name__)
BLOCKING = {"critical", "high"}


class State(enum.StrEnum):
    RECEIVED = "RECEIVED"
    SPEC_VALIDATED = "SPEC_VALIDATED"
    DESIGNED = "DESIGNED"
    NETWORK_PLANNED = "NETWORK_PLANNED"
    IAC_GENERATED = "IAC_GENERATED"
    AUDITED = "AUDITED"
    REPAIRING = "REPAIRING"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"


@dataclass
class RunResult:
    run_id: str
    state: State
    design: dict[str, Any] | None = None
    files: dict[str, str] = field(default_factory=dict)
    findings: list[dict[str, Any]] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


class Publisher(Protocol):
    """Port for delivering the change set (GitHub PR, GitLab MR, or local dry run)."""

    def publish(self, result: RunResult, pr_body: str) -> str: ...


class DirectoryPublisher:
    """Dry-run publisher: writes the change set and PR body to a directory."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def publish(self, result: RunResult, pr_body: str) -> str:
        out = self.root / result.run_id[:12]
        for rel, content in result.files.items():
            p = out / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        (out / "PR_BODY.md").write_text(pr_body, encoding="utf-8")
        (out / "run.json").write_text(json.dumps(
            {"run_id": result.run_id, "state": result.state.value, "history": result.history,
             "findings": result.findings}, indent=2), encoding="utf-8")
        return str(out)


class Orchestrator:
    def __init__(
        self,
        llm: LLMClient | None = None,
        transform: network.TransformAdapter | None = None,
        max_repairs: int = 3,
        design_hook: Any = None,
    ) -> None:
        self.llm = llm
        self.transform = transform
        self.max_repairs = max_repairs
        self._design_hook = design_hook  # test seam: mutate the design to simulate a faulty agent

    def _record(self, result: RunResult, state: State, **info: Any) -> None:
        result.state = state
        result.history.append({"state": state.value, "at": round(time.time(), 3), **info})
        log.info("run %s -> %s %s", result.run_id[:12], state.value, info or "")

    def run(self, requirement: dict[str, Any]) -> RunResult:
        result = RunResult(run_id=digest(requirement), state=State.RECEIVED)
        self._record(result, State.RECEIVED)
        try:
            req = validate("requirement", requirement)
            self._record(result, State.SPEC_VALIDATED, requirement_digest=digest(req))

            partial = architect.design_organization(req, self.llm)
            if self._design_hook:
                self._design_hook(partial)
            self._record(result, State.DESIGNED, accounts=len(partial["accounts"]), ous=len(partial["organizational_units"]))

            net = network.plan_network(req, partial, self.transform)
            design = architect.finalize(partial, net)
            self._record(result, State.NETWORK_PLANNED, vpcs=len(net["vpcs"]))

            for iteration in range(self.max_repairs + 1):
                result.files = iac_coder.generate(design, req)
                self._record(result, State.IAC_GENERATED, iteration=iteration, files=len(result.files),
                             design_digest=digest(design))
                findings = auditor.audit(design, req)
                external = auditor.run_checkov(result.files)
                if external:
                    findings += external
                blocking = [f for f in findings if f["severity"] in BLOCKING]
                self._record(result, State.AUDITED, findings=len(findings), blocking=len(blocking))
                result.findings = findings
                if not blocking:
                    break
                if iteration == self.max_repairs:
                    self._record(result, State.ESCALATED, reason="repair budget exhausted")
                    result.design = design
                    return result
                design, unrepairable = iac_coder.repair(design, req, blocking)
                if unrepairable:
                    self._record(result, State.ESCALATED, reason="unrepairable findings",
                                 rules=sorted({f["rule"] for f in unrepairable}))
                    result.design = design
                    return result
                design = validate("design", design)
                self._record(result, State.REPAIRING, repaired=sorted({f["rule"] for f in blocking}))

            result.design = design
            self._record(result, State.READY_FOR_REVIEW)
        except (ContractViolation, IPAMError) as exc:
            result.error = str(exc)
            self._record(result, State.FAILED, error=type(exc).__name__)
        return result


def render_pr_body(result: RunResult, req: dict[str, Any]) -> str:
    d = result.design or {}
    lines = [
        f"## Landing zone change `{result.run_id[:12]}`",
        "",
        f"**Status:** {result.state.value}  ",
        f"**Requested by:** {req.get('change', {}).get('requested_by', 'n/a')}  ",
        f"**Ticket:** {req.get('change', {}).get('ticket', 'n/a')}",
        "",
        "### Summary",
        f"- OUs: {len(d.get('organizational_units', []))}, accounts: {len(d.get('accounts', []))}, "
        f"SCPs: {len(d.get('scps', []))}, VPCs: {len(d.get('network', {}).get('vpcs', []))}",
        f"- Topology: {d.get('network', {}).get('topology', 'n/a')}, inspection: {d.get('network', {}).get('inspection')}",
        "",
        "### Design rationale",
        *[f"- {r}" for r in d.get("rationale", [])],
        "",
        "### Address plan",
        "| VPC | Account | CIDR | Role |",
        "|---|---|---|---|",
        *[f"| {v['name']} | {v['account']} | {v['cidr']} | {v['role']} |" for v in d.get("network", {}).get("vpcs", [])],
        "",
        "### Audit findings",
        *([f"- **{f['severity']}** {f['rule']}: {f['message']}" for f in result.findings] or ["- None. All agent-side checks passed."]),
        "",
        "### Reviewer checklist",
        "- [ ] CI (terraform plan, Checkov, tflint, OPA) is green and re-verified independently",
        "- [ ] OU / account placement matches business ownership",
        "- [ ] Address plan does not collide with networks outside this repo",
        "- [ ] Cost estimate (Infracost) is acceptable",
        "",
        "> Generated by LZ-Agent. Agents cannot merge or apply; deployment happens only after approval.",
    ]
    return "\n".join(lines) + "\n"
