# PROPOSED account request - EXAMPLE VALUES, NOT DEPLOYABLE AS-IS.
# Substitute e-mails, SSO user and OU id first: see ../AFT_MODULE_CONTRACT.md

module "finance_prod" {
  source = "./modules/aft-account-request"

  control_tower_parameters = {
    AccountEmail              = "aws+finance-prod@example.com"
    AccountName               = "finance-prod"
    ManagedOrganizationalUnit = "Finance-Prod"
    SSOUserEmail              = "finance-owner@example.com"
    SSOUserFirstName          = "Platform"
    SSOUserLastName           = "Owner"
  }

  account_tags = {
    CostCenter         = "finance"
    DataClassification = "confidential"
    Environment        = "prod"
    ManagedBy          = "lz-agent"
    Owner              = "finance-owner@example.com"
  }

  change_management_parameters = {
    change_reason       = "Create Finance dev and prod accounts in ap-south-1."
    change_requested_by = "demo-operator"
  }

  custom_fields = {
    business_unit = "finance"
    environment   = "prod"
    vpc_cidr      = "10.42.2.0/24"
  }

  account_customizations_name = "workload-baseline"
}
