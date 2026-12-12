# AFT module contract used by the account-request examples (PROPOSED)

Module: `aft-account-request` in the AFT *account request* repository
(github.com/aws-ia/terraform-aws-control_tower_account_factory, examples/account-request).

| Input | Value in these examples | Required substitution before use |
|---|---|---|
| `control_tower_parameters.AccountEmail` | `aws+<bu>-<env>@example.com` | Real, unique root mailbox per account |
| `control_tower_parameters.AccountName` | `<bu>-<env>` | Confirm naming standard |
| `control_tower_parameters.ManagedOrganizationalUnit` | `Finance-Prod` | Nested OU form `Finance-Prod (ou-xxxx-xxxxxxxx)`, real OU id |
| `control_tower_parameters.SSOUserEmail` | `<bu>-owner@example.com` | Real IAM Identity Center user |
| `control_tower_parameters.SSOUserFirstName` / `SSOUserLastName` | `Platform` / `Owner` | Real user names |
| `account_tags` | CostCenter, DataClassification, Environment, ManagedBy, Owner | Confirm tag values with FinOps |
| `change_management_parameters` | requester + request text | Ticket reference |
| `custom_fields.vpc_cidr` | allocated CIDR | Consumed by your account-customization Terraform (not by AFT itself) |
| `account_customizations_name` | `workload-baseline` | Name of an existing folder in the AFT account-customizations repository |
| `source` | `./modules/aft-account-request` | Path used in your account-request repository |

Prerequisites outside this proposal: Control Tower landing zone, AFT management account and pipeline,
the proposed OUs created and registered with Control Tower, and the selected SCPs attached.
