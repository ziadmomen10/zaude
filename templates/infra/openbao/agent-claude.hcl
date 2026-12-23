# Bao Agent config for the Claude CT (CT 200). SAMPLE. docs/20 section 5.
# Run as its own system user (e.g. `openbao-agent`), not as the `claude` user:
#   bao agent -config=/etc/openbao-agent/agent.hcl
# /run/secrets must be a tmpfs. Rendered files are owned by `claude`, mode 0400.

# The server stanza keeps the name `vault` in OpenBao Agent for compatibility.
vault {
  address = "https://10.10.0.10:8200"
  ca_cert = "/etc/openbao-agent/ca.pem"
}

auto_auth {
  method {
    type = "approle"
    config = {
      role_id_file_path                   = "/etc/openbao-agent/role_id"
      # Delivered response-wrapped by the operator or Hermes; single use; deleted after reading.
      secret_id_file_path                 = "/etc/openbao-agent/secret_id"
      secret_id_response_wrapping_path    = "auth/approle/role/claude-ct/secret-id"
      remove_secret_id_file_after_reading = true
    }
  }

  sink {
    type = "file"
    config = {
      path = "/run/openbao-agent/token"
      mode = 0400
    }
  }
}

# Model API key: read by Claude Code's apiKeyHelper script (which just prints this file).
template {
  destination = "/run/secrets/model_api_key"
  perms       = "0400"
  contents    = "{{ with secret \"kv/data/claude/model\" }}{{ .Data.data.api_key }}{{ end }}"
}

# GitLab project access token (Developer role) for git over HTTPS via a credential helper.
template {
  destination = "/run/secrets/gitlab_token"
  perms       = "0400"
  contents    = "{{ with secret \"kv/data/claude/gitlab\" }}{{ .Data.data.token }}{{ end }}"
}

# Claude Code side (~/.claude/settings.json of the `claude` user), for reference:
#   "apiKeyHelper": "/usr/local/bin/model-key"     # script: cat /run/secrets/model_api_key
