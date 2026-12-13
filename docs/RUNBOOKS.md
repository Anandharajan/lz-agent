# Runbooks

Each runbook gives the symptom, how to diagnose it and the fix. Session files live in
`build/agent_sessions/<id>/`, or in S3 under `LZ_SESSION_BUCKET`.

## 1. Session is ESCALATED
- **Symptom:** status `ESCALATED` with `outcome.reason`.
- **Diagnose:** open the session page (`/agent/s/<id>`) and read the last trace events.
  - *Step or token budget exhausted:* the model looped. Check the golden-set report for that model.
  - *Consecutive tool errors:* the model keeps calling tools wrongly.
  - *Model unavailable:* endpoint, auth or throttling.
- **Fix:**
  - Retry with the same request. A new session is cheap, and proposals are deterministic for the same requirement.
  - If a model keeps escalating, switch `LZ_MODEL` to the next model in the selection report.
  - For outages, fall back to `LZ_MODEL_PROVIDER=offline` (the deterministic planner) so work continues.

## 2. Model endpoint errors (HTTP 401/403/429/5xx)
- **401/403:** check the key (`AWS_BEARER_TOKEN_BEDROCK`, `HF_TOKEN`…) and the model ID. On Bedrock, confirm the
  model is enabled in the region.
- **429/5xx:** the client retries with backoff (3 attempts). Persistent throttling: lower concurrency, request a
  quota increase, or use a second region or model.

## 3. AFT did not create the account after merge
- **Diagnose:** `python demo.py --deployment-status <id> --aws-profile <mgmt-readonly>` shows "not created yet".
  In the AFT management account, check the account-request pipeline, the provisioning Step Functions execution and
  the customization pipeline logs.
- **Common causes:**
  - The e-mail is already used by another AWS account.
  - The OU is not registered with Control Tower.
  - The nested-OU format is wrong (`Name (ou-xxxx)`).
  - The account quota is reached.
- **Fix:** correct the request through a new PR (revert, then re-propose). Never edit accounts by hand outside AFT.

## 4. Post-deployment verification FAILED
- **VER-02 (wrong OU):** move the account via AFT (change `ManagedOrganizationalUnit` in a PR). AFT can re-apply
  customizations on OU moves.
- **VER-04 (VPC missing):** check the `workload-baseline` customization pipeline. `vpc_cidr` must be present in the
  request's `custom_fields`.
- **Probe "not-enforced" or "allowed" where "denied" was expected:** the SCP is not attached or not effective.
  Confirm the attachments in Organizations, and that the probe ran with `lz-agent-enforcement-probe` (not an exempt
  role).
- **Probe "error":** read the detail (throttling, missing role, missing subnet). Re-run `--post-deploy`; it is
  idempotent.
- **Prowler critical findings:** treat as security defects. Fix through customizations, then re-run.

## 5. Rollback
- **Proposal stage:** close the PR. Nothing was deployed.
- **After merge:** revert the PR. For accounts already created, follow your account-closure procedure (closed
  accounts stay suspended for 90 days). Remove the account request from the AFT repo in the same PR.

## 6. Rotating credentials
- **GitHub App:** rotate the private key in the App settings and update `LZ_GITHUB_APP_PRIVATE_KEY`. Installation
  tokens are short-lived and minted per approval.
- **Bedrock API key:** rotate, update the secret, and restart or redeploy the runtime.

## Service-level objectives (pilot)

| SLI | Objective |
|---|---|
| Proposal latency (request → READY or NEEDS_INPUT), p95 | < 10 minutes |
| Sessions ending ESCALATED due to model errors | < 5% per week |
| Deployment success (approved PR → VERIFIED) | ≥ 95% |
| Guardrail probes passing on new accounts | 100% |
| Critical Prowler findings on new accounts | 0 |
