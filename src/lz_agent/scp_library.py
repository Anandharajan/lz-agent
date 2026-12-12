"""Curated, version-controlled SCP library.

The Architect agent *selects and parameterises* policies from this library; it
never writes IAM policy JSON from scratch. Reviewed policy text is the trust
anchor; the model only decides which policies apply and where.
"""

from __future__ import annotations

from typing import Any

# Global services that must stay callable when a region-restriction SCP is applied.
_GLOBAL_SERVICE_ACTIONS = [
    "a4b:*", "acm:*", "aws-marketplace-management:*", "aws-marketplace:*", "aws-portal:*",
    "budgets:*", "ce:*", "chime:*", "cloudfront:*", "config:*", "cur:*", "directconnect:*",
    "ec2:DescribeRegions", "ec2:DescribeTransitGateways", "ec2:DescribeVpnGateways",
    "fms:*", "globalaccelerator:*", "health:*", "iam:*", "importexport:*", "kms:*",
    "mobileanalytics:*", "networkmanager:*", "organizations:*", "pricing:*", "route53:*",
    "route53domains:*", "route53-recovery-cluster:*", "route53-recovery-control-config:*",
    "route53-recovery-readiness:*", "s3:GetAccountPublic*", "s3:ListAllMyBuckets",
    "s3:ListMultiRegionAccessPoints", "s3:PutAccountPublic*", "shield:*", "sts:*",
    "support:*", "trustedadvisor:*", "waf-regional:*", "waf:*", "wafv2:*", "wellarchitected:*",
]

_BREAK_GLASS = "arn:aws:iam::*:role/AWSControlTowerExecution"

MANDATORY_ROOT_POLICIES = ("DenyLeaveOrganization", "ProtectSecurityBaseline")


def _doc(*statements: dict[str, Any]) -> dict[str, Any]:
    return {"Version": "2012-10-17", "Statement": list(statements)}


def deny_leave_organization() -> dict[str, Any]:
    return _doc({"Sid": "DenyLeaveOrg", "Effect": "Deny", "Action": "organizations:LeaveOrganization", "Resource": "*"})


def protect_security_baseline() -> dict[str, Any]:
    return _doc(
        {
            "Sid": "ProtectLoggingAndDetection",
            "Effect": "Deny",
            "Action": [
                "cloudtrail:DeleteTrail", "cloudtrail:StopLogging", "cloudtrail:UpdateTrail",
                "config:DeleteConfigurationRecorder", "config:StopConfigurationRecorder",
                "guardduty:DeleteDetector", "guardduty:DisassociateFromMasterAccount",
                "securityhub:DisableSecurityHub", "access-analyzer:DeleteAnalyzer",
            ],
            "Resource": "*",
            "Condition": {"ArnNotLike": {"aws:PrincipalARN": _BREAK_GLASS}},
        },
        {
            "Sid": "DenyRootUser",
            "Effect": "Deny",
            "Action": "*",
            "Resource": "*",
            "Condition": {"StringLike": {"aws:PrincipalArn": "arn:aws:iam::*:root"}},
        },
    )


def region_restriction(allowed_regions: list[str]) -> dict[str, Any]:
    return _doc(
        {
            "Sid": "DenyOutsideGovernedRegions",
            "Effect": "Deny",
            "NotAction": _GLOBAL_SERVICE_ACTIONS,
            "Resource": "*",
            "Condition": {
                "StringNotEquals": {"aws:RequestedRegion": sorted(allowed_regions)},
                "ArnNotLike": {"aws:PrincipalARN": _BREAK_GLASS},
            },
        }
    )


def workload_hardening() -> dict[str, Any]:
    return _doc(
        {
            "Sid": "RequireIMDSv2",
            "Effect": "Deny",
            "Action": "ec2:RunInstances",
            "Resource": "arn:aws:ec2:*:*:instance/*",
            "Condition": {"StringNotEquals": {"ec2:MetadataHttpTokens": "required"}},
        },
        {
            "Sid": "DenyNetworkTopologyChanges",
            "Effect": "Deny",
            "Action": [
                "ec2:CreateInternetGateway", "ec2:AttachInternetGateway",
                "ec2:CreateVpcPeeringConnection", "ec2:AcceptVpcPeeringConnection",
            ],
            "Resource": "*",
            "Condition": {"ArnNotLike": {"aws:PrincipalARN": _BREAK_GLASS}},
        },
    )


def pci_controls() -> dict[str, Any]:
    return _doc(
        {
            "Sid": "DenyUnencryptedEBS",
            "Effect": "Deny",
            "Action": "ec2:CreateVolume",
            "Resource": "*",
            "Condition": {"Bool": {"ec2:Encrypted": "false"}},
        },
        {
            "Sid": "DenyS3PublicAccessChanges",
            "Effect": "Deny",
            "Action": ["s3:PutBucketPublicAccessBlock", "s3:DeletePublicAccessBlock"],
            "Resource": "*",
            "Condition": {"ArnNotLike": {"aws:PrincipalARN": _BREAK_GLASS}},
        },
    )


LIBRARY = {
    "DenyLeaveOrganization": deny_leave_organization,
    "ProtectSecurityBaseline": protect_security_baseline,
    "WorkloadHardening": workload_hardening,
    "PciControls": pci_controls,
}
