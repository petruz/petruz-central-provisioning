# Roadmap

Rule for every phase: build and validate on `test`, then promote to `prod` with a `--check --diff` review.
A phase is done only when its acceptance criteria pass and the docs are updated.

## Phase 0: Prerequisites (human)

- [x] Create the public GitHub repository.
- [ ] Enable the Renovate app: `renovate.json` is ready, but no Renovate pull request or dashboard exists yet
      (checked 2026-12-20), so pinned versions are not being updated.
- [x] Generate the daily and recovery age keys.
- [ ] Break-glass kit complete and offline (`SECRETS.md`), including the prod `restic_password` and
      `haos_backup_encryption_key`.
- [x] Create healthchecks.io project and the Telegram integration.
- [x] Create the Google Cloud OAuth client (publish the app, see `BACKUP.md`) and the rclone remote.
- [x] Create a Debian 13 VM template on the `test` Proxmox (qemu-guest-agent, your SSH public key).
- [x] Decide IP plan, hostnames, domain; clone the VMs `test-db`, `test-apps`, `test-edge`.

**Done when**: three reachable Debian 13 VMs on `test`, keys generated, accounts ready.

## Phase 1: Foundation

- [x] Repo skeleton, `Makefile`, `mise.toml`, `ansible.cfg`, `requirements.yml`.
- [x] pre-commit: ansible-lint, yamllint, gitleaks. `.gitignore` for plaintext secrets.
- [x] `.sops.yaml`, community.sops vars plugin, first encrypted file; decryption verified.
      (Verified through Ansible on 2026-12-03 with a dummy value; daily + recovery recipients.)
- [x] `renovate.json` (Docker images, GitHub Actions, Ansible collections).
- [x] Inventories `test` and `prod` (prod only with placeholders at this stage).
- [x] Roles `bootstrap` (users, SSH keys, disable password login, sudo) and `common` (packages, time sync,
      unattended-upgrades, nftables base rules, hostname, DNS resolvers). Applied to `test` on 2026-12-03;
      second run of bootstrap and site: `changed=0` on all hosts.

**Done when**: `make lint`, `make apply ENV=test` pass twice with zero changes on the second run.

## Phase 2: Database VM (`db`)

- [x] Role `postgres`: Debian PostgreSQL, `listen_addresses`, `pg_hba.conf` limited to the app hosts,
      firewall allowing 5432 only from them, basic tuning for the VM size.
- [x] Databases and roles driven by a variable list (vaultwarden, mealie, authelia, grafana, homeassistant),
      passwords from SOPS; read-only role for Grafana on the HA database.
      (HAOS client for `homeassistant` added in phase 5.)
- [x] Role `backup` (restic + rclone + systemd timers + healthchecks pings), first applied to `db`.
      (Enabled on `test` 2026-12-03: backup, prune and check run green against Google Drive.)
- [x] Runbook: restore a database; **restore tested on `test`**.
      (Local dump and restic/Google Drive restores tested 2026-12-03, see `docs/runbooks/restore-tests.md`.)

**Done when**: a deliberately dropped database is restored from Google Drive and the healthchecks
dashboard shows green runs; a stopped timer triggers the Telegram alert.

Verified on `test`: `mealie` dropped and restored from Google Drive (2026-12-03); all checks green;
`restic-backup.timer` stopped on 2026-12-03, Telegram "restic_backup is DOWN" alert at 03:30 the next night
while the other checks stayed up (2026-12-04).

## Phase 3: Applications VM (`apps`)

- [x] Role `docker` (Docker CE from the official repo, Compose plugin, log rotation).
      (Docker 29.10.1 pinned and held; published ports filtered by the `forward` chain, LAN only on `test`.)
- [x] Roles `vaultwarden`, `mealie`, `grafana` as Compose stacks under `/opt/<service>/`, data in `/srv/<service>/`,
      all using PostgreSQL on `db`. Pinned image tags.
      (Applied to `test` on 2026-12-04; second run `changed=0`.)
- [x] Backup role extended to `apps`.
      (`restic-apps`, first snapshots 2026-12-04; Grafana plugins and Vaultwarden icon cache excluded.)
- [x] Restore test for file data and one app end to end.
      (Mealie database + `/srv/mealie` restored from Google Drive, 2026-12-04, `docs/runbooks/restore-app.md`.)

**Done when**: apps work on `test` over the LAN, survive `docker compose down/up`, and restore from backup.

Verified on `test` (2026-12-04): all three stacks healthy and reachable from the LAN (Vaultwarden through an
SSH tunnel, as the web vault needs HTTPS or localhost); `docker compose down/up` kept a Mealie recipe with
its image and Vaultwarden's RSA key; Mealie restored end to end from Google Drive.
Logins checked by hand (Vaultwarden `/admin` through the tunnel, Grafana admin, Mealie admin password
changed) on 2026-12-05.

## Phase 4: Edge VM (`edge`)

- [x] Role `caddy`: stock Caddy image, Cloudflare Origin CA certificate (key from SOPS), reverse proxy rules
      for the services, Cloudflare SSL mode Full (strict).
      (Caddy 2.11.9, only 443 published, open to Cloudflare ranges + LAN; test on `-test` names via port 8443.)
- [x] Role `authelia`: Compose stack, PostgreSQL storage, users file or hashes from SOPS, 2FA, access rules.
      (Authelia 4.39.28, users from SOPS, TOTP/WebAuthn, filesystem notifier, default policy deny.)
- [x] Forward-auth wiring between Caddy and Authelia; protect apps that need it.
      (Mealie, Grafana and Vaultwarden `/admin` need 2FA; plus OIDC single sign-on for Mealie and Grafana.)
- [x] Backup role extended to `edge`.
      (`restic-edge`, first snapshot 2026-12-11.)

**Done when**: a test hostname reaches each service through Caddy with Authelia login.

Verified on `test` (2026-12-11): every `-test` hostname answers through Cloudflare (Full strict) with the
Origin CA certificate; Mealie and Grafana open after one Authelia login with 2FA (SSO, existing accounts
linked by email, admin role from the `admins` group); Vaultwarden is reachable for clients, `/admin` is
behind Authelia; Authelia logs the real client IP. Published ports on `apps` accept only `edge`
(`test-db` -> `apps:8080/9000/3000` times out, 2026-12-05). `docs/runbooks/authelia-users.md`: 2FA
reset and re-enrolment rehearsed on `test` (2026-12-11). Second `apply` on `edge` and `apps`: `changed=0`.

## Phase 5: Home Assistant integration

- [x] HAOS VM on `test` (or a copy of the prod one): point the recorder at the PostgreSQL `homeassistant`
      database; set `purge_keep_days`.
- [x] Verify HA behavior when `db` is down; document it in a runbook.
- [x] Grafana datasource on the HA database with the read-only role; first dashboards (provisioned from files in git).
- [x] Decide whether to unify HA backups into restic or keep the current Google Drive mechanism:
      keep HA's built-in backups to Google Drive, monitored by healthchecks.io (decision 34).

**Done when**: Grafana shows historical HA data and the recorder database is part of the nightly backup.

## Phase 6: Production migration

Per service, one at a time, with a rollback plan:

- [x] Prepare prod inventory and secrets (separate from test); create the prod VMs.
      Done 2026-12-19: prod-edge/db/apps at 192.168.13.200-202, secrets via `make secrets-init`.
- [x] `db` first, then `apps`, then `edge`.
- [x] Migrate data from the current setup: dump the old PostgreSQL, export/copy Vaultwarden, Mealie and Grafana data.
      Vaultwarden: JSON export imported into a new account, item counts match. Mealie and Grafana start
      empty (nothing to keep).
      **Take a verified backup of the current Vaultwarden before touching anything.**
- [x] Switch DNS in Cloudflare service by service; keep the old services running until verified.
      Done in one step: the Fritz!Box port forward 443 now points to prod-edge (rollback: point it back).
      Home Assistant is published through edge too (decision 35).
- [x] Home Assistant recorder on `prod-db` (runbook section 2).
      Done 2026-12-20, after moving HA to a new VM at 192.168.13.203 (runbook section 1).
- [x] Home Assistant: Proxmox start order (db, apps, edge, HA) and HA's own backups (runbook section 5).
      Done 2026-12-20: to the Synology NAS and Google Drive, pings to healthchecks.io verified.
- [x] Trilium on `prod-apps` (decision 36): notes moved from the old cluster, backup and restore verified.
      Done 2026-12-20, deployed directly on prod.
- [x] Restore tests on prod from Google Drive: Vaultwarden and Trilium (`docs/runbooks/restore-tests.md`).
- [ ] Switch off the old cluster VM. Everything needed was moved (confirmed 2026-12-20). The old HA and old
      Caddy VMs are already off.
- [ ] Delete the old VMs after a stable week (from 2026-12-27), and remove the old proxy from HA's trusted
      proxies.

**Done when**: all services run from this repo on prod, backups are green, and the old stack is switched off.

## Phase 7: Later (optional)

- [ ] Provisioning of VMs with OpenTofu or Ansible (`community.general.proxmox_kvm`).
- [ ] Second backup copy (local disk or NAS) and Proxmox vzdump for VM-level restore.
- [ ] Extra monitoring (node metrics, disk space alerts) if actually needed.
- [ ] CI check on pull requests (lint + `--syntax-check`).
