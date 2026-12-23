# OpenBao policy for GitLab CI jobs (runner CT 220), via the JWT auth method. SAMPLE.
# The JWT role binds this policy to a project path and to protected refs only,
# so a job on an unprotected branch never receives it. Tokens live 10-20 minutes.
#
# One policy per project keeps CI secrets apart. Replace <GROUP>/<PROJECT>.
path "kv/data/ci/<GROUP>/<PROJECT>/*" {
  capabilities = ["read"]
}
