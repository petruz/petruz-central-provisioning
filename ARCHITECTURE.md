# Architecture

Public monorepo that describes and deploys a homelab with **Ansible only**.
Everything is reproducible from this repo plus one private age key and the restic backups.

## Goals

1. **Simple**: one tool (Ansible), one OS (Debian 13), one container runtime (Docker Compose).
2. **Reproducible**: a lost VM is rebuilt with `make apply` + `restic restore` in minutes.
3. **Public-safe**: every secret is encrypted with SOPS + age; plaintext secrets never reach git.
4. **Incremental**: everything is validated on the `test` environment before `prod`.
5. **Low maintenance**: Renovate proposes version bumps; pre-commit keeps the repo clean.

## Non-goals

- Kubernetes / GitOps (dropped: no HA requirement, adds complexity on `local-path` storage).
- VM provisioning (OpenTofu/Terraform): optional later. VMs are created by hand on Proxmox.
- Managing Home Assistant OS internals (treated as an appliance).

## Topology

Two independent Proxmox hosts with local disks: `test` (development) and `prod` (live since 2026-12-19).
Both environments have the same layout; `test` uses smaller VMs. IPs are in `inventories/<env>/hosts.yml`.

| VM     | OS        | Role                         | Runtime                  |
|--------|-----------|------------------------------|--------------------------|
| `edge` | Debian 13 | Reverse proxy + auth         | Docker Compose: Caddy (Cloudflare Origin CA certificate), Authelia |
| `db`   | Debian 13 | Central PostgreSQL           | Native Debian package    |
| `apps` | Debian 13 | Applications                 | Docker Compose: Vaultwarden, Mealie, Grafana, Trilium |
| `haos` | HAOS      | Home Assistant               | Appliance (not managed by Ansible, backups exported) |

Traffic flow: Cloudflare proxy -> router port forward -> `edge` (Caddy + Authelia) -> services on `apps` / `haos`.
Applications connect to PostgreSQL on `db` (one database + one role per app), except Trilium, which only
supports SQLite (decision 36).
There is no Prometheus: Home Assistant stores its history (recorder) in the central PostgreSQL
and Grafana reads it directly with a read-only role (decisions 8 and 9).

## Networking

- Static IPs on the LAN. DNS resolvers are set by the `common` role in `/etc/resolv.conf`
  (`common_dns_servers`), because ifupdown ignores `dns-nameservers` without the `resolvconf` package.
- Cloudflare manages DNS and public TLS. Public hostnames are proxied (orange cloud) to the home public IP;
  the router forwards the HTTPS port to `edge`. Caddy on `edge` serves a **Cloudflare Origin CA certificate**
  (SOPS-encrypted private key) with Cloudflare SSL mode "Full (strict)". No DNS-01 plugin is needed,
  so the stock Caddy image is used.
- Public URLs are set once per environment in `homelab_public_urls` (`inventories/<env>/group_vars/all`):
  prod uses `auth.`, `vault.`, `ricette.`, `grafana.`, `trilium.` + `homelab_domain` on 443; test uses
  `auth-test.`, `vault-test.`, ... on port **8443** (a Cloudflare-proxied HTTPS port; the router forwards
  public 8443 to `test-edge:443`), so test never collides with prod.
- Caddy publishes only 443 (TCP, HTTP/1.1 and HTTP/2). The `forward` chain on `edge` accepts it from
  Cloudflare's IP ranges and the LAN only; published ports on `apps` accept only `edge`.
- Authelia: access is per group (decision 37). Mealie, Grafana, Trilium and Vaultwarden's `/admin` need two-factor
  login, except Mealie for family members (password only); the rest of Vaultwarden is
  open to Bitwarden clients (they cannot do forward auth). Authelia is also the OpenID Connect provider
  for Mealie, Grafana and Trilium, so its session logs you into all three (single sign-on). Vaultwarden keeps its own
  login: the master password decrypts the vault, SSO would not remove it.
- Mealie and Grafana reach Authelia's OIDC endpoints through its public URL, so SSO logins need the
  Internet and Cloudflare. Cloudflare's Browser Integrity Check rejects the `Python-urllib` user agent
  (error 1010); the apps' own HTTP clients are accepted.
- Internal IPs and hostnames may appear in clear text in the public repo.
- SSH key authentication only. The `bootstrap` role installs keys and disables password login.

## Tooling

| Concern        | Choice                                                         |
|----------------|----------------------------------------------------------------|
| Orchestration  | Ansible (pinned version), collections pinned in `requirements.yml` |
| Secrets        | SOPS + age, `community.sops` vars plugin, two recipients (daily key + offline recovery key) |
| Backups        | restic + rclone -> Google Drive, client-side encrypted         |
| Monitoring     | healthchecks.io (dead-man switch) -> Telegram                  |
| Updates        | Renovate (Docker images, Ansible collections, GitHub Actions)  |
| Quality        | pre-commit: ansible-lint, yamllint, gitleaks                   |
| Entry point    | `Makefile` (`make apply ENV=test`, `make check ENV=prod`, ...) |
| Tool versions  | `mise` pins python, sops, age, restic, gitleaks; `requirements.txt` pins ansible-core, ansible-lint, yamllint, pre-commit (in a mise-managed `.venv`) |
| Firewall       | nftables, one `inet homelab` table owned by the `common` role (default-drop inbound) |

## Repository layout (target)

```
.
├── CLAUDE.md  ARCHITECTURE.md  SECRETS.md  BACKUP.md  ROADMAP.md
├── Makefile  mise.toml  .sops.yaml  .pre-commit-config.yaml  renovate.json
├── scripts/check-sops-encrypted.py
├── ansible.cfg  requirements.yml  requirements.txt  .gitleaks.toml  .yamllint  .ansible-lint
├── inventories/
│   ├── test/{hosts.yml, group_vars/, host_vars/}
│   └── prod/{hosts.yml, group_vars/, host_vars/}
├── playbooks/{site.yml, bootstrap.yml, restore.yml}
├── roles/
│   ├── bootstrap/  common/  docker/  postgres/
│   ├── caddy/  authelia/  vaultwarden/  mealie/  grafana/  trilium/
│   └── backup/
└── docs/runbooks/
```

Secrets live in `*.sops.yml` files next to the variables that use them.

## Environments

`test` is the default for every command. `prod` requires an explicit `ENV=prod`,
a preceding `--check --diff` run, and human confirmation (see `CLAUDE.md`).
Since 2026-12-29 the `test` VMs are shut down: changes go to `prod` directly, with the same
confirmation; the `test` inventory is kept so the environment can be rebuilt.

## Backup & restore (summary, details in `BACKUP.md`)

- Included: PostgreSQL dumps (one per database, including the Home Assistant recorder), Vaultwarden
  data files, Mealie data, Grafana data, Trilium notes, Authelia and Caddy configuration/state.
- Home Assistant makes its own backups, to the Synology NAS and Google Drive on prod (decision 34).
- Target: restore of any single service in minutes; full rebuild = bootstrap + apply + restore.
- A restore test is scheduled periodically; backup failures and missed runs raise a Telegram alert.

## Decisions log

| # | Decision | Rationale |
|---|----------|-----------|
| 1 | Ansible only, no Flux/Kubernetes | Simplest tool; workload does not need orchestration |
| 2 | Docker Compose for apps and edge | Per-service restarts, Renovate-friendly, uniform |
| 3 | PostgreSQL native on a dedicated VM | Critical data, simple tuning and restore |
| 4 | Debian 13 only | One OS to maintain |
| 5 | SOPS + age with two recipients | Public repo; no lock-in on Bitwarden |
| 6 | restic + rclone on Google Drive | Incremental, dedup, encrypted before upload |
| 7 | healthchecks.io + Telegram | Detects backups that never ran |
| 8 | No Prometheus | Grafana is only used for Home Assistant statistics; one service less |
| 9 | HA recorder on central PostgreSQL, Grafana read-only role | Rich SQL history for Grafana; backed up with the other databases |
| 10 | Cloudflare Origin CA certificate on Caddy | Cloudflare already manages DNS and TLS; no plugin or ACME needed |
| 11 | nftables (not ufw), only the `inet homelab` table is managed | Debian default; replacing one table keeps Docker's rules intact |
| 12 | Bootstrap as `bootstrap_initial_user` (root or an existing sudo user), then an admin user with key-only SSH and NOPASSWD sudo; root SSH login disabled; local password kept | Works with either template; the password is only the Proxmox console fallback |
| 13 | unattended-upgrades: security origin only, no automatic reboot | Predictable changes; reboots are done by hand |
| 14 | SOPS encrypts every value (no `encrypted_regex`); a pre-commit hook rejects any plaintext value | A name-based regex silently left `postgres_password_<app>` & co. in clear text |
| 15 | `community.postgresql` collection for roles, databases and grants; `pg_hba.conf` is a template | Idempotent SQL objects; the full access list is reviewable in one file |
| 16 | `pg_hba`: one line per app (own database + role, from its client host), scram-sha-256; firewall opens 5432 to those hosts only | Least privilege; `hostssl` is a possible later hardening |
| 17 | Dumps belong to the `postgres` role (02:00, `pg_dump -Fc` + globals without passwords); `backup` only ships paths | A dump never depends on restic being configured; roles/passwords come from SOPS |
| 18 | restic and rclone as pinned upstream binaries with SHA-256 checksums in the role | Debian ships restic 0.18 / rclone 1.60; same restic version as the admin PC |
| 19 | `hc-run` wrapper (common role) pings healthchecks.io start/exit-code with the log tail; `healthchecks_required` is true in prod | One monitoring path for every job; missing URLs fail the run in prod |
| 20 | Own Google OAuth client (Desktop app, `drive.file`, consent screen in production); Ansible manages an rclone seed config and leaves the token-refreshed working copy alone | No shared rate limit, no 7-day token expiry, idempotent applies |
| 21 | Docker CE from download.docker.com, exact package versions pinned and held (`apt-mark hold`); json-file logs rotated at 10 MB x 3 | Debian's docker.io lags; holds stop `apt upgrade` from changing Docker behind Ansible's back. Renovate cannot track this apt repo: bump `docker_version` by hand |
| 22 | Published container ports filtered in a `forward` chain of `inet homelab`: new DNAT connections only from `common_published_ports_allowed_cidrs` | Docker's DNAT bypasses the input chain; a drop in our chain wins over Docker's accept and survives Docker restarts. Test: LAN in phase 3, edge only from phase 4 |
| 23 | One role per app, Compose file as a template with the image tag written literally; config and secrets in `/opt/<app>/app.env` (0600), data in `/srv/<app>/` | Renovate's docker-compose manager reads the tag directly; one place per app to look at |
| 24 | Grafana runs with `GF_PLUGINS_PREINSTALL_DISABLED`; `/srv/grafana/plugins` and Vaultwarden's `icon_cache` are not backed up | Grafana 13 pre-installs ~380 MB of unused app plugins; both directories are re-creatable |
| 25 | Public exposure through the Cloudflare proxy and a router port forward (no Tunnel); test uses `-test` hostnames on Cloudflare port 8443 | No extra component; Origin CA + Full (strict) already planned. Test runs beside the old prod stack on the same domain |
| 26 | Caddy and Authelia are separate Compose projects on a shared Docker network `edge`; only Caddy publishes a port (443) | Authelia is never reachable directly; one role per service |
| 27 | Caddy trusts `CF-Connecting-IP` only from Cloudflare's ranges (`cloudflare_ip_ranges`, also the edge firewall allow-list) | Real client IPs in Authelia's regulation and app logs, not spoofable from elsewhere |
| 28 | Authelia: file users rendered from SOPS (`authelia_users`, emails included), password reset off, filesystem notifier, PostgreSQL storage, default policy deny | No SMTP account; no personal data in clear text; users change only through git |
| 29 | `homelab_public_urls` is the single source for app base URLs, Caddy sites and Authelia rules; Caddy sends the public host:port as `X-Forwarded-Host` to Authelia | One place per environment; return URLs keep the non-standard test port |
| 30 | Authelia as OIDC provider for Mealie and Grafana (auto-redirect, implicit consent, PKCE); accounts linked by email; Authelia group `admins` maps to app admin. Forward auth stays in front | Real single sign-on without giving up the 2FA gate; local logins remain as fallback (`/login?direct=1`, `/login?disableAutoLogin=true`) |
| 31 | OIDC client secrets are written as `$plaintext$` in Authelia's config (root, 0600) | Ansible on the controller cannot render a stable PBKDF2 digest (no passlib); the same file already holds stronger secrets. Authelia logs a warning about it |
| 32 | The vaultwarden role deletes `/srv/vaultwarden/config.json` (settings saved in `/admin`) and recreates the container | That file overrides `app.env` and silently kept a stale `DOMAIN`; Ansible stays the only source of settings. `/admin` is used for users and invitations only |
| 33 | HA recorder on `db` with `purge_keep_days: 30`, `db_max_retries: 60`, `db_retry_wait: 10` | Detailed history for a month, hourly statistics forever. A `db` outage only leaves a gap in history; at HA startup the recorder waits up to 10 minutes for `db` instead of giving up after 30 s (tested, `docs/runbooks/home-assistant.md`) |
| 34 | Home Assistant keeps its built-in backups (daily, encrypted, 7 kept, Synology NAS + Google Drive on prod), monitored by an HA automation pinging healthchecks.io; not unified into restic | HAOS is an appliance without restic; its backups restore in one step from the onboarding screen. The recorder history is already in restic through the `db` dumps |
| 35 | Home Assistant is published by Caddy on `edge` (`ha.<domain>`, `ha-test.<domain>:8443` on test) without Authelia; HA trusts `edge` as a reverse proxy | The HA apps need HA's own login (no forward auth); one entry point and one certificate for every public service |
| 36 | Trilium Notes on `apps` with its own SQLite database, behind Authelia on every path; the nightly backup copies the database with `VACUUM INTO` and checks it before restic runs | Trilium does not support PostgreSQL. Restic reading a live SQLite file can store a corrupt copy. Browser use only: desktop sync would need paths without Authelia |
| 37 | Access per Authelia group (`authelia_app_access`): one list drives both the access rules and the OIDC client policies. `admins` opens everything; `mealie` and `grafana` open one app; Trilium and `/admin` are `admins` only. Mealie accepts a password alone for the group `mealie` | Family members see only their apps. Recipes are low risk and 2FA enrolment needs SSH access; admins always use 2FA. Trilium is single-user. Vaultwarden and Home Assistant keep their own accounts |
| 38 | Authelia passkey login on, with `experimental_enable_passkey_uv_two_factors` (passkey with user verification = two factors), discoverable credentials and user verification required; synced passkeys allowed, no attestation | Log in with Face ID from the iPhone (QR code on a computer), no password typed. iCloud passkeys are synced and unattested. The flag is experimental: an Authelia upgrade may require turning it off (passkey + password still works). iPhone browsers do not report `credProps`, so new passkeys are flagged discoverable by hand in the database (runbook) |
| 39 | `caddy_extra_sites` publishes web servers that live outside this repo (prod: `salento.<domain>` → `192.168.12.88:80`, nginx) through Caddy, without Authelia | One entry point and certificate for every public site; the host itself, its backups and updates are not managed here |

## Open questions

- A second backup copy (USB disk or NAS) for everything in restic, to follow a 3-2-1 strategy. Home
  Assistant's own backups already go to two places (decision 34).
