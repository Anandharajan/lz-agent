# `workload-baseline` AFT account customization

Copy this folder into your **aft-account-customizations** repository. LZ-Agent's account requests set
`account_customizations_name = "workload-baseline"` (configurable in the organization profile) and pass the allocated
range as `custom_fields.vpc_cidr`.

| Creates | Notes |
|---|---|
| VPC from `vpc_cidr` | DNS support on; CIDR read from SSM `/aft/account-request/custom-fields/vpc_cidr` (where AFT stores custom fields) |
| 2 private + 2 attachment subnets across 2 AZs | four equal `cidrsubnet(…, 2, i)` blocks |
| Transit Gateway attachment + default route | only when `transit_gateway_id` is set (TGW shared through AWS RAM) |
| VPC flow logs to CloudWatch Logs | retention `flow_log_retention_days` |
| `lz-agent-enforcement-probe` role | only when `probe_trusted_account_id` is set; used by post-deployment SCP probes (DryRun / non-existent targets only) |

Before first use:
1. Copy `aft-providers.jinja` and `backend.jinja` from the AFT examples into `terraform/` (AFT renders them).
2. Set `transit_gateway_id` and `probe_trusted_account_id` (for example in a `terraform.tfvars` in this folder).

CI runs `terraform fmt -check` and `terraform validate` on this folder.
