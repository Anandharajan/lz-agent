# Hosting LZ-Agent on Amazon Bedrock AgentCore Runtime

AgentCore Runtime works with custom agents and any model, so the existing agent is hosted unchanged.

## Option A: bring your own container (stdlib runtime server)

```bash
# from the repository root
docker buildx build --platform linux/arm64 -t lz-agent:latest -f deploy/agentcore/Dockerfile .
aws ecr create-repository --repository-name lz-agent
docker tag lz-agent:latest <account>.dkr.ecr.<region>.amazonaws.com/lz-agent:latest
docker push <account>.dkr.ecr.<region>.amazonaws.com/lz-agent:latest
```

Then create an AgentCore Runtime from that image (console, or the AgentCore control-plane API/CLI). Use an execution
role with `deploy/iam/agent-runtime-policy.json`, and set environment variables:

| Variable | Example | Purpose |
|---|---|---|
| `LZ_MODEL_PROVIDER` | `bedrock-mantle` | open-weight model on Bedrock (OpenAI-compatible endpoint) |
| `LZ_MODEL` | a Bedrock open-weight model id | orchestrator model |
| `AWS_BEARER_TOKEN_BEDROCK` | Bedrock API key (from Secrets Manager) | auth for `bedrock-mantle`; or use `LZ_MODEL_PROVIDER=bedrock` + `LZ_BEDROCK_MODEL_ID` for IAM-only Converse |
| `LZ_REVIEWER_PROVIDER`, `LZ_REVIEWER_MODEL` | a model from a different family | reviewer agent |
| `LZ_SESSION_BUCKET` | `my-lz-agent-sessions` | durable sessions across runtime instances |
| `LZ_PROFILE_PATH` | `/app/examples/profiles-acme.json` | organization profile (bake your own into the image or mount it) |
| `LZ_MAX_TOKENS` | `200000` | per-session token budget |

Contract implemented by `lz_agent.runtime_server`: `GET /ping` → `{"status": "Healthy"}`;
`POST /invocations` with `{"action": "start" | "reply" | "status" | "import_ranges", ...}`.

## Option B: AgentCore Python SDK

`deploy/agentcore/agentcore_app.py` wraps the same service with `BedrockAgentCoreApp` for use with the AgentCore
starter toolkit (`pip install bedrock-agentcore bedrock-agentcore-starter-toolkit`).

## Tools through AgentCore Gateway (MCP)

`python -m lz_agent.mcp_server` serves `lz_start`, `lz_reply`, `lz_status` and `lz_import_ranges` over MCP (stdio).
Register it, the open-source AWS Transform MCP server (`awslabs.aws-transform-mcp-server`) and a read-only AWS API MCP
server behind AgentCore Gateway with per-tool IAM.

## What is verified here and what is not

Verified in this repository: the runtime HTTP contract, the MCP protocol handling and the S3 session store, all
against fakes (`tests/test_runtime.py`). Not verified: an actual AgentCore deployment, which needs your AWS account.
