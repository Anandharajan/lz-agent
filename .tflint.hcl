# tflint configuration for linting the GENERATED change set in CI.
#
# terraform_required_version is disabled on purpose: the generated files are account-request
# modules that are committed INTO the AFT account-request repository, whose own versions.tf
# pins the Terraform version. Adding a terraform {} block to every request file would conflict
# there. All other default rules stay enabled.
rule "terraform_required_version" {
  enabled = false
}
