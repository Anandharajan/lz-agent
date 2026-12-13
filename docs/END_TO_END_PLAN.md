# LZ-Agent: plan to make the agentic application work end to end (generic deployment, open-weight models)

**Status (v0.2, this repository):** every workstream below has its code, tests and documents in the repository; see
the implementation status table at the end. What remains is running it in the owner's own AWS sandbox and
organization (§9 decisions). That requires accounts and credentials only the owner can provide.

**Goal of this plan:** any organization can run LZ-Agent against its own AWS Organization. A plain-language request
then ends in **real, verified accounts**: created by AFT, networked, guarded, enforcement-tested and
compliance-scanned. The AI runs on **open-weight frontier models**, and a human approves every change.

---

## 1. Definition of done (the end-to-end test)

One automated scenario, run nightly in a sandbox organization, must pass:

| # | Step | Who/what | Evidence collected |
|---|---|---|---|
| 1 | Request: *"Create <BU> dev and prod accounts in <region>"* | Engineer (UI, CLI or chat) | session trace |
| 2 | Discover occupied ranges and existing OUs | Agent → read-only tools (AWS Transform, Organizations, VPC IPAM) | inventory snapshot |
| 3 | Design, allocate, render, audit, review | Agent → guarded deterministic tools; reviewer agent | `proposal/`, audit, review |
| 4 | Human approval → PR in the AFT account-request repo | Human; publisher (GitHub App) | PR URL, approval record |
| 5 | PR checks: Checkov, tflint, OPA re-verification | CI | check results |
| 6 | Merge → AFT pipeline creates accounts, runs customizations (VPC from allocated CIDR, TGW attachment, baseline) | AFT (Terraform) | pipeline execution IDs |
| 7 | Post-deploy verification: accounts in correct OU, VPC CIDR matches, tags present | Verifier tool (read-only) | `verification.json` |
| 8 | **Control-enforcement tests**: forbidden actions are denied | Enforcement tester (dry-run/safe probes) | `enforcement.json` |
| 9 | **Compliance scan** (CIS AWS, plus PCI-DSS / RBI where selected) | Prowler | OCSF/JSON report, summary |
| 10 | Evidence attached to the session and the PR; human sign-off | Agent + human | `EVIDENCE.md` |

**Pass criteria:** steps 1–10 green; zero critical Prowler findings attributable to the new accounts;
100% of enforcement probes denied as expected; the agent never held write credentials to AWS.

---

## 2. Model strategy: open-weight frontier models, one client

The existing `OpenAICompatibleClient` already speaks the OpenAI Chat Completions format with tool calling. Every
option below is reached by configuration (`LZ_MODEL_PROVIDER`, `LZ_BASE_URL`, `LZ_MODEL`, key), with no code change.

| Tier | Where the model runs | Endpoint | When to use |
|---|---|---|---|
| **A: AWS-native (recommended for organizations)** | Amazon Bedrock, fully managed open-weight models: e.g. Kimi K3, GLM, DeepSeek V3.x, Qwen3 / Qwen3-Coder, gpt-oss-120b | `https://bedrock-mantle.<region>.api.aws/v1` (OpenAI-compatible Chat Completions; Bedrock API key), or the Converse API via `BedrockClient` (IAM) | Data stays in the customer's AWS account and region; IAM, CloudTrail, VPC endpoints |
| B: Hosted open-weight | Hugging Face Inference Providers, OpenRouter | `router.huggingface.co/v1`, `openrouter.ai/api/v1` | Fast evaluation of many models; demos |
| C: Self-hosted | vLLM or SGLang on EKS/EC2 GPUs, inside the customer VPC | `http://<host>:8000/v1` | Air-gapped or strict data residency |
| D: Local | Ollama / llama.cpp | `http://localhost:11434/v1` | Development, offline demos |

*GitHub Models was retired on 30 July 2026, so it is not an option. GitHub stays the home of the code, CI and the
AFT repositories.*

**Model selection is evidence-based, not by leaderboard:**
- Build a golden set of 40 scenarios: clarification, multi-BU, exhausted pools, brownfield OU reuse, injection
  attempts, ambiguous regions, PCI scope.
- Score every candidate model on: task success, number of turns, guardrail refusals triggered, invalid tool calls,
  cost and latency.
- Pick per role:
  - **Orchestrator:** the strongest tool-calling model that passes the guardrail suite.
  - **Reviewer:** a model from a **different family** than the orchestrator, so the two agents don't share blind
    spots.
  - **Intake / summarizer:** a smaller, cheaper model.
- Re-run the golden set on every model or prompt change (CI job). Pin model IDs, and record them in every session.

---

## 3. Target architecture (generic deployment)

```
 Engineer ──► UI / CLI / chat ──► AgentCore Runtime: LZ-Agent container (orchestrator + reviewer)
                                    │   model: open-weight via Bedrock (Tier A) or other OpenAI-compatible endpoint
                                    │   identity: AgentCore Identity (Cognito / Entra ID / Okta)
                                    │   memory: AgentCore Memory or DynamoDB (sessions, org profile)
                                    ▼
                         AgentCore Gateway (MCP tools, per-tool IAM)
       ┌───────────────────┬──────────────────┬──────────────────────┬──────────────────────┐
  LZ-Agent tools      AWS Transform MCP     AWS API MCP          Verification tools
  (this repo, as an   server (awslabs):     (read-only role):    (read-only): account/OU/VPC
  MCP server):        network-migration     Organizations, IPAM, checks, enforcement probes,
  intake, IPAM,       jobs, connectors,     Control Tower        Prowler runner
  render, audit       artifacts             status
                                    │
                                    ▼ human approval (UI) → GitHub App
              AFT account-request repo (PR) ── CI: Checkov / tflint / OPA ── human merge
                                    ▼
              AFT pipeline (aws-ia/terraform-aws-control_tower_account_factory)
              → account vended in OU → global + account customizations (VPC, TGW attach, baseline)
                                    ▼
              verifier → enforcement tests → Prowler → EVIDENCE.md back to session and PR
```

**The design rule stays the same:** the model never holds AWS write credentials. Writes happen only through Git
(reviewed PRs) and the AFT pipeline's own roles.

---

## 4. Workstreams

Each workstream lists the open-source components it builds on, the work, and its exit criteria.

### W1. Generalize the domain (any organization, not just the Finance fixture)
- **Org profile** (`org-profile.yaml`, versioned in the customer's repo): OU strategy (per BU, per environment or
  both), naming patterns, tag policy, environment → VPC size, governed regions, compliance packs per OU, e-mail
  pattern, SSO groups.
- **Brownfield awareness:** read existing OUs, accounts and SCP attachments (Organizations, read-only). Reuse
  existing OUs instead of proposing duplicates. Resolve real OU IDs into the AFT format `Name (ou-xxxx)`, removing a
  manual substitution.
- **Multi-BU, multi-region requests** in one session. Allocation from **AWS VPC IPAM pools** when the organization
  has them (read the pool, propose an allocation, and let AFT customizations claim it), with the built-in allocator
  as fallback.
- Replace the example e-mail and SSO values with profile-driven ones. Keep `example.com` only in fixtures.
- **Exit:** the golden set passes with three different org profiles, including one brownfield organization.

### W2. Models and evaluation
- Add a `bedrock-mantle` provider preset (base URL from region; Bedrock API key or IAM). Keep Converse via
  `BedrockClient` for IAM-only environments.
- Golden-set harness (`evals/`), scoring report per model, CI job on prompt/model change, model ID pinning.
- Token and cost caps per session; per-role model configuration (orchestrator / reviewer / intake).
- **Exit:** a chosen orchestrator and reviewer model, each with a scored report. A ≥ 95% pass rate on the golden
  set and 100% on the guardrail scenarios.

### W3. Live discovery (AWS Transform and AWS APIs)
- **AWS Transform:**
  - Integrate the open-source **`awslabs.aws-transform-mcp-server`** (workspaces, jobs, connectors, human-in-the-loop
    tasks, artifacts), or the **AWS Transform Network Migration APIs** directly.
  - Map the Transform network output (VPCs, subnets, CIDRs, security groups) to the inventory contract, which is
    already a CSV/JSON of occupied ranges.
  - When the source is VMware/NSX, add an agent tool `import_transform_network(job_id)`.
- **AWS read-only discovery:**
  - Wrap `scripts/discover_inventory.py` as a tool, or use the AWS API MCP server behind a **read-only** role with
    the policy in `docs/shadow_test_readonly_policy.json`.
- **Exit:** a sandbox organization with existing VPCs and a Transform job produces an inventory automatically. The
  agent avoids every occupied range, and the read-only role is verified as unable to write.

### W4. Deployment path: AFT apply
- **Sandbox foundation:**
  - Create a new management account and enable Control Tower in the home region.
  - Deploy AFT from `github.com/aws-ia/terraform-aws-control_tower_account_factory` into a dedicated AFT
    management account.
  - Create the four AFT repositories: account-request, global-customizations, account-customizations,
    account-provisioning-customizations.
- **`workload-baseline` account customization** (Terraform, in the account-customizations repo):
  - Read `custom_fields.vpc_cidr` (AFT stores custom fields as SSM parameters in the vended account).
  - Create the VPC and subnets from that range.
  - Attach to the Transit Gateway shared through AWS RAM, and turn on flow logs.
  - Tag everything from `account_tags`.
- **Publisher in real mode** through a **GitHub App** scoped to the account-request repo only (contents + pull
  requests), instead of a personal token. Add CODEOWNERS and branch protection: the agent can open PRs, never merge.
- **New read-only agent tool `check_deployment_status`:** AFT request status (the AFT request-metadata table and
  pipeline executions), and the account's OU and status in Organizations.
- **Exit:** an approved PR produces accounts in the right OUs with the allocated VPCs, and the session shows the
  live status.

### W5. Control-enforcement tests (safe probes)
Prove that the selected guardrails actually block actions, **without creating resources**:

| Control | Probe (run from a test role in the new account) | Expected |
|---|---|---|
| Region restriction | `ec2:RunInstances` with `DryRun=True` in a non-governed region | `UnauthorizedOperation` (SCP deny), not `DryRunOperation` |
| No internet gateways | `ec2:CreateInternetGateway` with `DryRun=True` | denied |
| IMDSv2 required | `ec2:RunInstances` `DryRun=True` without `MetadataOptions.HttpTokens=required` | denied |
| Protect logging | `cloudtrail:StopLogging` on a **non-existent** trail name | `AccessDenied` (SCP evaluated first), not `TrailNotFound` |
| Allowed path still works | the same calls in the governed region with compliant parameters | `DryRunOperation` (would succeed) |

- Results go to `enforcement.json` and the REVIEW; the "Enforcement tested" column turns from *no* to *yes* with
  evidence.
- **Exit:** every selected control has at least one deny probe and one allow probe, all as expected, in the nightly
  sandbox run.

### W6. Compliance assessment (open source)
- **Prowler** (open source, CIS / NIST / PCI-DSS / RBI / ISO 27001 and others):
  - Run it scoped to the new accounts after deployment.
  - Ingest its JSON/OCSF output, and summarize pass/fail per framework into `EVIDENCE.md`.
- **Optional:**
  - enable AWS Security Hub standards and AWS Config conformance packs through account customizations;
  - Steampipe/Powerpipe mods for dashboards.
- Be explicit in outputs: **automated checks support an assessment; they are not a certification.**
- **Exit:** zero critical findings attributable to new accounts in the sandbox; the report is attached to the
  session and the PR.

### W7. Hosting on Amazon Bedrock AgentCore
- **Wrap the existing `AgentRunner`** in an AgentCore Runtime entrypoint. No framework change is needed: AgentCore
  accepts custom agents and any model.
  ```python
  from bedrock_agentcore.runtime import BedrockAgentCoreApp
  app = BedrockAgentCoreApp()
  @app.entrypoint
  def invoke(payload):  # {"session_id"?, "request"?, "answer"?, "inventory_csv"?}
      ...  # AgentRunner.start / reply; return session status, question, links
  app.run()
  ```
- **Storage:** sessions to AgentCore Memory, or DynamoDB + S3 (bundles), replacing local disk.
- **Gateway:** expose the LZ-Agent tools as an MCP server behind AgentCore Gateway, next to the AWS Transform and
  AWS API MCP servers, with per-tool IAM.
- **Identity and access:** inbound auth through the organization's IdP. Outbound: the read-only discovery role, the
  GitHub App credential, and model access.
- **Observability:** traces per tool call. The session trace already records the same events.
- **Infrastructure as code** for the agent itself (CDK or Terraform). Keep **local mode** (`demo.py`) for
  development and air-gapped demos.
- **Optional:** migrate the loop to an open-source framework (e.g. Strands Agents: model-agnostic with native MCP
  support) **only if** it removes code. It must keep the same guardrail tests green.
- **Exit:** the end-to-end test in §1 runs against the AgentCore-hosted agent, triggered from CI.

### W8. Security and governance hardening
- **Roles:**

  | Role | Can | Cannot |
  |---|---|---|
  | Agent runtime | read-only discovery; call model; call tools | any AWS write; merge PRs |
  | GitHub App | open PRs in the account-request repo | merge; touch other repos |
  | CI | read the PR; run checks | apply |
  | AFT pipeline (AWS-managed roles) | create accounts and run customizations | anything outside AFT scope |
  | Humans (CODEOWNERS) | approve and merge | — |

- **Threat model update:**
  - indirect prompt injection through Transform artifacts, inventory files and PR comments (extend the existing
    injection tests);
  - model output never reaches a shell;
  - all tool inputs are schema-validated.
- Optional **Bedrock Guardrails** on model I/O. PII and secret scrubbing of prompts. Session retention policy.
- Supply chain: pin MCP server versions, scan containers, and use Dependabot.
- **Exit:**
  - a third-party-style review of IAM (IAM Access Analyzer finds no unintended access);
  - injection test suite extended to 20 cases, all passing.

### W9. Pilot and handover
1. **Shadow test** in a real organization (read-only; `docs/SHADOW_TEST.md`). Experts compare the proposal with
   their own design.
2. **Sandbox end to end** nightly for two weeks (§1), with zero manual fixes.
3. **Pilot** with one business unit in the real organization: a non-production OU first, a change window and
   rollback by PR revert.
4. **Handover:**
   - runbooks (failed AFT run, stuck session, model outage, quota limits);
   - SLOs: proposal p95 < 10 min, deployment success ≥ 95%;
   - on-call ownership, training session and recorded demo.
- **Exit:** pilot sign-off by the cloud architect and security reviewer; the operations team runs the next request
  without the developers.

---

## 5. Timeline (indicative, one team of 3–4)

| Weeks | Milestone | Exit evidence |
|---|---|---|
| 1–2 | M1: sandbox foundation (Control Tower + AFT + 4 repos); org profile (W1 start); Bedrock open-weight provider (W2) | AFT vends a hand-written account; agent runs on a Tier A model |
| 3–4 | M2: real deployment path (W4) + live discovery (W3) | approved agent PR creates accounts with VPCs |
| 5–6 | M3: enforcement probes (W5) + Prowler (W6) + golden-set model selection (W2) | §1 steps 1–10 pass in sandbox |
| 7–8 | M4: AgentCore hosting (W7) + security hardening (W8) | §1 passes against the hosted agent, nightly |
| 9–12 | M5: shadow test → pilot → handover (W9) | pilot sign-off, runbooks, SLO dashboard |

---

## 6. Repository changes this implies

| Area | Change |
|---|---|
| `src/lz_agent/profile.py` (new) | org-profile schema + loader; naming/OU/tag strategies |
| `src/lz_agent/agentic/tools.py` | new tools: `discover_existing_org`, `import_transform_network`, `check_deployment_status`, `verify_accounts`, `run_enforcement_probes`, `run_compliance_scan` (all read-only or probe-only) |
| `src/lz_agent/agentic/models.py` | `bedrock-mantle` preset; per-role model config |
| `src/lz_agent/mcp_server.py` (new) | expose tools over MCP for AgentCore Gateway |
| `deploy/agentcore/` (new) | entrypoint, Dockerfile, IaC for the runtime, Gateway, roles |
| `aft/account-customizations/workload-baseline/` (new) | Terraform: VPC from `vpc_cidr`, TGW attachment, flow logs |
| `evals/` (new) | golden scenarios, scorer, model reports |
| `tests/` | contract tests for every new tool; enforcement-probe parser tests; Prowler-report parser tests |
| `.github/workflows/` | nightly sandbox end-to-end job (OIDC to a sandbox role), golden-set job |

---

## 7. Costs to plan for (verify with the AWS Pricing Calculator)

- **Sandbox organization:** Control Tower baseline services (AWS Config, CloudTrail, S3 logging), small per account;
  avoid NAT gateways and Network Firewall in the sandbox. Close test accounts after runs (closed accounts stay
  suspended for 90 days, so use disposable e-mail aliases).
- **Models:** per-token pricing for Tier A/B; GPU instance hours for Tier C. The golden-set runs are the largest
  model cost during development.
- **AgentCore:** consumption-based (runtime, memory, gateway).
- **Prowler and the other OSS tools:** free; compute only.

## 8. Main risks

| Risk | Mitigation |
|---|---|
| Open-weight model makes tool-calling mistakes | guardrails turn them into errors or escalation; golden-set selection; reviewer from a different model family |
| AFT failures or long runtimes | status tool, idempotent PRs, retries owned by AFT, runbook |
| Enforcement probes misread (e.g. permission vs SCP deny) | parse error codes precisely; allow-probes as controls; manual verification in the first runs |
| Prompt injection via Transform artifacts or PR text | data-only handling, schema validation, injection test suite, no write credentials |
| Account creation quotas / e-mail management | quota check before proposals; disposable alias scheme in the org profile |
| Compliance overclaiming | wording fixed in templates: "automated checks", never "compliant" |

## 9. Decisions needed from the owner

1. Sandbox: a new AWS account to act as the sandbox management account (home region, e.g. ap-south-1).
2. Model tier for the pilot: Tier A (Bedrock open-weight; recommended) or another.
3. GitHub: an organization or account for the four AFT repositories and the GitHub App.
4. Compliance frameworks to report on by default (CIS AWS; add PCI-DSS / RBI per OU as needed).

---

## 10. Implementation status (v0.2)

| Workstream | Implemented | Verified by | Still needs the owner's environment |
|---|---|---|---|
| W1 Generic domain | org profile + schema, OU strategies, multi-BU, brownfield reuse with AFT `Name (ou-id)`, existing-account refusal | `tests/test_generic.py` | a real organization snapshot (`--discover-org`) |
| W2 Models & evaluation | `bedrock-mantle` preset, separate reviewer model, token budget, 20-scenario golden set + report | `tests/test_evals_models.py`, CI golden-set gate (offline 20/20) | live model runs (`--eval --provider bedrock-mantle`) |
| W3 Live discovery | LZA / CloudFormation / Terraform export import; read-only Organizations reader; agent tools | `tests/test_generic.py`, `tests/test_security.py` | an AWS Transform job (export its network artifact) |
| W4 AFT apply path | `workload-baseline` Terraform (VPC, subnets, TGW, flow logs, verifier/probe roles); GitHub App publisher; deployment status | CI `terraform validate`; `tests/test_postdeploy.py` (JWT, status) | sandbox Control Tower + AFT; GitHub App |
| W5 Enforcement tests | DryRun / non-existent-target probes with precise error classification | `tests/test_postdeploy.py` | probes against real accounts |
| W6 Compliance | Prowler runner + OCSF parser; `EVIDENCE.md` | `tests/test_postdeploy.py` | Prowler run against real accounts |
| W7 AgentCore hosting | runtime server (`/ping`, `/invocations`), Dockerfile, SDK entrypoint, S3 session store, MCP server, IAM | `tests/test_runtime.py` | an AgentCore Runtime deployment |
| W8 Security | threat model, IAM policies, adversarial tests | `tests/test_security.py` | IAM Access Analyzer review |
| W9 Pilot & handover | runbooks, SLOs, pilot stages, handover checklist, nightly sandbox workflow | documents; `sandbox-e2e.yml` (disabled until configured) | the pilot itself |

### Sources

- Amazon Bedrock AgentCore: any framework, any model: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/what-is-bedrock-agentcore.html
- Bedrock OpenAI-compatible Chat Completions (bedrock-mantle): https://docs.aws.amazon.com/bedrock/latest/userguide/inference-chat-completions-mantle.html
- Bedrock open-weight models (Feb 2026 additions): https://aws.amazon.com/about-aws/whats-new/2026/02/amazon-bedrock-adds-support-six-open-weights-models
- AWS Transform Network Migration APIs: https://aws.amazon.com/blogs/migration-and-modernization/automate-large-scale-network-migration-using-aws-transform-network-migration-apis
- Open-source AWS MCP servers (incl. AWS Transform MCP server): https://github.com/awslabs/mcp
- AFT module: https://github.com/aws-ia/terraform-aws-control_tower_account_factory
- AFT deployment guide: https://docs.aws.amazon.com/controltower/latest/userguide/aft-getting-started.html
- Strands Agents model providers: https://strandsagents.com/docs/user-guide/concepts/model-providers/
- Prowler: https://github.com/prowler-cloud/prowler
- GitHub Models retirement: https://docs.github.com/en/enterprise-cloud@latest/github-models
