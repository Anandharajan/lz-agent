variable "vpc_cidr_parameter" {
  description = "SSM parameter where AFT stores the account request's custom field vpc_cidr (written by LZ-Agent)."
  type        = string
  default     = "/aft/account-request/custom-fields/vpc_cidr"
}

variable "transit_gateway_id" {
  description = "Transit Gateway shared to the organization through AWS RAM. Empty string skips the attachment."
  type        = string
  default     = ""
}

variable "probe_trusted_account_id" {
  description = "Account (e.g. the security tooling / audit account) allowed to assume the enforcement-probe role. Empty string skips the role."
  type        = string
  default     = ""
}

variable "flow_log_retention_days" {
  description = "Retention for VPC flow logs in CloudWatch Logs."
  type        = number
  default     = 90
}
