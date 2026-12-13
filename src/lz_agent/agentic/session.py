"""Agent session: conversation, tool state and trace, persisted after every step.

Persisting each step makes a session resumable across HTTP requests (clarification
replies) and gives a complete, auditable record of what the agent did.
"""

from __future__ import annotations

import json
import os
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


class S3SessionStore:
    """Durable session storage for stateless runtimes (AgentCore): mirrors each session folder to S3.

    Enabled by ``LZ_SESSION_BUCKET`` (and optional ``LZ_SESSION_PREFIX``); uses boto3 unless a client
    is injected. Local disk stays the working copy; S3 is the source of truth across instances.
    """

    def __init__(self, bucket: str, prefix: str = "lz-agent/sessions", client: Any = None) -> None:
        if client is None:
            import boto3  # noqa: PLC0415 (optional dependency)

            client = boto3.client("s3")
        self.bucket, self.prefix, self.client = bucket, prefix.strip("/"), client

    def push(self, session_dir: Path, session_id: str) -> None:
        for path in sorted(p for p in session_dir.rglob("*") if p.is_file()):
            key = f"{self.prefix}/{session_id}/{path.relative_to(session_dir).as_posix()}"
            self.client.put_object(Bucket=self.bucket, Key=key, Body=path.read_bytes(), ServerSideEncryption="AES256")

    def pull(self, root: Path, session_id: str) -> bool:
        base = f"{self.prefix}/{session_id}/"
        found = False
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": base}
            if token:
                kwargs["ContinuationToken"] = token
            resp = self.client.list_objects_v2(**kwargs)
            for obj in resp.get("Contents", []):
                rel = obj["Key"][len(base):]
                if not rel or ".." in rel.split("/"):
                    continue
                target = Path(root) / "agent_sessions" / session_id / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(self.client.get_object(Bucket=self.bucket, Key=obj["Key"])["Body"].read())
                found = True
            token = resp.get("NextContinuationToken")
            if not token:
                return found


_STORE: list[Any] = []  # [store] once configured; empty list = not yet resolved


def configure_store(store: Any) -> None:
    """Set (or clear with None) the session store explicitly; tests and runtimes call this."""
    _STORE[:] = [store]


def get_store() -> Any:
    if not _STORE:
        bucket = os.environ.get("LZ_SESSION_BUCKET", "")
        _STORE.append(S3SessionStore(bucket, os.environ.get("LZ_SESSION_PREFIX", "lz-agent/sessions")) if bucket else None)
    return _STORE[0]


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
    artifacts: dict[str, str] = field(default_factory=dict)   # name -> text (e.g. AWS Transform network export)
    profile: dict[str, Any] = field(default_factory=dict)     # organization profile (raw, validated)
    tokens_used: int = 0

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
        store = get_store()
        if store is not None:
            store.push(d, self.session_id)
        return d

    @classmethod
    def load(cls, root: Path, session_id: str) -> Session:
        if not SESSION_ID.fullmatch(session_id):
            raise KeyError("invalid session id")
        path = Path(root) / "agent_sessions" / session_id / "session.json"
        store = get_store()
        if store is not None:
            store.pull(Path(root), session_id)  # refresh from the durable copy (another instance may have advanced it)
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
