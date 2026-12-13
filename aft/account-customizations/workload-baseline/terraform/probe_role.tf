# Role used ONLY by LZ-Agent's post-deployment enforcement probes.
#
# The identity policy deliberately ALLOWS the probed actions, so that when a probe is refused the
# refusal can only come from a Service Control Policy - which is exactly what the probe proves.
# The probes always use DryRun=True (EC2) or target a trail name that does not exist (CloudTrail),
# so no resources are created or changed. The role is NOT exempt from SCPs (it is not the
# AWSControlTowerExecution break-glass role).

data "aws_iam_policy_document" "probe_assume" {
  count = var.probe_trusted_account_id == "" ? 0 : 1
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${var.probe_trusted_account_id}:root"]
    }
    condition {
      test     = "StringEquals"
      variable = "sts:ExternalId"
      values   = ["lz-agent-enforcement-probe"]
    }
  }
}

resource "aws_iam_role" "probe" {
  count                = var.probe_trusted_account_id == "" ? 0 : 1
  name                 = "lz-agent-enforcement-probe"
  assume_role_policy   = data.aws_iam_policy_document.probe_assume[0].json
  max_session_duration = 3600
  tags                 = merge(local.tags, { Purpose = "scp-enforcement-probes" })
}

data "aws_iam_policy_document" "probe_actions" {
  statement {
    sid = "Ec2DryRunProbes"
    actions = [
      "ec2:DescribeAvailabilityZones",
      "ec2:CreateInternetGateway",
      "ec2:RunInstances",
    ]
    resources = ["*"]
  }
  statement {
    sid       = "FindProbeSubnet"
    actions   = ["ec2:DescribeSubnets"]
    resources = ["*"]
  }
  statement {
    sid       = "ReadPublicAmiParameter"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:*::parameter/aws/service/ami-amazon-linux-latest/*"]
  }
  statement {
    sid       = "CloudTrailProbeOnNonExistentTrailOnly"
    actions   = ["cloudtrail:StopLogging"]
    resources = ["arn:aws:cloudtrail:*:${data.aws_caller_identity.current.account_id}:trail/lz-agent-probe-nonexistent"]
  }
}

resource "aws_iam_role_policy" "probe" {
  count  = var.probe_trusted_account_id == "" ? 0 : 1
  name   = "enforcement-probe-actions"
  role   = aws_iam_role.probe[0].id
  policy = data.aws_iam_policy_document.probe_actions.json
}

# Read-only role for post-deployment verification and the Prowler compliance scan.
# AWS managed SecurityAudit + ViewOnlyAccess are the policies Prowler documents for scanning.

resource "aws_iam_role" "verifier" {
  count                = var.probe_trusted_account_id == "" ? 0 : 1
  name                 = "lz-agent-verifier"
  assume_role_policy   = data.aws_iam_policy_document.verifier_assume[0].json
  max_session_duration = 3600
  tags                 = merge(local.tags, { Purpose = "post-deployment-verification" })
}

data "aws_iam_policy_document" "verifier_assume" {
  count = var.probe_trusted_account_id == "" ? 0 : 1
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${var.probe_trusted_account_id}:root"]
    }
    condition {
      test     = "StringEquals"
      variable = "sts:ExternalId"
      values   = ["lz-agent-verifier"]
    }
  }
}

resource "aws_iam_role_policy_attachment" "verifier_security_audit" {
  count      = var.probe_trusted_account_id == "" ? 0 : 1
  role       = aws_iam_role.verifier[0].name
  policy_arn = "arn:aws:iam::aws:policy/SecurityAudit"
}

resource "aws_iam_role_policy_attachment" "verifier_view_only" {
  count      = var.probe_trusted_account_id == "" ? 0 : 1
  role       = aws_iam_role.verifier[0].name
  policy_arn = "arn:aws:iam::aws:policy/job-function/ViewOnlyAccess"
}
