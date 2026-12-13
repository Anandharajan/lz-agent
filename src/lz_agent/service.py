"""Transport-independent service API, shared by the AgentCore runtime server and the MCP server.

Actions (JSON in, JSON out):
    start   {request, inventory_csv?, artifacts?: {name: text}}  -> session summary
    reply   {session_id, answer}                                  -> session summary
    status  {session_id}                                          -> session summary (+ trace tail)
    import_ranges {name, text}                                    -> occupied ranges in a network artifact
Approval is deliberately NOT an action here: approving a proposal is a human step in the UI/CLI.
"""

from __future__ import annotations

from typing import Any

from .agentic.agent import AgentRunner
from .agentic.session import Session
from .netimport import ArtifactError, extract_ranges


def summarize(session: Session, trace_tail: int = 0) -> dict[str, Any]:
    out: dict[str, Any] = {"session_id": session.session_id, "status": session.status,
                           "orchestrator": session.model_label, "turns": session.turns_used,
                           "question": session.pending["question"] if session.pending else None,
                           "outcome": session.outcome}
    if trace_tail:
        out["trace"] = [{k: v for k, v in e.items() if k in {"step", "kind", "name", "text"}}
                        for e in session.trace[-trace_tail:]]
    return out


def handle(action: str, payload: dict[str, Any], runner: AgentRunner) -> dict[str, Any]:
    if action == "start":
        request = str(payload.get("request", "")).strip()
        if not request:
            raise ValueError("'request' is required")
        artifacts = payload.get("artifacts") or {}
        if not isinstance(artifacts, dict):
            raise ValueError("'artifacts' must be an object of name -> text")
        return summarize(runner.start(request, str(payload.get("inventory_csv", "")), artifacts=artifacts))
    if action == "reply":
        return summarize(runner.reply(str(payload.get("session_id", "")), str(payload.get("answer", ""))))
    if action == "status":
        return summarize(Session.load(runner.root, str(payload.get("session_id", ""))), trace_tail=20)
    if action == "import_ranges":
        try:
            return {"ranges": extract_ranges(str(payload.get("text", "")), str(payload.get("name", "artifact")))}
        except ArtifactError as exc:
            raise ValueError(str(exc)) from exc
    raise ValueError(f"unknown action {action!r}; expected start, reply, status or import_ranges")
