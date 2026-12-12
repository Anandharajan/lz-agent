# LZ-Agent | Two-day implementation brief

## Mandate for Claude Code

Implement and demonstrate a local, reviewable landing-zone planning prototype in the current writable project folder. Budget two working days of eight hours each. Work through implementation, tests, a browser demonstration, and packaging. The companion 16-week plan is architectural background. Use this brief as the delivery scope. Assume the evaluator accepts a local prototype. If the actual rubric requires AWS account creation, flag the mismatch immediately and continue delivering the local scope.

Use Windows PowerShell and Python 3.13. Run commands separately so failures are visible. Inspect the supplied folder for the referenced lz-agent source and existing tests. If found, run its baseline tests, preserve existing behavior, and reuse its contracts and deterministic stages. Record any baseline failures. If absent, create a small Python project in the working folder. Time-box discovery and dependency troubleshooting to 30 minutes combined. Preserve unrelated files and keep sample data fictional.

## Corrections to the original plan

| Original commitment | Two-day replacement and acceptance evidence |
|---|---|
| Five hosted agents, memory, MCP services, model routing | One local process with explicit intake, design, allocation, rendering, and audit stages. Show the stage results in the browser. For new code use a documented template-based intake for the demo vocabulary. Identify the active intake mode in the UI. |
| General natural-language requirements and AWS Transform discovery | Support a Finance dev/prod scenario and editable structured inputs. Import a documented CSV of occupied CIDRs. Ask for missing required fields and reject unsupported or ambiguous requests with an actionable message. |
| Control Tower bootstrap, AFT vending, live network and policy deployment | Emit a workload-account request example per environment and machine-readable design, network, and policy selections. Use one documented AFT module contract and list required substitutions. Represent Control Tower shared accounts as existing foundation dependencies. Label outputs as proposed. |
| PR publisher, cloud CI, architect approval and apply | Produce a local review bundle with rationale, change summary, findings, and reviewer checklist. Show blocked versus ready for review. Any local review acknowledgement is a demo event. |
| Production KPIs, compliance coverage and full pilot | Replace with the observable acceptance tests below. List live publishing, AWS Transform, Bedrock/AgentCore, AFT deployment, compliance assessment, pilot and operational handover as outstanding in the submission. |

## One workflow to implement

1. Serve a local browser page on loopback. Use the Python standard library for a new implementation (HTTP server, HTML forms, csv, ipaddress, json, unittest). Avoid introducing a frontend build or cloud prerequisite. Reuse an existing working UI or validated parser if available.
2. Provide a prefilled request: “Create Finance dev and prod accounts in ap-south-1.” Leave the VPC supernet blank on first submission. Prompt for the missing value, retaining the other inputs. Expose editable BU, environments, region and supernet fields. State that region selection represents design intent.
3. Provide fixture inputs: supernet 10.42.0.0/16, occupied range 10.42.0.0/24, requested size /24 per environment. Allocate first-fit in a stable documented order (dev then prod for this fixture). Expected VPCs are 10.42.1.0/24 and 10.42.2.0/24. Include the allocation reason and input inventory in the review evidence. Put dev and prod workload accounts in appropriate Finance OUs and produce one request per unique account with clearly marked example email and SSO values.
4. Select governance controls from a short curated catalog. Distinguish selected controls from controls whose enforcement was tested. Validate CIDR syntax and containment, duplicate account identities, mutually overlapping allocations and collisions with inventory. Have the audit stage check the proposed output independently of the allocator. For invalid inventory or insufficient space, identify the input or allocation needing correction and block publication of the ready bundle.
5. Write each attempt to its own generated run directory. Store final status, input summary, stages and timestamps. Successful attempts include normalized requirements, design, network allocations, account request examples, audit results and REVIEW.md. Keep deterministic proposal files separate from timestamps and run IDs. Display links to the current run's own files. Use controlled filenames, escape displayed input, and confine file access to generated artifacts.

## Time budget and cut points

| Time | Build and verify | Exit evidence |
|---|---|---|
| Day 1, hours 0–2 | Inspect source, choose reuse or new implementation, create fixture and CLI entry point. | A clean invocation parses the fixture and reports a missing supernet. |
| Day 1, hours 2–6 | Implement design, allocation, renderer, independent audit and outputs. | Successful Finance bundle plus a blocked exhausted-pool run. |
| Day 1, hours 6–8 | Wire a minimal browser form to the same pipeline. | Demonstrate clarification and successful output in a browser. Fix this path before expanding scope. |
| Day 2, hours 0–3 | Finish negative cases, reproducibility checks and review evidence. | Automated suite passes, with results saved. |
| Day 2, hours 3–5 | Rehearse the demo and document installation, scope and limitations. | Another operator can follow the README and reproduce both outcomes. |
| Day 2, hours 5–8 | Freeze features, fix defects, package and repeat from a freshly extracted copy. | Submission ZIP, test log, sample evidence and verified demo command. |

Protect the final three hours. If behind, cut layout polish, extra scenarios, diagrams and optional integrations. Keep the browser path, independent audit, blocked example and clean-extraction test. Keep cloud connectors and credentials off the delivery path.

## Required operator interface

Provide these entry points at the root of the delivered project, using thin wrappers if the repository already has equivalent commands. The examples run from the extracted project folder in PowerShell.

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
python demo.py --example finance --out build
python demo.py --serve --host 127.0.0.1 --port 8765
```

Open http://127.0.0.1:8765 in a browser. The test command must discover and execute the new acceptance tests. If reusing a project that also needs pytest, document installation and run its existing suite separately. Include exact setup steps for any dependency. Support an alternate port with the same flag. Document Ctrl+C to stop.

## Acceptance and submission

- **Clarification:** Missing supernet produces a specific question and no ready bundle. Supplying it resumes the scenario with prior answers intact.
- **Successful proposal:** The sample yields exactly two unique workload requests and the two expected CIDRs. REVIEW.md reports the occupied range, the selected controls, and outstanding deployment prerequisites.
- **Failure handling:** A /24 supernet fully consumed by inventory, malformed CIDR input, and duplicate account identities each produce a specific validation failure. An independent audit test supplies a deliberately overlapping design directly to the auditor and verifies rejection.
- **Reproducibility:** Generate the same normalized input twice into separate directories and compare proposal file bytes. Compare only the documented deterministic files. Verify a failed attempt cannot display an earlier successful bundle as its own.
- **Browser rehearsal:** Exercise the clarification, success and blocked paths. Capture the visible result when possible. Record precisely which steps were manually observed and which were checked by HTTP or automated tests.
- **Submission:** Package source, fixtures, tests, README, a three-minute DEMO.md script, one successful and one blocked sample run, and an acceptance report mapping the above checks to commands, observed results and evidence paths. Exclude virtual environments, credentials, caches, and unrelated workspace files. Extract the ZIP into a clean directory, rerun the documented commands, and record the result. Report the ZIP path, startup command, test count, and outstanding limitations. External submission is a separate owner action.

## Three-minute demonstration

Start with the Finance request. Show the missing-supernet question, supply the fixture value, and open the resulting review. Point to the skipped occupied range, both proposed accounts, and the review checklist. Repeat with the fully occupied /24 and show the blocked reason. Close by opening the saved acceptance report and identifying the first live integration still required for a sandbox deployment.