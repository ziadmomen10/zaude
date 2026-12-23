# OpenBao policy for the Hermes ops-agent CT (CT 120). SAMPLE. docs/20 sections 6-7.

# Its own secrets: the scoped Proxmox API token, the chat bot token, its model API key.
path "kv/data/hermes/*" {
  capabilities = ["read"]
}

# Sign short-lived SSH certificates for the `ops` principal only (patching).
# The role `ops` in the SSH secrets engine sets allowed_users = "ops" and ttl = "30m".
path "ssh/sign/ops" {
  capabilities = ["update"]
}

# Trusted orchestrator: issue WRAPPED secret_ids for named CT roles, nothing else.
# Hermes cannot read the secrets those roles can read.
path "auth/approle/role/claude-ct/secret-id" {
  capabilities = ["update"]
  min_wrapping_ttl = "30s"
  max_wrapping_ttl = "300s"
}

path "auth/approle/role/monitor-ct/secret-id" {
  capabilities = ["update"]
  min_wrapping_ttl = "30s"
  max_wrapping_ttl = "300s"
}

# Read GitLab mirror inventory credentials (read_api only) for the weekly mirror report.
path "kv/data/hermes/gitlab-read" {
  capabilities = ["read"]
}

path "auth/token/lookup-self" {
  capabilities = ["read"]
}

path "auth/token/renew-self" {
  capabilities = ["update"]
}
