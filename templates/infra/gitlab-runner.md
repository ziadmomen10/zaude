# GitLab Runner CT (CT 220): notes

Sample notes for docs/20 section 8. Replace every `<PLACEHOLDER>`.

## Why a separate CT (or VM)

CI builds arbitrary branches, including agent-written ones. The runner never shares a CT
with GitLab or Claude. At the dream tier, make it a VM (`qm create`), so untrusted builds
get their own kernel.

## CT settings

- Unprivileged, `--features nesting=1,keyctl=1` (needed for Docker inside an unprivileged CT).
- Dev bridge only (`vmbr2`, e.g. `10.10.20.30`). Outbound only through the egress proxy.
- Firewall: out to `gitlab:443`, `openbao:8200`, `egress:3128`; nothing inbound except from the VPN for admin SSH.

## Install and register

1. Install Docker Engine and `gitlab-runner` from their official repositories.
2. In GitLab, create the runner in the UI (Admin, group or project > CI/CD > Runners > New runner).
   Pick tags (e.g. `docker`, `trusted`) and tick **Protected** for runners that may receive secrets.
   GitLab shows a runner authentication token (`glrt-...`) once.
3. Register non-interactively:

   ```bash
   gitlab-runner register --non-interactive \
     --url "<GITLAB_URL>" \
     --token "<RUNNER_AUTH_TOKEN>" \
     --executor docker \
     --docker-image "<DEFAULT_IMAGE>"
   ```

   Tags, protection and run-untagged are set in the GitLab UI in this flow, not on the command line.

4. In `/etc/gitlab-runner/config.toml`, keep `privileged = false` for the Docker executor
   unless a job truly needs Docker-in-Docker; put such jobs on a separate runner.
5. Set `HTTPS_PROXY`/`HTTP_PROXY`/`NO_PROXY` for the runner service and for job containers
   (`environment = [...]` in `config.toml`) so jobs reach registries only through the egress proxy.

## Secrets in jobs

Jobs get secrets from OpenBao with GitLab CI ID tokens and the JWT auth method
(`openbao/approle-setup.sh` step 5, policy `openbao/policies/gitlab-ci.hcl`). The OpenBao
role binds `project_path` and `ref_protected=true`, so jobs on unprotected branches get nothing.
No secret is stored as a CI/CD variable.

## Upkeep

- Patch the CT with the rest (docs/20 section 11). Prune images weekly (`docker system prune` with a filter).
- Rotate the runner token if the CT is rebuilt; old runners are removed in the GitLab UI.
