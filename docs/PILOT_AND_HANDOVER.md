# Pilot and handover (W9)

## Stage 1: Shadow test (read-only, ~2 hours)
Follow `docs/SHADOW_TEST.md` with the organization's network engineer and architect.
**Exit:** proposals match expert designs on OU placement, address allocation and collision-freedom.

## Stage 2: Sandbox end to end (2 weeks)
1. Sandbox organization: Control Tower, AFT, the four AFT repositories, `workload-baseline` copied into
   account-customizations, and SCPs attached.
2. Configure the variables and secrets in `.github/workflows/sandbox-e2e.yml`.
3. Daily: one real request, then human approval, then merge, then `--post-deploy`. The nightly workflow re-verifies
   the canary and re-runs the golden set on the live model.

**Exit:** 10 consecutive working days of VERIFIED deployments with no manual fixes, and a golden-set pass rate of at
least 95% on the selected open-weight model.

## Stage 3: Pilot in the real organization (one business unit, non-production first)
- **Preconditions:**
  - read-only discovery role and the post-deploy runner role created and reviewed with IAM Access Analyzer;
  - GitHub App installed on the production account-request repository;
  - CODEOWNERS = cloud architects;
  - change window agreed.
- Start with `dev` and `test` accounts, then `prod` after two clean runs.
- **Exit:** sign-off by the cloud architect and the security reviewer.

## Handover checklist
- [ ] Operations team ran a request end to end without the developers present
- [ ] Runbooks (`docs/RUNBOOKS.md`) walked through, including rollback
- [ ] SLO dashboard: proposal latency, escalation rate, deployment success, probe pass rate, Prowler criticals
- [ ] On-call owner named for the runtime and for AFT
- [ ] Model selection report archived; model ID pinned in configuration
- [ ] Organization profile reviewed and stored in the organization's repository
- [ ] Recorded demo and a one-page user guide for platform engineers
- [ ] Quarterly review scheduled: golden set re-run, IAM review, dependency and MCP server updates
