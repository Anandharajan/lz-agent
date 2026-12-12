# REVIEW: proposed workload accounts for `finance`

**Status: READY FOR REVIEW (PROPOSED - nothing has been deployed)**  
**Requirement digest:** `96b6432a4b973444`  
**Intake mode:** agent (offline planner (deterministic policy, no LLM)); validated by the deterministic intake checks

## Change summary
- New OUs (under existing `Workloads`): Finance-NonProd, Finance-Prod
- New workload accounts: finance-dev, finance-prod
- New VPC allocations: 10.42.1.0/24, 10.42.2.0/24
- Policies selected: RegionRestriction, WorkloadHardening

## Inputs
- Request: Create Finance dev and prod accounts in ap-south-1.
- Business unit: `finance`; environments: dev, prod; region (design intent): `ap-south-1`
- VPC supernet: `10.42.0.0/16`; VPC size per environment: dev /24, prod /24

### Occupied-CIDR inventory
| Line | CIDR | Description | Relation |
|---|---|---|---|
| 2 | 10.42.0.0/24 | DC-Chennai core services (fictional) | occupied inside supernet (skipped) |

## Network allocation
Policy: first-fit, environments in order dev, test, staging, prod.

| VPC | Account | CIDR | Reason |
|---|---|---|---|
| finance-dev-vpc | finance-dev | 10.42.1.0/24 | First free /24 in 10.42.0.0/16 (order: dev, test, staging, prod). Skipped: 10.42.0.0/24 [inventory line 2: DC-Chennai core services (fictional)]. |
| finance-prod-vpc | finance-prod | 10.42.2.0/24 | First free /24 in 10.42.0.0/16 (order: dev, test, staging, prod). Skipped: 10.42.0.0/24 [inventory line 2: DC-Chennai core services (fictional)]; 10.42.1.0/24 [proposed finance-dev-vpc]. |

## Proposed accounts
| Account | OU | Root e-mail (EXAMPLE) | VPC | AFT request |
|---|---|---|---|---|
| finance-dev | Finance-NonProd | aws+finance-dev@example.com | 10.42.1.0/24 | account-requests/finance-dev.tf |
| finance-prod | Finance-Prod | aws+finance-prod@example.com | 10.42.2.0/24 | account-requests/finance-prod.tf |

## Foundation dependencies (not proposed here; must already exist)
- AWS Control Tower landing zone (service): assumed existing
- log-archive (Control Tower shared account): assumed existing
- audit (Control Tower shared account): assumed existing
- AFT management account + AFT pipeline (account): assumed existing
- Workloads (organizational unit): assumed existing (parent of proposed OUs)

## Governance controls
| ID | Control | Targets | Selected | Statically validated | Enforcement tested |
|---|---|---|---|---|---|
| FND-01 | DenyLeaveOrganization | Root | no (foundation) | no | no (requires a sandbox AWS organization) |
| FND-02 | ProtectSecurityBaseline | Root | no (foundation) | no | no (requires a sandbox AWS organization) |
| WL-01 | RegionRestriction | Finance-NonProd, Finance-Prod | yes | yes | no (requires a sandbox AWS organization) |
| WL-02 | WorkloadHardening | Finance-NonProd, Finance-Prod | yes | yes | no (requires a sandbox AWS organization) |

## Independent audit
| Check | Description | Result |
|---|---|---|
| AUD-01 | Supernet is a valid IPv4 network | PASS |
| AUD-02 | Every VPC CIDR is syntactically valid | PASS |
| AUD-03 | Every VPC lies inside the supernet | PASS |
| AUD-04 | Every VPC has the requested size | PASS |
| AUD-05 | No two proposed VPCs overlap | PASS |
| AUD-06 | No proposed VPC collides with the occupied-CIDR inventory | PASS |
| AUD-07 | Account names and e-mails are unique | PASS |
| AUD-08 | Each account is in a proposed business-unit OU under Workloads | PASS |
| AUD-09 | Each account has exactly one VPC | PASS |
| AUD-10 | Exactly one AFT request per account, matching its name | PASS |
| AUD-11 | Selected policies respect AWS Organizations size and per-target quotas | PASS |

## Assumptions
- Region is design intent for the proposal; nothing is deployed by this prototype.
- Account root and SSO e-mails use the reserved example domain example.com and must be substituted.
- Control Tower, its shared accounts and the Workloads OU are assumed to exist already (foundation dependencies).

## Outstanding deployment prerequisites
- Substitute example e-mails, SSO user and OU ids (see AFT_MODULE_CONTRACT.md).
- Create the proposed OUs and register them with Control Tower.
- Commit the account requests to the AFT account-request repository through the normal PR process.
- Attach the selected SCPs and confirm the foundation controls (FND-01, FND-02) are attached at Root.
- Test control enforcement in a sandbox organization; not done by this prototype.
- Live integrations not in this prototype: GitHub PR publishing, AWS Transform discovery, Bedrock/AgentCore hosting, AFT deployment.

## Reviewer checklist
- [ ] Business unit, environments and region match the request
- [ ] Occupied ranges in the inventory are complete and current
- [ ] Allocated CIDRs do not collide with networks outside this inventory
- [ ] OU placement (prod vs non-prod) is correct
- [ ] Selected controls are appropriate; foundation controls are confirmed in place
- [ ] Example values will be substituted before any AFT commit
