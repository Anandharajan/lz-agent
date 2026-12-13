"""Alternative entrypoint using the Bedrock AgentCore Python SDK (``pip install bedrock-agentcore``).

Use this with the AgentCore starter toolkit if you prefer the SDK over the stdlib runtime server
(``python -m lz_agent.runtime_server``). Both expose the same actions from ``lz_agent.service``.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from bedrock_agentcore.runtime import BedrockAgentCoreApp

from lz_agent.runtime_server import make_runner_from_env
from lz_agent.service import handle

app = BedrockAgentCoreApp()
runner = make_runner_from_env(Path(os.environ.get("LZ_SESSION_DIR", str(Path(tempfile.gettempdir()) / "lz-sessions"))))


@app.entrypoint
def invoke(payload: dict) -> dict:
    return handle(str(payload.get("action", "start")), payload, runner)


if __name__ == "__main__":
    app.run()
