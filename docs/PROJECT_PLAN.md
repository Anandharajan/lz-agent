# Project Plan: Agentic AI Application for AWS Landing Zone Build & Deployment

**Project codename:** LZ-Agent (Agentic Landing Zone Factory)
**Pattern:** Approach A — *AI deploys the Landing Zone* (with Approach B controls applied to the agents themselves)
**Version:** 1.1 · December 2026 (adds formal requirements, design decisions, threat model, traceability and a tested reference implementation)
**Prepared by:** Dr. Anandharajan TRV

---

## 1. Executive Summary

The goal is an **agentic AI application** that takes a platform engineer's requirements in plain language (e.g. *"3 business units, PCI workloads in ap-south-1, hub-and-spoke network, migrate our VMware NSX segments"*) and turns them into a **secure, governed, multi-account AWS Landing Zone**, covering:

1. **Account creation automation**: OU design, core accounts (Log Archive, Audit, Network, Shared Services) and workload accounts, all vended through **AWS Control Tower + Account Factory for Terraform (AFT)**.
2. **Network modernization**: on-premises/VMware network inventory translated into AWS VPCs, Transit Gateway, IPAM and inspection VPCs using **AWS Transform** (network migration and landing zone agents).
3. **Guardrails**: Service Control Policies (SCPs), Control Tower controls (preventive, detective, proactive), Config rules and policy-as-code checks (Checkov, tflint, OPA/Sentinel).

**Core design principle:** *AI proposes, Git records, humans approve, deterministic IaC executes.* Agents never call AWS write APIs in production directly. Every change lands as a Pull Request, passes automated policy checks, gets approved by a Cloud Architect, and is applied by the AFT/Terraform pipeline.

---

## 2. Objectives & Success Criteria

| # | Objective | Measurable success criterion |
|---|-----------|------------------------------|
| O1 | Cut landing zone design time | Requirements → reviewed PR in **< 1 day** (baseline: 2–4 weeks) |
| O2 | Automate account vending | New workload account fully baselined in **< 45 min** via AFT, with no console clicks |
| O3 | Modernize the network | ≥ 90% of discovered on-prem segments auto-mapped to VPC/subnet/TGW constructs; 100% CIDR-overlap-free |
| O4 | Enforce guardrails | 100% of generated IaC passes Checkov/tflint/OPA; 0 critical findings merged |
| O5 | Keep humans in control | 100% of production changes go through the PR approval gate; full audit trail |
| O6 | Agent quality | ≥ 85% of generated PRs approved with ≤ 1 revision cycle (measured by AgentCore Evaluations) |

---

## 3. Scope

### In scope
- Multi-agent application on **Amazon Bedrock AgentCore** (Runtime, Gateway, Memory, Identity, Observability, Policy, Evaluations).
- Integration with **AWS Transform** for landing zone design, network discovery/translation and LZA network-config generation.
- MCP tooling layer: AWS Transform, AWS Docs/Knowledge, Control Tower/Organizations (read-only), GitHub/GitLab, Terraform registry.
- GitOps pipeline: GitHub Actions or CodePipeline running `terraform plan`, Checkov, tflint, OPA/Conftest; human approval; AFT apply.
- Landing zone foundation: Control Tower, OUs, core accounts, IAM Identity Center, centralized logging, Security Hub, GuardDuty, Config.
- Network: IPAM, Transit Gateway hub-and-spoke, inspection VPC (Network Firewall), egress VPC, Route 53 Resolver, VPN/Direct Connect attachment design.
- A web UI/chat interface for platform engineers, plus a PR-centric review experience.

### Out of scope (Phase 1)
- Workload/application migration (server rehost). AWS Transform/MGN handles that separately.
- Multi-cloud landing zones.
- Autonomous production changes without human approval.

---

## 4. Requirements Specification

### 4.1 Functional requirements

| ID | Requirement | Priority | Verified by |
|----|-------------|----------|-------------|
| FR-01 | Convert a natural-language request into a schema-valid `requirement` document; ask clarifying questions instead of guessing missing facts | Must | `test_intake_*` |
| FR-02 | Produce an SRA-aligned OU hierarchy, core accounts and per-BU/per-environment workload accounts | Must | `test_happy_path_ready_for_review` |
| FR-03 | Isolate regulated (PCI-DSS) workloads in a dedicated OU subtree with additional SCPs | Must | `test_pci_scope_isolated` |
| FR-04 | Allocate non-overlapping VPC CIDRs from a supernet while avoiding on-prem ranges discovered by AWS Transform | Must | `test_ipam.py`, `test_onprem_ranges_from_transform_are_avoided` |
| FR-05 | Render AFT account requests, SCP documents/attachments, OU and network variables as a GitOps change set | Must | `test_happy_path_*`, `test_cli_end_to_end` |
| FR-06 | Independently audit every design against guardrail, quota, addressing and compliance rules | Must | `test_auditor_detects_overlap_and_quota` |
| FR-07 | Auto-repair known findings within a bounded loop; escalate unknown findings to a human | Must | `test_auditor_repair_loop_*`, `test_unrepairable_finding_escalates_to_human` |
| FR-08 | Open a PR containing rationale, address plan, findings and a reviewer checklist | Must | `PR_BODY.md` output; GitHub publisher (Phase 2) |
| FR-09 | Record an auditable history of every run (states, timestamps, digests) | Must | `run.json` output |
| FR-10 | Detect drift and propose remediation PRs | Should | Phase-2 Drift agent |

### 4.2 Non-functional requirements (ISO/IEC 25010 aligned)

| ID | Quality attribute | Requirement (measurable) |
|----|-------------------|--------------------------|
| NFR-01 | Security | Agents hold **no AWS write permissions**; only the post-merge pipeline role can apply (verified by IAM Access Analyzer and AgentCore Policy) |
| NFR-02 | Reproducibility | Same requirement → byte-identical change set (`test_pipeline_is_deterministic`) |
| NFR-03 | Correctness | 0 CIDR overlaps, 0 SCP quota violations reach a PR (auditor + CI re-check) |
| NFR-04 | Performance | Requirement → PR p95 < 10 min (excluding human review); deterministic stages < 5 s |
| NFR-05 | Reliability | Pipeline success ≥ 99% for valid inputs; every failure ends in an explicit `FAILED`/`ESCALATED` state, never silently |
| NFR-06 | Maintainability | ≥ 85% line coverage (CI-enforced), `mypy --strict`, ruff clean, ADR for every significant decision |
| NFR-07 | Cost | ≤ USD 2 model spend per PR (bounded retries, model routing, per-session token caps) |
| NFR-08 | Auditability | 100% of agent tool calls traced (AgentCore Observability); traces kept 1 year in Log Archive |
| NFR-09 | Portability | Model, AWS Transform and VCS reached through ports (`LLMClient`, `TransformAdapter`, `Publisher`) |
| NFR-10 | Usability | Reviewer can approve from the PR alone (rationale, diagram, plan diff, cost, findings) |

### 4.3 Assumptions and constraints

- **A1** An AWS Organization with a management account exists; Control Tower is (or can be) enabled in the home region.
- **A2** AWS Transform and Bedrock AgentCore are available in the chosen region or a nearby one.
- **A3** The organization standardizes on Terraform; LZA output is accepted only as an input.
- **C1** AWS Organizations quotas apply: ≤ 5 SCPs per target (FullAWSAccess included), SCP ≤ 5,120 characters, OU depth ≤ 5.
- **C2** AFT requires a dedicated AFT management account, separate from the Control Tower management account.
- **C3** Log Archive and Audit accounts are created by Control Tower and are **not** vended through AFT.

---

## 5. Target Architecture

The architecture follows the three-layer design in the reference diagram.

```
┌──────────────────────────── LAYER 1: INTAKE & MULTI-AGENT ORCHESTRATION (Bedrock AgentCore) ────────────────────────────┐
│                                                                                                                       │
│  Platform Engineer ──► Web UI / Chat (Cognito/Identity Center SSO)                                                     │
│                              │                                                                                        │
│                              ▼                                                                                        │
│                    ┌───────────────────┐   collaborative reasoning loop   ┌──────────────────────┐                     │
│                    │ Orchestrator Agent│◄────────────────────────────────►│ Architect Agent       │ OU/VPC/SCP design   │
│                    │ (intent → plan)   │◄──────────┐                      └──────────────────────┘                     │
│                    └───────────────────┘           │                      ┌──────────────────────┐                     │
│                              │                     ├─────────────────────►│ Network Agent         │ AWS Transform-driven│
│                              │                     │                      └──────────────────────┘                     │
│                              │                     │                      ┌──────────────────────┐                     │
│                              │                     ├─────────────────────►│ IaC Coder Agent       │ Terraform/AFT/LZA   │
│                              │                     │                      └──────────────────────┘                     │
│                              │                     │                      ┌──────────────────────┐                     │
│                              │                     └─────────────────────►│ SecOps Auditor Agent  │ Checkov/tflint/OPA  │
│                              │                                            └──────────────────────┘                     │
└──────────────────────────────┼────────────────────────────────────────────────────────────────────────────────────────┘
                               ▼
┌──────────────────────────── LAYER 2: TOOLING & CONTEXT (MCP via AgentCore Gateway) ────────────────────────────────────┐
│  AWS Transform MCP │ AWS Docs/Knowledge MCP │ Control Tower/Orgs (read-only) MCP │ Terraform MCP │ GitHub/GitLab MCP   │
│  + AgentCore Memory (design decisions, org conventions)  + Knowledge Base (internal standards, past LZ designs)        │
└──────────────────────────────┬────────────────────────────────────────────────────────────────────────────────────────┘
                               ▼
┌──────────────────────────── LAYER 3: DETERMINISTIC GOVERNANCE & EXECUTION (GitOps) ───────────────────────────────────┐
│  Git repo (feature branch / PR) ─► CI: terraform plan + Checkov + tflint + OPA/Sentinel + cost estimate (Infracost)    │
│        ─► HUMAN APPROVAL GATE (Cloud Architect review & merge) ─► AFT / Control Tower / Terraform apply                │
│        ─► AWS Organizations & OUs │ Core & Workload accounts │ TGW & VPCs │ SCPs & Controls                            │
└───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

### 5.1 Key architectural decision: wrap AWS Transform, don't rebuild it

AWS Transform already includes a **landing zone agent** that designs and deploys Control Tower, foundational OUs and core accounts. It covers both greenfield and brownfield organizations. Since April 2026 this capability sits directly inside migration workflows, and it can emit CloudFormation, CDK, Terraform and LZA formats. Its **Network Migration Agent** converts source networks (e.g. VMware NSX) into hub-and-spoke or isolated AWS designs and generates LZA network configs.

**Decision:** LZ-Agent acts as an **orchestration, governance and customization layer around AWS Transform**:
- AWS Transform supplies the *baseline* landing zone and network translation.
- LZ-Agent's agents add organization-specific standards (naming, tagging, CIDR plans, SCP library, compliance packs such as PCI-DSS/CIS/RBI), convert output to the **AFT/Terraform GitOps** format, run security audits and manage the PR/approval lifecycle.
- This keeps the project small, defensible and aligned with AWS's roadmap.

### 5.2 Technology stack

| Layer | Choice | Notes |
|-------|--------|-------|
| Agent framework | **Strands Agents** (Python) or LangGraph | Both run on AgentCore Runtime |
| Agent hosting | **AgentCore Runtime** | Serverless, session-isolated, VPC connectivity |
| Foundation model | Claude (Sonnet for coding/review, Haiku for routing/classification) via Amazon Bedrock | Use model routing to control cost |
| Tool access | **AgentCore Gateway** (MCP) | Wrap Lambda/APIs as MCP tools; semantic tool discovery |
| Agent identity | **AgentCore Identity** + IAM roles per agent | Least privilege; GitHub token in Secrets Manager |
| Agent policy | **AgentCore Policy** (Cedar) | E.g. "IaC Coder may only open PRs, never merge" |
| Memory | **AgentCore Memory** (short-term + long-term) | Stores org conventions and prior design decisions |
| Knowledge | Bedrock Knowledge Base (S3 + vector store) | Internal standards, AWS SRA, LZA reference configs |
| Observability | **AgentCore Observability** + CloudWatch + OpenTelemetry | Trace every tool call |
| Quality | **AgentCore Evaluations** + custom golden-set tests | Regression-tests agent output |
| IaC | Terraform ≥ 1.9, AFT module, LZA (optional) | AFT for account vending; Terraform modules for network |
| Policy-as-code | Checkov, tflint, OPA/Conftest (or Sentinel on TFC/TFE) | Run in CI and inside the SecOps agent |
| CI/CD | GitHub Actions (OIDC to AWS) or AWS CodePipeline | Plan on PR; apply on merge |
| Frontend | React/Next.js + API Gateway + Cognito (or Identity Center) | Chat + design review + PR status |
| IaC for the app itself | AWS CDK (AgentCore L2 constructs are now GA) or Terraform | Dogfood: deploy the app via its own pipeline |

---

## 6. Agent Design

| Agent | Responsibility | Inputs | Outputs | Tools (MCP) | Permissions |
|-------|----------------|--------|---------|-------------|-------------|
| **Orchestrator** | Parse intent, ask clarifying questions, build a task plan, route work to sub-agents, assemble final PR | User chat, Memory | Task graph, requirement spec (YAML) | Memory, all sub-agents | No AWS write |
| **Architect** | Design the OU hierarchy, account list, SCP strategy, region strategy, IAM Identity Center permission sets | Requirement spec | `design.yaml` + architecture diagram (Mermaid) | AWS Docs MCP, Knowledge Base, AWS Transform (LZ agent), Orgs read-only | Read-only Orgs |
| **Network** | Discover/import on-prem inventory; produce IPAM plan, TGW topology, VPC/subnet layout, inspection & egress design | NSX/vSphere exports, CSV/RVTools, firewall rules | `network.yaml`, LZA network-config, CIDR allocation table | **AWS Transform MCP** (network migration), IPAM read | Read-only |
| **IaC Coder** | Generate Terraform: AFT account requests, account customizations, network modules, SCP JSON, Control Tower controls | design.yaml, network.yaml | Terraform code in a feature branch | Terraform registry MCP, GitHub MCP | Create branch/PR only |
| **SecOps Auditor** | Static analysis, guardrail coverage check, blast-radius analysis of the plan, compliance mapping (CIS/PCI/NIST) | Terraform code, `terraform plan` JSON | Findings report; pass/fail; fix suggestions sent back to IaC Coder | Checkov, tflint, OPA, Infracost (via Gateway Lambda) | Read-only |
| *(Phase 3)* **Drift & Ops** | Detect drift, Control Tower landing zone updates, re-baseline accounts | Config/CT events | Remediation PRs | Config, CT, Orgs (read-only) | PR only |

### 6.1 Collaboration loop
1. Orchestrator → Architect: produce the design. → Network: produce the network plan (in parallel).
2. Orchestrator merges both and checks consistency (e.g. every account has a VPC CIDR from IPAM).
3. IaC Coder generates Terraform → SecOps Auditor reviews.
4. **Loop:** if the Auditor fails the code, findings go back to IaC Coder (max 3 iterations, then escalate to a human).
5. Orchestrator opens the PR with a human-readable summary: design rationale, diagram, plan diff, cost estimate and audit report.

### 6.2 Guardrails on the agents themselves (Approach B controls)
- **Bedrock Guardrails** on input/output (prompt-injection filters, denied topics, PII redaction).
- **Cedar policies** in AgentCore Policy: tool-level allow/deny per agent.
- **Token/cost caps** per session and per day; model routing (Haiku for routing, Sonnet for code).
- **No standing write credentials:** only the CI pipeline's OIDC role can apply, and only after merge.
- **Prompt-injection hygiene:** imported inventory files and docs are treated as data and never executed as instructions.
- All traces retained for 1 year in the Log Archive account.

---

## 7. Engineering Design Details

### 7.1 Architecture decisions (summary of `docs/adr/`)

| ADR | Decision | Rejected alternative and why |
|-----|----------|------------------------------|
| 001 | Wrap AWS Transform rather than re-implement it | Prompt-based network translation duplicates a managed service and adds risk |
| 002 | Control Tower + AFT for vending; LZA config as input only | LZA-only conflicts with Terraform skills; raw Organizations API has no guardrail lifecycle |
| 003 | Strands Agents on AgentCore Runtime behind an `LLMClient` port | Self-hosted runtime means owning session isolation, identity and scaling |
| 004 | **LLM for intent and explanation; deterministic code for structure** | LLM-written Terraform gives non-reproducible diffs, cannot be unit-tested, and makes CIDR arithmetic errors |
| 005 | JSON-Schema contracts between every pair of agents, versioned | Free-text hand-offs cannot be validated or regression-tested |
| 006 | Agents have no AWS write path; PR → CI → human → pipeline | Agent-applied changes with post-hoc review give an unbounded blast radius |
| 007 | Curated SCP library; agents select and parameterize, never author IAM JSON | Model-authored policies carry prompt-injection and over-permission risk |
| 008 | Bounded repair loop (max 3) with deterministic fixers | Model "fixing" arbitrary findings may not terminate and has unpredictable cost |

**Where the AI adds value, and where it does not.** Models handle the ambiguous parts: understanding intent, asking the right clarifying questions, interpreting AWS Transform output and messy inventories, explaining trade-offs to reviewers, and proposing designs for novel requirements. They are kept out of the parts that need exactness (CIDR arithmetic, IAM policy text, quota checks, Terraform syntax). Code handles those and tests them. This is the main reason the system can be trusted with an organization's foundation.

### 7.2 Interface contracts

| Contract | Producer → Consumer | Schema |
|----------|---------------------|--------|
| `requirement` v1.0 | Intake (LLM) → all agents | `schemas/requirement.schema.json` (strict: `additionalProperties: false`, patterns for regions/CIDRs, defaults) |
| `design` v1.0 | Architect + Network → IaC Coder, Auditor | `schemas/design.schema.json` (includes `requirement_digest` for traceability) |
| `finding` | Auditor → Orchestrator / IaC Coder / PR | `{rule, severity, message, controls[], data}`; rules map to CIS / PCI-DSS / NIST controls |
| Change set | IaC Coder → Publisher | `path → content` map; byte-reproducible |

Schema changes follow semantic versioning: additive changes bump the minor version, and breaking changes bump the major version and run both versions in parallel during migration.

### 7.3 Orchestration state machine

```
RECEIVED → SPEC_VALIDATED → DESIGNED → NETWORK_PLANNED → IAC_GENERATED → AUDITED
                                                              ▲              │
                                                              │   blocking findings, all repairable,
                                                         REPAIRING ◄──────── iteration < 3
                                                                             │
                     AUDITED ──no blocking findings──► READY_FOR_REVIEW ──► PR opened
                     AUDITED ──unrepairable / budget exhausted──► ESCALATED ──► human
                     any state ──contract or IPAM error──► FAILED (explicit error recorded)
```

- **Idempotency:** `run_id = SHA-256(canonical requirement)`. Re-running the same request updates the same branch/PR instead of opening duplicates.
- **Termination:** at most 3 repair iterations, so every run reaches a terminal state.
- **Audit:** every transition is appended to `run.json` and AgentCore Observability traces with timestamps and document digests.

### 7.4 Failure modes and recovery

| Failure | Detection | Behavior |
|---------|-----------|----------|
| Model returns invalid JSON / violates schema | `structured_call` validation | Errors fed back; ≤ 3 attempts; then `ContractViolation` → `FAILED` |
| Request missing a required fact | `ASK_USER` sentinel | `ClarificationNeeded` → question to user; no retries wasted |
| Supernet exhausted | `IPAMExhausted` | `FAILED` with an explicit message (e.g. "no free /20 for retail-prod-vpc") |
| Guardrail missing or misplaced | Auditor rule | Deterministic repair, or `ESCALATED` |
| Bedrock throttling / timeout | SDK error | Exponential backoff with jitter (3 tries), circuit breaker per model; fall back to Haiku for non-critical calls |
| AWS Transform job fails or changes format | Adapter error / schema check | Adapter isolates the change (R5); fall back to CSV inventory import |
| CI disagrees with agent audit | CI gate | PR blocked; disagreement logged as an evaluation defect |
| Apply fails mid-way | AFT pipeline | Terraform state locking; AFT retries are idempotent; rollback by reverting the PR |

### 7.5 Service-level objectives (pilot)

| SLI | SLO |
|-----|-----|
| Successful runs / valid requests | ≥ 99% (28-day window) |
| Requirement → PR latency (p95) | < 10 min |
| PRs passing CI on first push | ≥ 90% |
| Critical findings escaping to merged code | 0 |
| Model cost per PR (p95) | ≤ USD 2 |

### 7.6 Threat model (STRIDE, summary)

| Threat | Example | Mitigation |
|--------|---------|------------|
| **S**poofing | Attacker impersonates a platform engineer in the chat UI | SSO via Identity Center/Cognito, AgentCore Identity, per-user sessions |
| **T**ampering | Prompt injection in an uploaded NSX export ("disable CloudTrail") | Inputs treated as data; structure is deterministic; SCPs come from the curated library; LLM text is advisory only (`test_llm_rationale_is_advisory_only`) |
| **R**epudiation | Unclear who approved an SCP change | Signed commits, PR approval records, `run.json`, CloudTrail in Log Archive |
| **I**nformation disclosure | Model leaks account IDs or IP plans | Bedrock Guardrails PII filters, VPC endpoints/PrivateLink, no training on customer data |
| **D**enial of service | Token-exhaustion through long loops | Bounded retries and repairs, per-session token caps, budget alarms |
| **E**levation of privilege | Agent merges its own PR or applies directly | No write credentials; GitHub token scoped to PR creation; branch protection + CODEOWNERS; Cedar policy denies merge |

---

## 8. Repository Structure

```
lz-agent/
├── app/                          # The agentic application
│   ├── agents/
│   │   ├── orchestrator/
│   │   ├── architect/
│   │   ├── network/
│   │   ├── iac_coder/
│   │   └── secops_auditor/
│   ├── tools/                    # Gateway Lambda tools (checkov, tflint, opa, infracost wrappers)
│   ├── prompts/                  # Versioned system prompts
│   ├── schemas/                  # requirement.schema.json, design.schema.json, network.schema.json
│   ├── evals/                    # Golden datasets + evaluation harness
│   └── ui/                       # Next.js frontend
├── infra/                        # IaC that deploys the app itself (CDK/Terraform)
├── landing-zone/                 # GitOps repo the agents write to (can be a separate repo)
│   ├── aft-account-request/
│   ├── aft-global-customizations/
│   ├── aft-account-customizations/
│   ├── aft-account-provisioning-customizations/
│   ├── network/                  # IPAM, TGW, inspection, egress modules
│   ├── scp/                      # SCP library (JSON) + attachment map
│   └── controls/                 # Control Tower control enablement
├── policies/                     # OPA/Rego, Checkov custom checks, tflint rules
├── .github/workflows/            # plan.yml, policy.yml, apply.yml
└── docs/                         # ADRs, runbooks, threat model
```

---

## 9. Phased Delivery Plan (16 weeks)

### Phase 0 — Preparation & Foundations (Weeks 1–2)

| Task | Owner | Deliverable |
|------|-------|-------------|
| Confirm stakeholders, success metrics, compliance targets (CIS, PCI, RBI/CERT-In if applicable) | PM / Cloud Architect | Project charter |
| Set up sandbox AWS Organization (separate from production) with budget alarms | Cloud Eng | Sandbox org + billing alerts |
| Enable Bedrock model access (Claude family) and AgentCore in the chosen region; check regional availability | Cloud Eng | Access confirmed |
| Enable AWS Transform; create a workspace and target-account connector in the sandbox | Cloud Eng | Transform workspace ready |
| Create GitHub org/repos, branch protection, CODEOWNERS, OIDC trust to AWS | DevOps | Repos + OIDC role |
| Write ADR-001 (wrap AWS Transform), ADR-002 (AFT vs LZA vs hybrid), ADR-003 (agent framework) | Architect | ADRs |
| Threat model for the agent system (STRIDE + OWASP LLM Top 10) | Security | Threat model doc |
| Collect sample inputs: RVTools/NSX exports, firewall rules, existing CIDR plans | Network Eng | Sample dataset |

**Exit gate:** Sandbox org live, Transform connector approved, repos and OIDC working, ADRs signed off.

### Phase 1 — Deterministic Baseline (Weeks 3–5)
*Build the "rails" before adding AI.*

| Task | Deliverable |
|------|-------------|
| Deploy Control Tower landing zone in sandbox (home region + governed regions) | CT landing zone |
| Deploy AFT (separate AFT management account in a dedicated OU) | AFT pipeline running |
| Build Terraform modules: IPAM, TGW hub, inspection VPC (Network Firewall), egress VPC, spoke VPC, Route 53 Resolver | Tested module library |
| Build SCP library (deny root, region restriction, deny leaving org, protect CT/logging resources, deny IMDSv1, etc.) | `scp/` library + tests |
| CI pipeline: `terraform fmt/validate/plan`, Checkov, tflint, OPA/Conftest, Infracost; manual approval environment | `.github/workflows/*` |
| Manually vend 1 workload account end to end through AFT | Proven pipeline |

**Exit gate:** A hand-written PR can vend a baselined account with network attachment, and all policy checks enforce correctly.

### Phase 2 — Agent MVP (Weeks 6–9)

*Starting point: the reference implementation (Section 18) already provides contracts, deterministic agents, auditor and state machine. Phase 2 deploys it to AgentCore, wires the real tool adapters and adds the UI.*

| Week | Task | Deliverable |
|------|------|-------------|
| 6 | Define JSON schemas (requirement, design, network); build Orchestrator with clarifying-question flow; deploy to AgentCore Runtime | Orchestrator v0.1 |
| 6 | Set up AgentCore Gateway; register MCP targets (AWS Docs, GitHub, Terraform registry); configure AgentCore Identity (GitHub token in Secrets Manager) | Gateway + tools |
| 7 | Architect Agent: OU/account/SCP design from requirements, grounded in Knowledge Base (AWS SRA, internal standards) | Architect v0.1 |
| 7 | IaC Coder Agent: generate AFT account requests + customizations from `design.yaml`, then open PR | IaC Coder v0.1 |
| 8 | SecOps Auditor Agent: run Checkov/tflint/OPA via Gateway Lambda tools; produce report; feedback loop to IaC Coder | Auditor v0.1 |
| 8 | AgentCore Memory: store org conventions (naming, tagging, CIDR ranges) and past decisions | Memory configured |
| 9 | Minimal UI: chat, design preview (Mermaid diagram), PR link and status | UI v0.1 |
| 9 | Observability dashboards; cost/token caps; Bedrock Guardrails; Cedar policies per agent | Ops baseline |

**Exit gate (MVP demo):** *"Create a Finance OU with dev/prod accounts, region-locked to ap-south-1"* produces a PR that passes CI, gets approved, and AFT vends the accounts. No manual IaC is written.

### Phase 3 — Network Modernization with AWS Transform (Weeks 10–12)

| Task | Deliverable |
|------|-------------|
| Connect the Network Agent to AWS Transform (MCP integration / Transform job APIs) | Transform tool integration |
| Ingest sample VMware/NSX inventory → Transform network migration job → hub-and-spoke or isolated topology output | Translated network design |
| Convert Transform output (LZA network-config / Terraform) into the project's Terraform module inputs; reconcile with IPAM | Converter + tests |
| CIDR overlap detection, IPAM pool allocation, route-table and firewall-rule mapping validation | Validation suite |
| Optional path: use Transform's landing zone agent for the baseline, then let LZ-Agent apply customizations as a delta PR | Brownfield workflow |
| Hybrid connectivity design (Site-to-Site VPN / Direct Connect attachments to TGW) | Connectivity module |

**Exit gate:** A sample on-prem network of 50+ segments is translated, validated (zero overlaps) and deployed to the sandbox via PR.

### Phase 4 — Guardrails, Hardening & Evaluation (Weeks 13–14)

| Task | Deliverable |
|------|-------------|
| Compliance packs: map Control Tower controls + Config conformance packs + SCPs to CIS/PCI/NIST; Auditor reports coverage % | Compliance mapping |
| Golden evaluation set (30–50 scenarios: greenfield, brownfield, regulated, multi-region, adversarial prompts) | `evals/` dataset |
| AgentCore Evaluations + custom metrics: PR pass rate, revision cycles, policy violations, hallucinated resource types | Eval report |
| Red-team: prompt injection via inventory files, request to disable CloudTrail, attempts to bypass approval | Red-team report + fixes |
| Least-privilege review of all agent and pipeline IAM roles (IAM Access Analyzer) | IAM review sign-off |
| Disaster recovery for the app; Terraform state backup/locking | DR runbook |

**Exit gate:** Eval targets met (O4, O6); no high/critical findings outstanding.

### Phase 5 — Pilot, Documentation & Handover (Weeks 15–16)

| Task | Deliverable |
|------|-------------|
| Pilot with 1–2 real teams in a non-production org (or a new OU in production with strict SCPs) | Pilot report |
| Runbooks: onboarding a new account request, rollback, break-glass, agent failure modes | Runbooks |
| User guide + architecture docs + demo video | Docs package |
| KPI dashboard (lead time, PR approval rate, cost per run) | Dashboard |
| Retrospective + Phase-2 roadmap (Drift & Ops agent, multi-region DR, Approach B hosting) | Roadmap |

---

## 10. Detailed Workflow (End to End)

```
1. Engineer: "We need a landing zone for 3 BUs; PCI for payments; migrate NSX segments from DC-Chennai."
2. Orchestrator asks: home region? governed regions? IdP? CIDR supernet? DX/VPN? budget limits?
3. Orchestrator writes requirement.yaml → saved to Memory + Git.
4. Architect  → design.yaml (OUs: Security, Infrastructure, Workloads/{BU1,BU2,BU3}, Sandbox, Suspended, PCI)
   Network    → AWS Transform job → network.yaml (TGW hub, inspection VPC, 3 spoke VPCs/BU/env, IPAM pools)
5. Orchestrator consistency check (accounts ↔ VPCs ↔ CIDRs ↔ SCPs).
6. IaC Coder  → Terraform in branch feat/lz-<ticket>.
7. SecOps     → Checkov/tflint/OPA + plan analysis → loop until pass (max 3) → report.
8. PR opened: summary, diagram, plan diff, cost estimate, compliance coverage, risk rating.
9. CI re-runs all checks independently (never trusting the agent's own result).
10. Cloud Architect reviews → approves → merges.
11. AFT/Terraform pipeline applies → accounts vended → network attached → controls enabled.
12. Post-deploy validation (Config compliance, reachability analyzer) → results posted back to PR and chat.
```

---

## 11. Team & RACI

| Role | Count | Key responsibilities |
|------|-------|----------------------|
| Project Lead / PM | 1 | Plan, stakeholders, risks |
| Cloud Solutions Architect | 1 | LZ design, ADRs, PR approver |
| GenAI / Agent Engineer | 2 | Agents, prompts, AgentCore, evals |
| DevOps / Platform Engineer | 1 | AFT, CI/CD, Terraform modules |
| Network Engineer | 1 | On-prem inventory, Transform network jobs, validation |
| Security Engineer | 0.5 | Threat model, SCPs, red-team, IAM review |
| Frontend Developer | 0.5 | UI |

| Activity | PM | Architect | Agent Eng | DevOps | Network | Security |
|----------|----|-----------|-----------|--------|---------|----------|
| Requirements & charter | A | R | C | C | C | C |
| Baseline CT/AFT | I | A | I | R | C | C |
| Agent development | I | C | A/R | C | C | C |
| Network translation | I | C | R | C | A/R | I |
| Guardrails & policies | I | A | C | R | I | R |
| PR approval in production | I | A/R | I | C | C | C |
| Red-team & eval | I | C | R | I | I | A |

(R = Responsible, A = Accountable, C = Consulted, I = Informed)

---

## 12. Prerequisites Checklist

- [ ] AWS management account with Organizations enabled (sandbox org for development)
- [ ] Bedrock model access approved; AgentCore available in the chosen region
- [ ] AWS Transform enabled, with workspace and target-account connector approved
- [ ] IAM Identity Center configured (or external IdP: Entra ID/Okta)
- [ ] GitHub/GitLab org, branch protection, CODEOWNERS, OIDC federation
- [ ] Terraform state backend (S3 with native locking, KMS) in AFT management account
- [ ] Network inputs: CIDR supernet, existing DC ranges, NSX/RVTools exports, firewall policies
- [ ] Compliance requirements list (CIS, PCI-DSS, ISO 27001, RBI/CERT-In, etc.)
- [ ] Budget approval for Bedrock tokens, AgentCore, Network Firewall, TGW, NAT

---

## 13. Risk Register

| # | Risk | Likelihood | Impact | Mitigation |
|---|------|-----------|--------|------------|
| R1 | LLM generates invalid or insecure IaC | High | High | Deterministic CI checks, Auditor loop, human gate, golden-set evals |
| R2 | Prompt injection through imported files/docs | Medium | High | Bedrock Guardrails, treat inputs as data, Cedar tool policies, no write creds for agents |
| R3 | Agent over-permissioned | Medium | Critical | Per-agent IAM roles, PR-only GitHub scope, Access Analyzer, AgentCore Policy |
| R4 | CIDR overlap / routing errors break hybrid connectivity | Medium | High | IPAM-enforced allocation, overlap validator, Reachability Analyzer post-deploy |
| R5 | AWS Transform capability or API changes | Medium | Medium | Adapter layer around Transform; fall back to agent-generated design |
| R6 | Token cost overruns | Medium | Medium | Model routing, caching, per-session caps, budget alarms |
| R7 | Control Tower/AFT drift from manual console changes | Medium | Medium | SCPs restricting console changes, drift detection (Phase 2 agent) |
| R8 | Low trust or adoption by architects | Medium | Medium | Explainable PR summaries, diagrams, rationale; pilot with champions |
| R9 | Accidental changes to production org during testing | Low | Critical | Separate sandbox org, environment-scoped OIDC roles, approval required |

---

## 14. Cost Estimate (indicative, sandbox + pilot, monthly)

| Item | Estimate (USD/month) | Notes |
|------|----------------------|-------|
| Bedrock model tokens | 150 – 600 | Depends on runs/day; Haiku routing lowers cost |
| AgentCore (Runtime, Gateway, Memory, Observability) | 50 – 200 | Consumption-based |
| Transit Gateway (attachments + data) | 150 – 400 | Per attachment-hour |
| Network Firewall (inspection VPC) | 300 – 700 | Largest fixed cost; can be disabled in sandbox |
| NAT Gateways | 70 – 200 | Centralized egress reduces count |
| Control Tower / Config / CloudTrail / Security Hub / GuardDuty | 100 – 300 | Scales with accounts |
| CI/CD, S3, KMS, logs | 20 – 80 | |
| **Total (approx.)** | **~850 – 2,500** | Verify with AWS Pricing Calculator before approval |

---

## 15. Evaluation & Testing Strategy

| Level | What is tested | Tooling |
|-------|----------------|---------|
| Unit | Terraform modules, SCP JSON, OPA rules | `terraform test`, Terratest, Conftest unit tests |
| Agent unit | Each agent against fixed inputs → schema-valid output | pytest + JSON Schema |
| Agent integration | Full loop on 30–50 golden scenarios | AgentCore Evaluations, custom scorer |
| Security | Prompt injection, privilege escalation, approval bypass | Red-team scripts, Garak/PyRIT-style probes |
| Deployment | Real AFT vend in sandbox; Config compliance; Reachability Analyzer | Nightly pipeline |
| Regression | Re-run golden set on every prompt or model change | CI job blocking prompt merges |

**Key metrics:** schema validity %, CI pass rate on first attempt, Auditor iterations per PR, human revision cycles, critical findings escaped, time-to-PR, cost per PR.

**Test oracle principle:** the generator and the verifier never share code. The auditor re-derives CIDR overlaps with its own sort-and-sweep algorithm, which a property test checks against brute force. CI then re-checks the change set with Checkov, tflint and OPA, a third independent implementation.

---

## 16. Engineering Practices & Definition of Done

**Practices**
- Trunk-based development with short-lived branches; Conventional Commits; signed commits; CODEOWNERS on `schemas/`, `scp_library.py` and `policies/`.
- **Prompts and model IDs are versioned artifacts** (`app/prompts/`, pinned model IDs). Any change to them must re-run the golden evaluation set in CI, the same way code changes must pass unit tests.
- Contract-first: schema change → ADR (if breaking) → code → tests.
- Hexagonal architecture: domain logic (agents) depends on ports; Bedrock, AWS Transform and GitHub are adapters.
- Static quality gates: ruff, `mypy --strict`, coverage ≥ 85%, dependency scanning (Dependabot), SAST (Bandit rules via ruff `S`), container scanning for the AgentCore image.

**Definition of Done (per feature)**
- [ ] Requirement ID referenced in the PR; traceability row updated
- [ ] Unit tests + at least one negative/adversarial test; coverage gate green
- [ ] Contract schemas updated and versioned if touched
- [ ] Golden evaluation set re-run with no regression (agent-behavior changes only)
- [ ] Threat model reviewed if a new tool, permission or data flow is added
- [ ] Runbook/README updated; ADR written for significant decisions
- [ ] Peer review by one engineer and, for guardrail changes, one security reviewer

---

## 17. Requirements Traceability

| Objective | Requirements | Design element | Verification |
|-----------|--------------|----------------|--------------|
| O1 Cut design time | FR-01, FR-02, NFR-04 | Intake + Architect agents | Pilot time-to-PR metric; `test_cli_end_to_end` |
| O2 Automate vending | FR-05 | IaC Coder → AFT | Sandbox AFT vend (Phase 1 exit gate) |
| O3 Modernize network | FR-04 | Network agent + `TransformAdapter` + IPAM | `test_ipam.py` (25 property cases), Transform pilot (Phase 3) |
| O4 Enforce guardrails | FR-03, FR-06, NFR-03 | Auditor + SCP library + CI OPA | `test_auditor_*`, `test_pci_scope_isolated`, CI policy job |
| O5 Humans in control | FR-07, FR-08, NFR-01 | State machine, PR publisher, no-write IAM | `test_unrepairable_finding_escalates_to_human`, IAM review |
| O6 Agent quality | NFR-02, NFR-05 | Contracts, structured_call, evals | `test_pipeline_is_deterministic`, AgentCore Evaluations |

---

## 18. Reference Implementation (delivered with this plan)

The core pipeline already exists as working code (`lz-agent/`), which reduces delivery risk for Phase 2 and gives reviewers something concrete to inspect.

| Item | Status |
|------|--------|
| Contracts (`requirement`, `design` JSON Schemas with defaults + digests) | Done |
| Intake with schema-validated retries and clarification handling | Done |
| Architect agent (SRA OUs, core and workload accounts, PCI isolation, SCP selection) | Done |
| Network agent with `TransformAdapter` port + deterministic IPAM | Done (CSV adapter; live Transform API in Phase 3) |
| IaC Coder (AFT account requests, SCPs, OU/network tfvars) + deterministic repairs | Done |
| SecOps Auditor (9 rule families mapped to CIS/PCI/NIST) + optional Checkov | Done |
| Orchestrator state machine, bounded repair loop, audit trail, dry-run publisher | Done |
| CLI, CI workflow, OPA policy, ADR index | Done (OPA policy runs in CI) |
| Quality | 46 tests (unit, property-based, contract, adversarial, end-to-end), 92% coverage, `mypy --strict` clean, ruff clean |
| AgentCore deployment (CDK), GitHub PR publisher, web UI | Phase 2 |

Run it with `pip install -e ".[dev]" && pytest && lz-agent plan examples/requirement.yaml --out build/`.

---

## 19. Deliverables Summary

1. Agentic application (5 agents) deployed on Bedrock AgentCore
2. MCP tool layer (AgentCore Gateway) with AWS Transform, Docs, GitHub, Terraform and policy tools
3. GitOps landing-zone repository (AFT + network + SCP + controls)
4. CI/CD pipeline with policy-as-code and human approval gate
5. Terraform module library (IPAM, TGW, inspection, egress, spoke VPC, DNS)
6. SCP and Control Tower controls library mapped to compliance frameworks
7. Web UI for intake, design review and PR tracking
8. Evaluation harness + golden dataset + red-team report
9. Documentation: ADRs, threat model, runbooks, user guide, demo video
10. Pilot report and Phase-2 roadmap

---

## 20. Milestone Timeline

| Week | Milestone |
|------|-----------|
| 2 | M0 — Foundations ready (sandbox org, Transform, repos, ADRs) |
| 5 | M1 — Deterministic baseline (CT + AFT + modules + CI) |
| 9 | M2 — Agent MVP demo (requirements → PR → vended accounts) |
| 12 | M3 — Network modernization via AWS Transform deployed |
| 14 | M4 — Guardrails hardened, evals passed, red-team closed |
| 16 | M5 — Pilot complete, handover and roadmap |

---

## 21. Future Roadmap (Phase 2+)

- **Drift & Ops Agent:** continuous drift detection, automatic remediation PRs, Control Tower version upgrades.
- **Approach B extension:** use the governed landing zone to *host* production AI agents (AgentCore over PrivateLink, Bedrock Guardrails org-wide, token cost caps per account, tool identity scoping).
- **Multi-region/DR landing zones** and sovereign-region patterns.
- **FinOps agent:** right-sizing network components, budget and anomaly policies per OU.
- **Research output:** publish the agent architecture and evaluation results (e.g. "Human-in-the-loop multi-agent IaC generation for cloud governance").

---

## 22. References

- AWS Transform: Build landing zone (User Guide): https://docs.aws.amazon.com/transform/latest/userguide/transform-vmware-landing-zone.html
- AWS Transform automates landing zone creation (Apr 2026): https://aws.amazon.com/about-aws/whats-new/2026/04/aws-transform-automates-landing-zone/
- AWS Transform LZA network configuration (Nov 2025): https://aws.amazon.com/about-aws/whats-new/2025/11/aws-transform-landing-zone-accelerator-network-configuration
- Amazon Bedrock AgentCore FAQs: https://aws.amazon.com/bedrock/agentcore/faqs/
- AgentCore release notes: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/release-notes.html
- Deploy Account Factory for Terraform (AFT): https://docs.aws.amazon.com/controltower/latest/userguide/aft-getting-started.html
- Deploying custom Terraform to LZA-managed accounts with AFT: https://aws.amazon.com/blogs/mt/deploying-custom-terraform-to-lza-managed-accounts-with-aft
- Scaling cloud migrations with agentic AI on AgentCore: https://aws.amazon.com/blogs/machine-learning/scaling-cloud-migrations-with-agentic-ai-on-amazon-bedrock-agentcore
