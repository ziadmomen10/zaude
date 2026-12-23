#!/usr/bin/env bash
# OpenBao setup for the reference infrastructure (docs/20 section 7). SAMPLE.
# Run from an admin shell with BAO_ADDR set and an admin token from a human login.
# Never paste the outputs (role_id, secret_id, tokens) into chat, tickets or repos.
set -euo pipefail

# 0. Audit FIRST. OpenBao refuses to create audit devices through the API by default
#    (unsafe_allow_api_audit_creation = false), so declare one in the server config, e.g.:
#      audit "file" "to-file" {
#        options { file_path = "/var/log/openbao/audit.log" }
#      }
#    Restart the server, then confirm with: bao audit list

# 1. Engines: KV v2 for static secrets, SSH CA for short-lived SSH certificates.
bao secrets enable -path=kv -version=2 kv
bao secrets enable -path=ssh ssh
bao write ssh/config/ca generate_signing_key=true
bao write ssh/roles/ops key_type=ca allow_user_certificates=true \
  allowed_users=ops default_user=ops ttl=30m max_ttl=1h

# 2. Policies (files in ./policies).
for p in claude-ct hermes-ct monitor-ct; do
  bao policy write "$p" "policies/$p.hcl"
done

# 3. AppRole per CT: CIDR-bound, single-use secret_id, short token TTLs.
bao auth enable approle

bao write auth/approle/role/claude-ct \
  token_policies=claude-ct token_ttl=1h token_max_ttl=8h \
  token_bound_cidrs=10.10.20.10/32 secret_id_bound_cidrs=10.10.20.10/32 \
  secret_id_num_uses=1 secret_id_ttl=24h

bao write auth/approle/role/hermes-ct \
  token_policies=hermes-ct token_ttl=30m token_max_ttl=4h \
  token_bound_cidrs=10.10.0.20/32 secret_id_bound_cidrs=10.10.0.20/32 \
  secret_id_num_uses=1 secret_id_ttl=24h

bao write auth/approle/role/monitor-ct \
  token_policies=monitor-ct token_ttl=1h token_max_ttl=24h \
  token_bound_cidrs=10.10.0.30/32 secret_id_bound_cidrs=10.10.0.30/32 \
  secret_id_num_uses=1 secret_id_ttl=24h

# 4. Deliver credentials to a CT (example: claude-ct).
#    role_id is not secret on its own; install it as /etc/openbao-agent/role_id in the CT.
bao read -field=role_id auth/approle/role/claude-ct/role-id
#    secret_id is delivered WRAPPED: the CT's agent unwraps it once; a second unwrap fails,
#    which tells you it was intercepted. Write the wrapping token to /etc/openbao-agent/secret_id.
bao write -wrap-ttl=120s -f auth/approle/role/claude-ct/secret-id

# 5. GitLab CI via JWT (ID tokens). Replace <GITLAB_URL>, <GROUP>/<PROJECT>.
bao auth enable jwt
bao write auth/jwt/config \
  jwks_url="<GITLAB_URL>/oauth/discovery/keys" bound_issuer="<GITLAB_URL>"
bao policy write ci-<PROJECT> policies/gitlab-ci.hcl
bao write auth/jwt/role/ci-<PROJECT> - <<JSON
{
  "role_type": "jwt",
  "user_claim": "user_login",
  "bound_audiences": ["<OPENBAO_AUDIENCE>"],
  "bound_claims": { "project_path": "<GROUP>/<PROJECT>", "ref_protected": "true" },
  "token_policies": ["ci-<PROJECT>"],
  "token_ttl": "10m",
  "token_max_ttl": "20m"
}
JSON
# In .gitlab-ci.yml:
#   id_tokens:
#     OPENBAO_ID_TOKEN:
#       aud: <OPENBAO_AUDIENCE>

# 6. Seed secrets by hand, from a human shell (values never in this file):
#   bao kv put kv/claude/model api_key=-          (reads the value from stdin)
#   bao kv put kv/claude/gitlab token=-
#   bao kv put kv/hermes/proxmox token_id='hermes@pve!ops' secret=-
