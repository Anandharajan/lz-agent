# Architecture Decision Records

| ADR | Decision | Status | Key alternatives rejected |
|-----|----------|--------|---------------------------|
| 001 | **Wrap AWS Transform, don't rebuild it.** Transform supplies discovery, network translation and baseline LZ design; LZ-Agent adds org standards, GitOps conversion, audit and approval. | Accepted | Re-implementing network translation with prompts (high risk, duplicates a managed service) |
| 002 | **Control Tower + AFT** for account vending; LZA network config accepted as an *input* only. | Accepted | LZA-only (CloudFormation/CDK, conflicts with the team's Terraform skills); raw Organizations API (no guardrail lifecycle) |
| 003 | **Strands Agents on Bedrock AgentCore Runtime**, models behind an `LLMClient` port. | Accepted | Self-hosted agent runtime on ECS (we'd own session isolation, identity and scaling ourselves) |
| 004 | **LLM for intent and explanation; deterministic code for structure.** Requirement extraction is LLM + schema; OU/account/SCP/IPAM/IaC generation is rule- and template-based. | Accepted | End-to-end LLM-generated Terraform (non-reproducible diffs, untestable, CIDR arithmetic errors) |
| 005 | **Schema-validated contracts** (JSON Schema 2020-12) between every pair of agents, versioned via `schema_version`. | Accepted | Free-text hand-offs (cannot be validated or regression-tested) |
| 006 | **Agents have no AWS write path.** Output is a PR; CI re-verifies; humans approve; only the AFT pipeline's OIDC role applies. | Accepted | Agent-applied changes with post-hoc review (unbounded blast radius) |
| 007 | **Curated SCP library.** Agents select and parameterise reviewed policies; they never author IAM JSON. | Accepted | Model-authored policies (prompt-injection and over-permission risk) |
| 008 | **Bounded repair loop** (max 3) with deterministic fixers; unknown findings escalate. | Accepted | Letting the model "fix" arbitrary findings (non-terminating, unpredictable cost) |

Each ADR follows the Nygard template (Context, Decision, Consequences) in `docs/adr/NNN-title.md` as the project matures.
