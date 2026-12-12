"""Agent session: conversation, tool state and trace, persisted after every step.

Persisting each step makes a session resumable across HTTP requests (clarification
replies) and gives a complete, auditable record of what the agent did.
"""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SESSION_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}$")

RUNNING = "RUNNING"
NEEDS_INPUT = "NEEDS_INPUT"
READY = "READY_FOR_REVIEW"
BLOCKED = "BLOCKED"
REJECTED = "REJECTED"
ESCALATED = "ESCALATED"
APPROVED = "APPROVED"
TERMINAL = {READY, BLOCKED, REJECTED, ESCALATED, APPROVED}


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass
class Session:
    session_id: str
    request_text: str
    inventory_csv: str
    model_label: str
    created_at: str = field(default_factory=now_iso)
    status: str = RUNNING
    messages: list[dict[str, Any]] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)
    trace: list[dict[str, Any]] = field(default_factory=list)
    pending: dict[str, Any] | None = None   # {"tool_use_id", "question", "field", "other_results"}
    turns_used: int = 0
    outcome: dict[str, Any] = field(default_factory=dict)

    # ---- trace -------------------------------------------------------------------------
    def log(self, kind: str, **data: Any) -> None:
        """kind: model | tool | guardrail | human | system"""
        self.trace.append({"step": len(self.trace) + 1, "kind": kind, "at": now_iso(), **data})

    # ---- persistence ---------------------------------------------------------------------
    @staticmethod
    def new_id() -> str:
        return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)

    def directory(self, root: Path) -> Path:
        return Path(root) / "agent_sessions" / self.session_id

    def save(self, root: Path) -> Path:
        d = self.directory(root)
        d.mkdir(parents=True, exist_ok=True)
        (d / "session.json").write_text(json.dumps(asdict(self), indent=2, sort_keys=True), encoding="utf-8")
        return d

    @classmethod
    def load(cls, root: Path, session_id: str) -> Session:
        if not SESSION_ID.fullmatch(session_id):
            raise KeyError("invalid session id")
        path = Path(root) / "agent_sessions" / session_id / "session.json"
        if not path.is_file():
            raise KeyError("unknown session")
        return cls(**json.loads(path.read_text(encoding="utf-8")))


def safe_session_file(root: Path, session_id: str, rel: str) -> Path | None:
    """Resolve an artifact path confined to one session directory."""
    if not SESSION_ID.fullmatch(session_id) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}", rel) or ".." in rel.split("/"):
        return None
    base = (Path(root) / "agent_sessions" / session_id).resolve()
    target = (base / rel).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        return None
    return target
