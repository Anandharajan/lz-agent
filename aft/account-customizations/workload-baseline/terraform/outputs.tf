output "vpc_id" {
  value = aws_vpc.workload.id
}

output "vpc_cidr" {
  value = aws_vpc.workload.cidr_block
}

output "private_subnet_ids" {
  value = aws_subnet.private[*].id
}

output "probe_role_arn" {
  value = var.probe_trusted_account_id == "" ? "" : aws_iam_role.probe[0].arn
}

output "verifier_role_arn" {
  value = var.probe_trusted_account_id == "" ? "" : aws_iam_role.verifier[0].arn
}
