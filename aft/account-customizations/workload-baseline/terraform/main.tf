# LZ-Agent workload baseline (AFT account customization).
#
# AFT runs this in every account whose request sets account_customizations_name = "workload-baseline".
# It turns the CIDR that LZ-Agent allocated (custom field vpc_cidr) into a VPC with private and
# attachment subnets in two AZs, flow logs, an optional Transit Gateway attachment, and an optional
# narrowly scoped role used only by the post-deployment enforcement probes.
#
# Provider and backend come from AFT's aft-providers.jinja / backend.jinja templates
# (copy them from the AFT examples into this folder).

data "aws_ssm_parameter" "vpc_cidr" {
  name = var.vpc_cidr_parameter
}

data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_caller_identity" "current" {}

locals {
  vpc_cidr = nonsensitive(data.aws_ssm_parameter.vpc_cidr.value)
  azs      = slice(data.aws_availability_zones.available.names, 0, 2)
  # Four equal subnets: two private (workloads), two small-footprint attachment subnets (TGW).
  private_cidrs    = [for i in range(2) : cidrsubnet(local.vpc_cidr, 2, i)]
  attachment_cidrs = [for i in range(2) : cidrsubnet(local.vpc_cidr, 2, i + 2)]
  tags = {
    ManagedBy = "lz-agent"
    Baseline  = "workload-baseline"
  }
}

resource "aws_vpc" "workload" {
  cidr_block           = local.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = merge(local.tags, { Name = "workload" })
}

resource "aws_subnet" "private" {
  count             = 2
  vpc_id            = aws_vpc.workload.id
  cidr_block        = local.private_cidrs[count.index]
  availability_zone = local.azs[count.index]
  tags              = merge(local.tags, { Name = "private-${local.azs[count.index]}", Tier = "private" })
}

resource "aws_subnet" "attachment" {
  count             = 2
  vpc_id            = aws_vpc.workload.id
  cidr_block        = local.attachment_cidrs[count.index]
  availability_zone = local.azs[count.index]
  tags              = merge(local.tags, { Name = "attachment-${local.azs[count.index]}", Tier = "attachment" })
}

resource "aws_route_table" "private" {
  vpc_id = aws_vpc.workload.id
  tags   = merge(local.tags, { Name = "private" })
}

resource "aws_route_table_association" "private" {
  count          = 2
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private.id
}

# ---- Transit Gateway (hub-and-spoke) -------------------------------------------------------

resource "aws_ec2_transit_gateway_vpc_attachment" "hub" {
  count              = var.transit_gateway_id == "" ? 0 : 1
  transit_gateway_id = var.transit_gateway_id
  vpc_id             = aws_vpc.workload.id
  subnet_ids         = aws_subnet.attachment[*].id
  tags               = merge(local.tags, { Name = "hub-attachment" })
}

resource "aws_route" "default_via_hub" {
  count                  = var.transit_gateway_id == "" ? 0 : 1
  route_table_id         = aws_route_table.private.id
  destination_cidr_block = "0.0.0.0/0"
  transit_gateway_id     = var.transit_gateway_id
  depends_on             = [aws_ec2_transit_gateway_vpc_attachment.hub]
}

# ---- Flow logs ----------------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "flow_logs" {
  name              = "/lz-agent/vpc-flow-logs/${aws_vpc.workload.id}"
  retention_in_days = var.flow_log_retention_days
  tags              = local.tags
}

data "aws_iam_policy_document" "flow_logs_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["vpc-flow-logs.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "flow_logs" {
  name               = "lz-agent-vpc-flow-logs"
  assume_role_policy = data.aws_iam_policy_document.flow_logs_assume.json
  tags               = local.tags
}

data "aws_iam_policy_document" "flow_logs_write" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = ["${aws_cloudwatch_log_group.flow_logs.arn}:*"]
  }
}

resource "aws_iam_role_policy" "flow_logs" {
  name   = "write-flow-logs"
  role   = aws_iam_role.flow_logs.id
  policy = data.aws_iam_policy_document.flow_logs_write.json
}

resource "aws_flow_log" "workload" {
  vpc_id               = aws_vpc.workload.id
  traffic_type         = "ALL"
  log_destination_type = "cloud-watch-logs"
  log_destination      = aws_cloudwatch_log_group.flow_logs.arn
  iam_role_arn         = aws_iam_role.flow_logs.arn
  tags                 = local.tags
}
