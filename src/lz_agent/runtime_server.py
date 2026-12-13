"""HTTP runtime for Amazon Bedrock AgentCore Runtime (bring-your-own-container), stdlib only.

Implements the runtime's HTTP contract on port 8080:
    GET  /ping          -> {"status": "Healthy"}
    POST /invocations   -> body {"action": "start"|"reply"|"status"|"import_ranges", ...} (see service.py)

    python -m lz_agent.runtime_server --port 8080 --out /tmp/lz-sessions

Configuration comes from environment variables (LZ_MODEL_PROVIDER, LZ_MODEL, LZ_REVIEWER_*,
LZ_SESSION_BUCKET for durable sessions in S3, LZ_PROFILE_PATH for the organization profile).
Authentication of callers is done by AgentCore (inbound auth with the organization's IdP);
this server adds no credentials of its own and never approves or publishes.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .agentic.agent import AgentRunner
from .agentic.models import make_client, make_reviewer_client
from .profile import DEMO_PROFILE, load_profile
from .service import handle

MAX_BODY = 2 * 1024 * 1024


def make_runner_from_env(out: Path, env: dict[str, str] | None = None) -> AgentRunner:
    env = dict(os.environ if env is None else env)
    profile = load_profile(Path(env["LZ_PROFILE_PATH"])) if env.get("LZ_PROFILE_PATH") else DEMO_PROFILE
    max_tokens = int(env["LZ_MAX_TOKENS"]) if env.get("LZ_MAX_TOKENS") else None
    return AgentRunner(make_client(env), out, review_model=make_reviewer_client(env), profile=profile,
                       max_total_tokens=max_tokens)


def make_handler(runner: AgentRunner) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "LZAgentRuntime/0.2"

        def _json(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/ping":
                self._json(HTTPStatus.OK, {"status": "Healthy"})
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/invocations":
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "payload too large"})
                return
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(payload, dict):
                    raise ValueError("payload must be a JSON object")
                result = handle(str(payload.get("action", "start")), payload, runner)
                self._json(HTTPStatus.OK, result)
            except (ValueError, KeyError) as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

        def log_message(self, fmt: str, *args: Any) -> None:  # structured, one line per request
            print(json.dumps({"event": "http", "detail": fmt % args}), flush=True)

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LZ-Agent AgentCore runtime server")
    parser.add_argument("--host", default="0.0.0.0")  # noqa: S104 - container networking; AgentCore fronts it
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "lz-sessions")
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(make_runner_from_env(args.out)))
    print(json.dumps({"event": "start", "port": args.port}), flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
