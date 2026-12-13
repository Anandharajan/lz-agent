# IAM for LZ-Agent

| Role | Policy | Can | Cannot |
|---|---|---|---|
| Agent runtime (AgentCore execution role) | `agent-runtime-policy.json` | call models on Bedrock, read the organization, keep sessions in one S3 prefix, write logs | create/modify accounts, networks or policies; merge PRs |
| Post-deploy runner (tooling account) | `post-deploy-runner-policy.json` | read organization status; assume the two roles below | anything else |
| `lz-agent-verifier` (each workload account, from `workload-baseline`) | AWS managed `SecurityAudit` + `ViewOnlyAccess` | read configuration for verification and Prowler | write |
| `lz-agent-enforcement-probe` (each workload account) | probed actions only (DryRun EC2; StopLogging on a non-existent trail) | prove SCP denials | create resources (probes always use DryRun / non-existent targets) |
| GitHub App | Contents + Pull requests on the account-request repo | open PRs | merge (branch protection + CODEOWNERS) |
| AFT pipeline | AFT-managed roles | create accounts, run customizations | — |

Replace `REPLACE-session-bucket` before use, and validate every policy with IAM Access Analyzer.
