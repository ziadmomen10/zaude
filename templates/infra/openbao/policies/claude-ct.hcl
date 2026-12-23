# OpenBao policy for the Claude CT (CT 200). SAMPLE. docs/20 section 7.
# Read-only, own paths only. No sys/, no policy or auth writes, no other CT's secrets.

# Model API key (read by Claude Code's apiKeyHelper) and the GitLab project access token.
path "kv/data/claude/*" {
  capabilities = ["read"]
}

path "kv/metadata/claude/*" {
  capabilities = ["list", "read"]
}

# Let the token look up and renew itself (Bao Agent does this).
path "auth/token/lookup-self" {
  capabilities = ["read"]
}

path "auth/token/renew-self" {
  capabilities = ["update"]
}
