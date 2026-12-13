# LZ-Agent: agentic AWS landing-zone planning

[![demo](https://github.com/Anandharajan/lz-agent/actions/workflows/demo.yml/badge.svg)](https://github.com/Anandharajan/lz-agent/actions/workflows/demo.yml)
[![ci](https://github.com/Anandharajan/lz-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Anandharajan/lz-agent/actions/workflows/ci.yml)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/Anandharajan/lz-agent)
![license](https://img.shields.io/badge/license-Apache--2.0-blue)

[![demo](https://github.com/Anandharajan/lz-agent/actions/workflows/demo.yml/badge.svg)](https://github.com/Anandharajan/lz-agent/actions/workflows/demo.yml)
[![ci](https://github.com/Anandharajan/lz-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Anandharajan/lz-agent/actions/workflows/ci.yml)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/Anandharajan/lz-agent)

**Try it without installing anything:** click *Open in GitHub Codespaces*. The tests run, the demo starts, and the
browser opens on port 8765 (add `/agent` for agent mode).

An **agentic AI application** that turns a plain-language request such as *"Create Finance dev and prod accounts in
ap-south-1"* into a **proposed** AWS landing-zone change: Finance OUs, one workload account per environment (AFT
account requests), non-overlapping VPC ranges and governance controls. An **orchestrator agent** plans and calls
tools, asks you when something is missing, recovers from failures, gets an **independent reviewer agent's**
critique, and hands the result to a **human for approval**. Approval opens a pull request in the AFT
account-request repository.

It runs on **open-weight models** (Ollama locally, or Hugging Face Inference Providers), and fully offline with a
labelled deterministic planner for demos and tests. Nothing is deployed to AWS by this tool.

```
 you ──request──► ORCHESTRATOR AGENT (open-weight LLM, tool calling, bounded loop)
                    │  submit_requirement → load_inventory → design_accounts → allocate_network
                    │  → render_and_audit → request_security_review → finish | report_blocked
                    │  ask_user ◄──────────────► you (clarification / recovery options)
                    ▼
              GUARDED TOOLS (deterministic, tested): intake validation, IPAM, AFT rendering, 11-check audit
                    ▼
              REVIEWER AGENT (independent, advisory) ──► REVIEW BUNDLE ──► HUMAN APPROVAL ──► GitHub PR → AFT
```

## 1. Quick start (Windows PowerShell, Python 3.11+)

```powershell
git clone https://github.com/Anandharajan/lz-agent.git
```

No packages are needed for the offline demo and the tests.

```powershell
cd <extracted-folder>\lz-agent
python -m unittest discover -s tests -p "test_*.py" -v      # 75 tests
python demo.py --serve --host 127.0.0.1 --port 8765          # Ctrl+C to stop
```

Open <http://127.0.0.1:8765/agent> for **agent mode**, or <http://127.0.0.1:8765/> for the manual form workflow.

From the command line:

```powershell
python demo.py --agent "Create Finance dev and prod accounts in ap-south-1." --answer 10.42.0.0/16 --approve Anand
```

## 2. Use an open-weight model

| Provider | Setup | Command |
|---|---|---|
| **Amazon Bedrock open-weight models** (recommended for organizations; data stays in AWS) | Create a Bedrock API key, then `$env:AWS_BEARER_TOKEN_BEDROCK="..."`; `$env:AWS_REGION="ap-south-1"` | `python demo.py --serve --provider bedrock-mantle --model <open-weight model id, e.g. openai.gpt-oss-120b>` |
| **Ollama (local, private, free)** | Install from ollama.com, then `ollama pull qwen3:4b` (fits a 4 GB GPU; `qwen3:8b` or `gpt-oss:20b` for better tool use on bigger GPUs) | `python demo.py --serve --provider ollama --model qwen3:4b` |
| **Hugging Face Inference Providers** (hosted open-weight frontier models) | Create a token at huggingface.co, then `$env:HF_TOKEN="hf_..."` | `python demo.py --serve --provider huggingface --model openai/gpt-oss-120b` |
| OpenRouter | `$env:OPENROUTER_API_KEY="..."` | `--provider openrouter --model openai/gpt-oss-120b` |
| vLLM / LM Studio / llama.cpp server | Your own OpenAI-compatible server | `--provider openai-compatible --base-url http://host:8000/v1 --model <id>` |
| Offline (default) | none | deterministic planner, labelled in the UI |

The same settings work as environment variables: `LZ_MODEL_PROVIDER`, `LZ_MODEL`, `LZ_BASE_URL`, `LZ_API_KEY`.
Claude (`--provider anthropic`, `ANTHROPIC_API_KEY`) and Amazon Bedrock (`--provider bedrock`,
`LZ_BEDROCK_MODEL_ID`) are optional alternatives. *GitHub Models was retired on 30 July 2026, so it is not offered.*

**Choosing a model:** small local models (3–4B) can use the tools but may need extra turns. The guardrails turn
their mistakes into error messages the model can correct, or into a clean escalation. For the best agent
behaviour, use a larger open model such as `gpt-oss-120b` through Hugging Face.

## 3. What the agent does, and the guardrails that don't depend on it

| The model decides | The code guarantees (regardless of the model) |
|---|---|
| How to read the request; what to ask you; which tool to call next; how to recover from a blocked allocation; the summary text | It cannot supply CIDRs, policies or Terraform (tool schemas don't accept them). Stages run in a valid order. Inputs are validated by the same checks as the manual workflow. `finish` is refused unless the independent audit passed and the review ran. At most 20 model turns and 3 consecutive tool errors, then escalation to a human. Inventory text is passed as data. Only a human can approve; the agent has no publishing tool. |

Every step (agent decision, tool call and result, guardrail refusal, human reply) is recorded in the session
trace (`build/agent_sessions/<id>/session.json`) and shown on the session page.

## 4. Human approval and GitHub

**Approve and open pull request** (or `--approve NAME`) opens a PR with the account requests in your AFT
account-request repository when these are set:

```powershell
$env:LZ_GITHUB_REPO="your-org/aft-account-request"; $env:GITHUB_TOKEN="<token with contents+pull-requests write>"
$env:LZ_COMMIT_AUTHOR_NAME="Anandharajan"; $env:LZ_COMMIT_AUTHOR_EMAIL="you@example.com"   # optional
```

Without them it records a **dry run**: the exact planned PR goes to `agent/pr_request.json`. Merging that PR is
what makes AFT create the accounts. That step needs a Control Tower and AFT environment (see `docs/SHADOW_TEST.md`
and the 16-week plan).

## 5. Outputs

```
build/agent_sessions/<id>/          agent mode
  session.json                      conversation, tool state, full trace (resumable)
  proposal/                         published only after audit + review: REVIEW.md, AFT requests, design, network,
                                    controls, policies, audit, AFT_MODULE_CONTRACT.md
  agent/security_review.json        reviewer agent's advisory comments
  agent/approval.json, pr_request.json   human approval record and PR (or dry-run plan)
  STATUS.md                         only when BLOCKED / REJECTED
build/runs/<id>/                    manual mode (same proposal format; deterministic files)
```

## 6. Manual mode (the two-day brief)

The form workflow at `/` and `python demo.py --example finance|missing-supernet|blocked` are unchanged. The
**allocation policy** is first-fit in order dev, test, staging, prod, skipping inventory ranges. The fixture
(10.42.0.0/16, occupied 10.42.0.0/24, /24 each) gives dev 10.42.1.0/24 and prod 10.42.2.0/24. Inventory CSV
format: header `cidr,description`, one IPv4 range per row, `#` comments allowed.

## 7. Testing and verification

| Suite | Command | Count |
|---|---|---|
| Acceptance, agentic, generic, post-deploy, runtime, security, evals (stdlib) | `python -m unittest discover -s tests -p "test_*.py" -v` | 75 |
| Earlier full-pipeline suite | `python -m pip install -r requirements-dev.txt` then `python -m pytest tests_pytest` | 46 |
| Clean-extraction check of a ZIP | `python scripts/verify_package.py <zip>` | all commands + HTTP |

The agent tests run offline. Fake HTTP transports return the providers' real wire formats, so the open-model
client, the loop and every guardrail are tested together, including prompt injection through the inventory,
refusal of an early `finish`, the step budget and model outages.

## 8. GitHub

`.devcontainer/` lets anyone run the demo in **GitHub Codespaces** (port 8765 opens automatically).
`.github/workflows/demo.yml` runs the tests, the three manual scenarios and an agent run on every push. If an
`HF_TOKEN` secret is set, the agent run uses a hosted open model. Results appear in the job summary and as an
artifact.

## 9. Generic deployment: from proposal to verified accounts

| Capability | How to use it | Code |
|---|---|---|
| Organization profile (OU strategy, naming, e-mails, tags, VPC sizes, compliance per BU, multi-BU) | `--profile examples/profiles-acme.json` | `profile.py`, `schemas/profile.schema.json` |
| Brownfield: reuse existing OUs (AFT `Name (ou-id)` form), refuse existing accounts | `--discover-org --aws-profile <readonly>` | `aws_readers.py`, agent tool `discover_existing_org` |
| AWS Transform / LZA / CloudFormation / Terraform network exports as occupied ranges | `--artifact <file>` or the UI's *Network export* box | `netimport.py`, agent tool `import_network_artifact` |
| Model selection on a 20-scenario golden set | `--eval [--provider … --model …]` → `build/evals/report.md` | `evals.py`, `evals/scenarios.json` |
| Separate reviewer model (different family) | `LZ_REVIEWER_PROVIDER`, `LZ_REVIEWER_MODEL` | `models.make_reviewer_client` |
| AFT customization creating the VPC, TGW attachment, flow logs, verifier and probe roles | copy `aft/account-customizations/workload-baseline` into your AFT repo | Terraform (validated in CI) |
| PRs through a GitHub App (short-lived, repo-scoped tokens) | `LZ_GITHUB_APP_ID`, `…_INSTALLATION_ID`, `…_PRIVATE_KEY` | `agentic/publisher.py` |
| Deployment status, verification, SCP enforcement probes, Prowler compliance scan, `EVIDENCE.md` | `--deployment-status <id>`, `--post-deploy <id>` | `postdeploy.py` |
| Hosting on Bedrock AgentCore (container, `/ping` + `/invocations`), S3 session store | `deploy/agentcore/README.md` | `runtime_server.py`, `session.S3SessionStore` |
| MCP server for AgentCore Gateway / other agents | `python -m lz_agent.mcp_server` | `mcp_server.py` |
| Threat model, runbooks, SLOs, pilot and handover | `docs/THREAT_MODEL.md`, `docs/RUNBOOKS.md`, `docs/PILOT_AND_HANDOVER.md` | |
| Nightly sandbox checks (off until configured) | `.github/workflows/sandbox-e2e.yml` | |

## 10. Repository map

| Path | Contents |
|---|---|
| `src/lz_agent/agentic/` | Orchestrator agent loop, guarded tools, model clients (open-weight, optional Claude/Bedrock), reviewer agent, GitHub publisher, sessions (+ S3 store) |
| `src/lz_agent/profile.py`, `netimport.py`, `aws_readers.py`, `postdeploy.py`, `evals.py` | Generic deployment: profiles and brownfield, artifact import, read-only AWS readers, post-deployment evidence, golden-set evaluation |
| `src/lz_agent/service.py`, `runtime_server.py`, `mcp_server.py` | Service API, AgentCore runtime server, MCP server |
| `aft/`, `deploy/` | AFT `workload-baseline` customization; AgentCore container and IAM policies |
| `src/lz_agent/workflow.py` | Deterministic stages: intake, design, IPAM allocation, rendering, independent audit |
| `src/lz_agent/web.py`, `agent_web.py` | Local browser UI (agent mode at `/agent`, manual mode at `/`) |
| `src/lz_agent/orchestrator.py`, `agents/`, `cli.py` | Earlier full landing-zone pipeline (core accounts, TGW, inspection VPC) |
| `tests/`, `tests_pytest/` | 75 stdlib tests and 46 pytest tests |
| `docs/` | 16-week plan context, two-day brief, ADRs, shadow-test procedure, read-only IAM policy |
| `evidence/` | Test logs, browser screenshots, sample runs and a sample agent session |
| `scripts/` | Packaging, clean-extraction verification, read-only AWS discovery |

## 11. What still needs your AWS environment

All of the code paths above are implemented and tested against fakes. Running them for real needs things only the
owner can provide:
- a sandbox AWS organization with Control Tower and AFT;
- a Bedrock API key or another model endpoint;
- a GitHub App on the AFT account-request repository;
- the read-only roles.

Steps are in `docs/PILOT_AND_HANDOVER.md`. All sample data is fictional; e-mails use `example.com`.

## License

Apache License 2.0. See `LICENSE`.
