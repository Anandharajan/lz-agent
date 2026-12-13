# Acceptance report: LZ-Agent two-day prototype

**Scope verified:** local prototype only (assumption in the brief). Nothing was deployed to AWS.
**Environment of record:** Python 3.13.18 on Linux (cloud workspace). **Not yet run on Windows** (see Limitations).
**Evidence folder:** `evidence/`

## Summary

| Check | Command | Observed result | Evidence |
|---|---|---|---|
| All stdlib suites | `python -m unittest discover -s tests -p "test_*.py" -v` | **75 tests, OK** (19 acceptance, 2 discovery, 20 agentic, 10 generic, 7 post-deploy, 4 runtime, 8 security, 5 evals/models) | `evidence/test_log.txt` |
| Golden set (offline baseline) | `python demo.py --eval` | **20/20 scenarios**, guardrail scenarios 100% | `evidence/golden_set_report.md` |
| Baseline (pre-existing) suite | `python -m pytest tests_pytest` | **46 passed**, unchanged by this work | `evidence/pytest_baseline_log.txt` |
| Successful Finance example | `python demo.py --example finance --out build` | `READY_FOR_REVIEW`, exit 0 | `evidence/sample_runs/success-*/` |
| Blocked example | `python demo.py --example blocked --out build` | `BLOCKED` (`ALLOC-EXHAUSTED`), exit 0 | `evidence/sample_runs/blocked-*/` |
| Browser demo | `python demo.py --serve --host 127.0.0.1 --port 8765` | Clarification, success and blocked paths rendered | `evidence/screenshots/`, `evidence/browser_rehearsal_log.json` |
| Clean extraction | `python scripts/verify_package.py <zip>` | All commands re-run from a fresh extraction with `python -I -S` (no site-packages): **ALL CHECKS PASSED** | `evidence/clean_extraction_log.txt` |
| Agent run (CLI) | `python demo.py --agent "Create Finance dev and prod accounts in ap-south-1." --answer 10.42.0.0/16 --approve Anand` | `APPROVED` (dry-run PR) after clarify → 7 tools → audit → review | `evidence/sample_agent_session/` |
| Agent mode in browser | `/agent` | NEEDS INPUT → READY FOR REVIEW (20 trace events) → APPROVED | `evidence/screenshots/05-08_*.png`, `evidence/agent_browser_rehearsal_log.json` |
| Static quality | `ruff check .` / `mypy src` (strict) | Clean / no issues in 24 source files | rerun with `requirements-dev.txt` |
| GitHub Actions | `ci` (quality gate + Checkov/tflint/OPA re-verification) and `demo` workflows | Both green on GitHub-hosted Linux runners | Actions tab of the repository |

## Criteria from the brief

| # | Criterion | How verified | Test(s) | Observed |
|---|---|---|---|---|
| 1 | **Clarification:** missing supernet produces a specific question and no ready bundle; supplying it resumes with prior answers intact | Automated + browser | `AT01Clarification.*`, `AT05BrowserHttp.test_form_clarify_success_and_blocked` | Status `NEEDS_INPUT`; one question on `network.supernet`; no `proposal/` folder; resumed run keeps `finance` / `dev, prod` / `ap-south-1` and reaches `READY_FOR_REVIEW` in a new run directory |
| 2 | **Successful proposal:** exactly two unique workload requests, CIDRs 10.42.1.0/24 and 10.42.2.0/24; REVIEW.md reports the occupied range, selected controls and outstanding prerequisites | Automated | `AT02SuccessfulProposal.*` | `finance-dev.tf`, `finance-prod.tf` (OUs Finance-NonProd / Finance-Prod); dev 10.42.1.0/24, prod 10.42.2.0/24 with "Skipped: 10.42.0.0/24" reasons; REVIEW.md lists inventory line 2, RegionRestriction and WorkloadHardening (enforcement *not tested*), prerequisites and checklist |
| 3a | Fully consumed /24 supernet blocked | Automated + browser | `test_fully_consumed_supernet_is_blocked` | `BLOCKED` / `ALLOC-EXHAUSTED`, names inventory line 2; no bundle |
| 3b | Malformed CIDR input | Automated | `test_malformed_supernet`, `test_malformed_inventory_names_the_line` | `INPUT-CIDR-SYNTAX` (supernet with host bits); `INPUT-INVENTORY-CIDR` naming line 3 |
| 3c | Duplicate account identities | Automated | `test_duplicate_account_identity` | `INPUT-DUPLICATE-ACCOUNT` for `finance-dev` (from "dev, development, prod") |
| 3d | Independent audit rejects an overlapping design supplied directly | Automated | `test_auditor_independently_rejects_overlapping_design` | AUD-05 fails (VPC overlap); AUD-06 fails (inventory collision); AUD-07 fails (duplicate e-mail) |
| 3e | Unsupported / ambiguous requests rejected with an actionable message | Automated | `test_unsupported_and_ambiguous_requests_rejected` | `REQ-UNSUPPORTED` ("Delete ..."), `REQ-AMBIGUOUS` ("Finance and HR") |
| 4a | **Reproducibility:** same input into two directories, identical deterministic files | Automated | `test_same_input_gives_identical_proposal_bytes` | 7 documented files + account requests + policies byte-identical; no run ID inside them; `run.json` differs (timestamps) |
| 4b | A failed attempt cannot display an earlier success | Automated | `test_failed_attempt_cannot_show_earlier_success` | Failed run holds only `STATUS.md`, `run.json`; its REVIEW.md path resolves to nothing |
| 5 | **Browser rehearsal** | See below | `AT05BrowserHttp.*` + headless Chromium | All three paths observed |
| 6 | Safe file handling: controlled names, escaped input, confined access | Automated | `test_artifact_access_is_confined`, `test_input_is_escaped_and_paths_confined` | Traversal attempts return 404; `<script>` input rendered escaped; CSP `default-src 'none'` |
| 7 | Stdlib-only operation | Automated + clean extraction | `AT06StdlibOnlyAndCli.*`, `verify_package.py` | Workflow runs with `jsonschema`/`yaml` blocked; built-in validator agrees with the schema; full run with `-I -S` |

## Agentic application: criteria and evidence

| # | Criterion | Test(s) | Observed |
|---|---|---|---|
| G1 | Agent asks instead of guessing and resumes with the answer | `OfflinePlannerEndToEnd.test_clarify_build_review_publish_approve`, `OpenWeightModelLoop.*` | Session pauses as NEEDS_INPUT; the reply reaches the model as a tool result; it resumes to READY_FOR_REVIEW |
| G2 | Agent chains tools to a complete, audited proposal | same | Tool order submit → inventory → design → allocate → render+audit → review → finish; CIDRs 10.42.1.0/24 and 10.42.2.0/24 |
| G3 | Agent recovers from a failure, or blocks cleanly | `test_agent_recovers_from_exhausted_supernet`, `test_user_declines_then_blocked_without_bundle` | Offers options on exhausted space; a new range leads to READY; "stop" leads to BLOCKED with no bundle |
| G4 | Open-weight model integration (OpenAI-compatible tool calling) | `OpenWeightModelLoop`, `ClientFormats.*` | Correct request format (system, tools, tool messages), response parsing, recovery from malformed or text-only tool calls; Ollama / Hugging Face / OpenRouter / vLLM presets |
| G5 | Guardrails hold even if the model misbehaves | `Guardrails.*` | Early `finish` refused; prompt injection in inventory cannot publish; model cannot pass CIDRs; unknown tools / bad JSON lead to escalation after 3 errors; step budget; model outage leads to ESCALATED |
| G6 | Independent reviewer agent (advisory) | `test_llm_reviewer_and_fallback` | Structured LLM review parsed; unusable output falls back to labelled heuristic review |
| G7 | Human approval gate → GitHub PR | `test_github_pull_request_calls`, `test_approval_requires_ready` | Correct GitHub API sequence (ref → branch → 2 files → PR); approval only from READY; dry-run plan when not configured |
| G8 | Browser agent flow, escaping, confinement | `AgentWebFlow.test_browser_agent_flow` | Start → ask → reply → ready → approve over HTTP; approver name escaped; traversal returns 404 |

**Not verified against a live model.** No model API key or Ollama server was available in the build environment.
The live path is covered by wire-format tests only. Before presenting, run one session with
`--provider ollama` or `--provider huggingface` and keep its `session.json` as evidence.

## Generic deployment (v0.2): criteria and evidence

| Workstream | Criterion | Test(s) | Observed |
|---|---|---|---|
| W1 | Organization profile drives naming, e-mails, OU strategy, VPC sizes, compliance; multi-BU when allowed | `test_generic.Profiles.*` | `acme-finance-prod`, prod /22 vs dev /24, PciControls for payments; `env` strategy yields shared Prod/NonProd OUs |
| W1 | Brownfield: existing OUs reused in AFT `Name (ou-id)` form; existing accounts refused | `test_generic.Brownfield.*` | `"Finance-Prod (ou-ab12-cd34ef56)"` in the request; `ORG-ACCOUNT-EXISTS` |
| W2 | Bedrock open-weight preset; reviewer from another family; token budget; golden set | `test_evals_models.*` | correct endpoint and bearer auth; budget leads to ESCALATED; offline baseline 20/20 |
| W3 | AWS Transform-style exports (LZA, CloudFormation, Terraform) become occupied ranges; agent imports them first | `test_generic.ArtifactImport.*` | all three formats parsed; allocations avoid them |
| W4 | GitHub App RS256 JWT; AFT customization validates | `test_postdeploy.Units.test_github_app_jwt_is_valid_rs256`; CI `aft-terraform` | signature verifies; `terraform validate` in CI |
| W5 | Probes classify SCP denials precisely and never create resources | `test_postdeploy.*` | denied / allowed / not-enforced / error; fake EC2 asserts `DryRun=True` |
| W6 | Prowler OCSF parsed; critical findings fail verification | `test_postdeploy.*` | counts per status/severity; VERIFICATION_FAILED on criticals |
| W7 | AgentCore HTTP contract, MCP protocol, S3 session hand-off | `test_runtime.*` | `/ping` Healthy; JSON-RPC errors correct; session resumed on a different instance |
| W8 | Model cannot approve, smuggle values, traverse files, or skip the audit via injected text | `test_security.*` | all refused |

**Not run against real AWS:** no sandbox organization, model key or Ollama server was available in the build
environment, and the AWS connector was not signed in. Every AWS interaction is exercised against fakes that use the
real API shapes and error codes.

## Browser rehearsal: what was observed, and how

| Step | Checked by HTTP / automated test | Rendered in a real browser | Observed by a person |
|---|---|---|---|
| Prefilled form + intake-mode badge | Yes (`AT05`) | Yes, headless Chromium, `01_form_prefilled.png` | Screenshots reviewed by Claude, not by a human operator |
| Missing-supernet question; fields retained; supernet highlighted | Yes | Yes, `02_clarification.png` | As above |
| Supply 10.42.0.0/16 → READY FOR REVIEW, both CIDRs, REVIEW.md link opens | Yes | Yes, `03_ready_for_review.png` | As above |
| Blocked example → BLOCKED, ALLOC-EXHAUSTED, no review | Yes | Yes, `04_blocked.png` | As above |

**Still to do by the owner:** one manual run-through on the presenting Windows machine, following `DEMO.md`.

## Limitations and outstanding work

- **Not verified on Windows / PowerShell.** The code uses `pathlib` and the standard library only, and the verifier
  is cross-platform Python. Run `python scripts\verify_package.py <zip>` on the presenting machine to confirm.
- Manual-mode intake is template-based; agent mode understands free text when a model is configured (offline planner otherwise).
- Agent mode has not yet been run against a live open-weight model (see G-section note).
- Outstanding (per the brief): live PR publishing, AWS Transform discovery, Bedrock/AgentCore hosting, AFT deployment,
  control-enforcement testing, compliance assessment, pilot and operational handover.
- **First live integration for a sandbox deployment:** commit the generated account requests (after the substitutions
  in `AFT_MODULE_CONTRACT.md`) to an AFT account-request repository in a sandbox organization.
- The OPA policy in `policies/opa/` runs in the GitHub `ci` workflow (with Checkov and tflint on the generated change set); it passed on run #3.
- If the evaluator's rubric requires AWS accounts actually provisioned through AFT, this deliverable does not meet it.
  That needs a sandbox organization and a separate commitment.
