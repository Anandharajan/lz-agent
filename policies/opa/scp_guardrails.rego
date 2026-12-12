package lz.scp

import rego.v1

# Independent CI-side re-check of guardrail attachment (input: scp/attachments.auto.tfvars.json).
mandatory_root := {"DenyLeaveOrganization", "ProtectSecurityBaseline"}

deny contains msg if {
	some policy in mandatory_root
	not "Root" in object.get(input.scp_attachments, policy, [])
	msg := sprintf("mandatory SCP %s must be attached at Root", [policy])
}

deny contains msg if {
	not "Workloads" in object.get(input.scp_attachments, "RegionRestriction", [])
	msg := "RegionRestriction must cover the Workloads OU"
}

# AWS Organizations quota: at most 5 SCPs per target, FullAWSAccess included.
deny contains msg if {
	some target in {t | some p, ts in input.scp_attachments; some t in ts}
	n := count({p | some p, ts in input.scp_attachments; target in ts})
	n + 1 > 5
	msg := sprintf("target %s would exceed the 5-SCP quota (%d)", [target, n + 1])
}
