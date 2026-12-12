# Shadow test with a real organization (Step A, read-only)

**Goal:** show that the tool's proposal for a real organization matches what that organization's own experts
would design, **without changing anything in AWS**.
**Duration:** about 2 hours, including a 45-minute review meeting.
**People:** the organization's cloud admin (runs discovery), a network engineer and a cloud or security architect
(reviewers), and you (operator).

## 1. Prepare (organization's admin, 15 min)

1. Create an IAM role or Identity Center permission set that has **only**
   `docs/shadow_test_readonly_policy.json`. It allows Describe/List calls and nothing else.
2. Ask the network team for on-premises and partner ranges that are not visible in AWS. Put them in a CSV with
   the header `cidr,description` (for example `onprem.csv`).

## 2. Discover what is already in use (10 min)

```powershell
python -m pip install boto3
python scripts\discover_inventory.py --profile <readonly-profile> --extra-csv onprem.csv --out examples\real_inventory.csv
# From the management account, covering all member accounts:
python scripts\discover_inventory.py --profile <mgmt-readonly> --org-role OrganizationAccountAccessRole --extra-csv onprem.csv --out examples\real_inventory.csv
```

Check the printed counts (accounts, regions, ranges) and any `WARNING` lines. A warning means an account or
region was **not** covered and must be listed in the report.

## 3. Generate the proposal (5 min)

```powershell
python demo.py --serve --host 127.0.0.1 --port 8765
```

Paste `examples\real_inventory.csv` into the inventory box. Enter the organization's real request, business unit,
environments, region and the supernet the network team reserved for new workloads. Generate the proposal and keep
the run folder (`build\runs\<run-id>\`).

## 4. Expert review (45 min): fill this sheet

| # | Question for the reviewers | Expert's answer (what they would do) | Tool's proposal | Match? (Y / N / Partly) | Notes |
|---|---|---|---|---|---|
| 1 | Is the inventory complete? Any ranges in use that are missing? | | (inventory table in REVIEW.md) | | |
| 2 | Which ranges would you allocate to dev and prod? | | | | |
| 3 | Do the proposed ranges collide with anything the reviewers know about? | | | | |
| 4 | Which OU should each account go in? | | | | |
| 5 | Are account names and tags acceptable under your standards? | | | | |
| 6 | Are the selected controls (region restriction, workload hardening) appropriate? Anything missing or too strict? | | | | |
| 7 | Are the stated foundation dependencies true for your organization? | | | | |
| 8 | Would you approve this proposal as a PR, after the listed substitutions? | | | | |
| 9 | How long would you normally take to produce this proposal by hand? | | (tool: minutes) | | |

**Pass criteria (agree these before the meeting):** questions 2–4 match; no unknown collision found (question 3);
reviewers would approve after substitutions (question 8).

## 5. Record the result

Copy the run folder, the completed sheet, the discovery output (counts and warnings) and the reviewers' names and
date into `evidence/shadow_test/`. Report mismatches as defects or as missing organization standards (for
example a naming convention the tool doesn't know). Both outcomes are useful.

## Safety notes

- Discovery uses read-only calls only; the tests in `tests/test_discovery.py` confirm the script calls nothing else.
- The inventory reveals internal IP plans. Keep `real_inventory.csv` and run folders private: do not commit them or
  put them in the submission ZIP. The packaging script excludes `build/`; delete `examples\real_inventory.csv`
  before packaging.
