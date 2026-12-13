"""Minimal Model Context Protocol (MCP) server over stdio, standard library only.

Exposes LZ-Agent to any MCP client (AgentCore Gateway, IDE assistants, other agents):

    python -m lz_agent.mcp_server --out build [--provider bedrock-mantle --model <id>]

Implements the JSON-RPC 2.0 methods a tool server needs: ``initialize``, ``ping``,
``tools/list`` and ``tools/call`` (newline-delimited messages on stdin/stdout). Tool errors
are returned as ``isError`` results, protocol errors as JSON-RPC errors.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import IO, Any

from .agentic.agent import AgentRunner
from .agentic.models import make_client, make_reviewer_client
from .service import handle

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "lz-agent", "version": "0.2.0"}

TOOLS = [
    {"name": "lz_start", "description": "Start an LZ-Agent session: plan new AWS workload accounts from a plain-language "
     "request. Returns the session id, its status and any question the agent asks.",
     "inputSchema": {"type": "object", "required": ["request"], "properties": {
         "request": {"type": "string"}, "inventory_csv": {"type": "string", "description": "occupied CIDRs, header cidr,description"},
         "artifacts": {"type": "object", "additionalProperties": {"type": "string"},
                       "description": "network exports (LZA network-config, CloudFormation, Terraform) by name"}}}},
    {"name": "lz_reply", "description": "Answer the question an LZ-Agent session is waiting on.",
     "inputSchema": {"type": "object", "required": ["session_id", "answer"],
                     "properties": {"session_id": {"type": "string"}, "answer": {"type": "string"}}}},
    {"name": "lz_status", "description": "Get an LZ-Agent session's status, outcome and recent trace.",
     "inputSchema": {"type": "object", "required": ["session_id"], "properties": {"session_id": {"type": "string"}}}},
    {"name": "lz_import_ranges", "description": "Extract occupied IPv4 ranges from a network artifact "
     "(AWS Transform / LZA network-config, CloudFormation or Terraform).",
     "inputSchema": {"type": "object", "required": ["text"],
                     "properties": {"name": {"type": "string"}, "text": {"type": "string"}}}},
]
ACTIONS = {"lz_start": "start", "lz_reply": "reply", "lz_status": "status", "lz_import_ranges": "import_ranges"}


def _result(rid: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _error(rid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def dispatch(message: dict[str, Any], runner: AgentRunner) -> dict[str, Any] | None:  # noqa: PLR0911 - one return per JSON-RPC method
    rid, method = message.get("id"), message.get("method")
    if method is None or message.get("jsonrpc") != "2.0":
        return _error(rid, -32600, "Invalid Request")
    if rid is None:  # notification (e.g. notifications/initialized): no response
        return None
    params = message.get("params") or {}
    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return _result(rid, {"protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": SERVER_INFO})
    if method == "ping":
        return _result(rid, {})
    if method == "tools/list":
        return _result(rid, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        if name not in ACTIONS:
            return _error(rid, -32602, f"Unknown tool: {name}")
        try:
            out = handle(ACTIONS[name], dict(params.get("arguments") or {}), runner)
            return _result(rid, {"content": [{"type": "text", "text": json.dumps(out, default=str)}], "isError": False})
        except (ValueError, KeyError) as exc:
            return _result(rid, {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True})
    return _error(rid, -32601, f"Method not found: {method}")


def serve(runner: AgentRunner, stdin: IO[str] = sys.stdin, stdout: IO[str] = sys.stdout) -> None:
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response: dict[str, Any] | None = _error(None, -32700, "Parse error")
        else:
            response = dispatch(message, runner) if isinstance(message, dict) else _error(None, -32600, "Invalid Request")
        if response is not None:
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LZ-Agent MCP server (stdio)")
    parser.add_argument("--out", type=Path, default=Path("build"))
    parser.add_argument("--provider")
    parser.add_argument("--model")
    args = parser.parse_args(argv)
    env = dict(os.environ)
    if args.provider:
        env["LZ_MODEL_PROVIDER"] = args.provider
    if args.model:
        env["LZ_MODEL"] = args.model
    serve(AgentRunner(make_client(env), args.out, review_model=make_reviewer_client(env)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
