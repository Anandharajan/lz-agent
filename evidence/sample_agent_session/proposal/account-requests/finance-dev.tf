# PROPOSED account request - EXAMPLE VALUES, NOT DEPLOYABLE AS-IS.
# Substitute e-mails, SSO user and OU id first: see ../AFT_MODULE_CONTRACT.md

module "finance_dev" {
  source = "./modules/aft-account-request"

  control_tower_parameters = {
    AccountEmail              = "aws+finance-dev@example.com"
    AccountName               = "finance-dev"
    ManagedOrganizationalUnit = "Finance-NonProd"
    SSOUserEmail              = "finance-owner@example.com"
    SSOUserFirstName          = "Platform"
    SSOUserLastName           = "Owner"
  }

  account_tags = {
    CostCenter         = "finance"
    DataClassification = "internal"
    Environment        = "dev"
    ManagedBy          = "lz-agent"
    Owner              = "finance-owner@example.com"
  }

  change_management_parameters = {
    change_reason       = "Create Finance dev and prod accounts in ap-south-1."
    change_requested_by = "demo-operator"
  }

  custom_fields = {
    business_unit = "finance"
    environment   = "dev"
    vpc_cidr      = "10.42.1.0/24"
  }

  account_customizations_name = "workload-baseline"
}
