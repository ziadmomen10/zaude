# OpenBao policy for the monitoring CT (CT 130). SAMPLE.
# Holds the read-only PVEAuditor token for prometheus-pve-exporter and alert-channel tokens.
path "kv/data/monitor/*" {
  capabilities = ["read"]
}

path "auth/token/lookup-self" {
  capabilities = ["read"]
}

path "auth/token/renew-self" {
  capabilities = ["update"]
}
