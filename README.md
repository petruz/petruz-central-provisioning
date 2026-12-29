# petruz-central-provisioning

Ansible monorepo that builds and maintains a small homelab on Proxmox: a reverse proxy with
single sign-on, a central PostgreSQL server, a few self-hosted applications and Home Assistant.

Everything is reproducible from this repository, one private age key and the restic backups.
The repository is **public**: every secret is encrypted with SOPS + age before it is committed.

Every change is tested on a `test` Proxmox host first, then applied to `prod`.

## Status

**In production since 2026-12-19.** Both environments are live: `prod` runs every service below, `test` is
for trying changes first. Open items and ideas are in [ROADMAP.md](ROADMAP.md).

## Topology

| VM     | Role                          | Runtime                                        |
|--------|-------------------------------|------------------------------------------------|
| `edge` | Reverse proxy + auth          | Docker Compose: Caddy, Authelia                |
| `db`   | Central PostgreSQL            | Debian package                                 |
| `apps` | Applications                  | Docker Compose: Vaultwarden, Mealie, Grafana, Trilium |
| `haos` | Home Assistant                | Appliance, not managed by Ansible              |

Traffic flows Cloudflare → `edge` → `apps` / `haos`. Every application uses its own database and role on
`db` (Trilium: its own SQLite file). See [ARCHITECTURE.md](ARCHITECTURE.md) for the design and the decision log.

## Technologies

| Area          | Tool                                                                       |
|---------------|----------------------------------------------------------------------------|
| Configuration | Ansible (`ansible-core`), collections pinned in `requirements.yml`         |
| OS            | Debian 13 only                                                             |
| Secrets       | SOPS + age (two recipients: daily key and offline recovery key), `community.sops` vars plugin |
| Database      | PostgreSQL 17 (Debian package), `community.postgresql`                     |
| Containers    | Docker CE + Compose plugin (official repo, pinned and held), `community.docker` |
| Firewall      | nftables, one `inet homelab` table, inbound traffic dropped by default     |
| Backups       | restic + rclone to Google Drive, scheduled with systemd timers             |
| Monitoring    | healthchecks.io (dead-man switch) with alerts to Telegram                  |
| Tool versions | `mise` (python, sops, age, restic, gitleaks) + `requirements.txt` (Ansible, linters) |
| Quality       | pre-commit: ansible-lint, yamllint, gitleaks, a check that every `*.sops.*` file is fully encrypted |
| Updates       | Renovate (collections, pre-commit hooks, pinned binaries, image tags in Compose templates) |
| Entry point   | `Makefile`                                                                 |

## Repository layout

```
Makefile, mise.toml, requirements.{txt,yml}   tooling and pinned versions
ansible.cfg, .sops.yaml                       Ansible and SOPS configuration
inventories/<env>/hosts.yml                   hosts per environment (test, prod)
inventories/<env>/group_vars/                 all environment-specific values (+ secrets.sops.yml)
playbooks/bootstrap.yml                       first run on a fresh VM
playbooks/site.yml                            everything else
playbooks/restore.yml                         restore one PostgreSQL database
roles/bootstrap, common, postgres, backup     base, database and backup roles
roles/docker, vaultwarden, mealie, grafana, trilium   applications VM
docs/runbooks/                                tested, copy-pasteable procedures
scripts/                                      pre-commit helpers
```

## Getting started

### 1. Controller tools

On the admin machine (macOS or Linux) you need `git`, `make`, [mise](https://mise.jdx.dev) and an SSH key.

```bash
git clone <this repo> && cd petruz-central-provisioning
make setup        # mise tools, Python venv (Ansible, linters), collections, pre-commit hooks
make lint         # must pass
```

If `mise install` fails while verifying signatures ("bad protocol version" from Sigstore), run it once with
`MISE_AQUA_COSIGN=false MISE_AQUA_GITHUB_ATTESTATIONS=false mise install`, then `make setup` again.

### 2. age keys and SOPS

1. Generate the daily key and the offline recovery key as described in [SECRETS.md](SECRETS.md).
   Private keys never go into the repository.
2. Put both **public** keys into `.sops.yaml`.
3. Each environment keeps its secrets in `inventories/<env>/group_vars/all/secrets.sops.yml`.
   Ansible decrypts them in memory at run time.

Set or change one value without writing plaintext to disk:

```bash
printf '"%s"' "$(openssl rand -hex 32)" \
  | mise exec -- sops set --value-stdin inventories/test/group_vars/all/secrets.sops.yml '["postgres_password_mealie"]'
```

For a new environment, `make secrets-init ENV=<env>` creates the file: it generates every random secret
straight into it (never shown) and writes `CHANGE_ME` for the ones you set yourself (`sops edit`).
`make check`/`make apply` refuse to run while a `CHANGE_ME` is left. Running it again only adds missing keys.

Use `sops edit <file>` to edit a file interactively. Every secret is listed (names only, never values)
in [SECRETS.md](SECRETS.md).

### 3. Describe the environment

Create the VMs on Proxmox by hand: Debian 13 with static IPs. Then fill in the inventory.

- `inventories/<env>/hosts.yml`: one host per group (`edge`, `db`, `apps`) with its `ansible_host`.
- `inventories/<env>/group_vars/all/main.yml`:

| Variable                   | Meaning                                                              |
|----------------------------|----------------------------------------------------------------------|
| `homelab_env`              | `test` or `prod`; used in paths such as the restic repository        |
| `bootstrap_initial_user`   | User the fresh VM accepts SSH logins for (`root` or an existing sudo user) |
| `bootstrap_admin_user`     | Admin account Ansible manages and connects as afterwards (key-only SSH, NOPASSWD sudo) |
| `bootstrap_admin_ssh_keys` | Public keys; this list **replaces** the admin's `authorized_keys`     |
| `common_timezone`          | Host time zone. Timers run on it, so healthchecks.io checks must use the same zone |
| `common_dns_servers`       | Resolvers written to `/etc/resolv.conf`                               |
| `common_domain`            | Local domain, used for the FQDN in `/etc/hosts`                       |
| `common_ssh_allowed_cidrs` | Networks allowed to reach SSH (the firewall refuses to apply if empty) |
| `backup_enabled`           | Deploy backup credentials and enable the restic timers                |
| `healthchecks_required`    | Fail the run if a job has no healthchecks.io URL (true in prod)       |

- `inventories/<env>/group_vars/db/main.yml`: the database list (see below).

Do not guess values: unknown ones stay `CHANGE_ME`, and the roles refuse to run with placeholders.

### 4. Bootstrap and configure the VMs

```bash
ssh <initial user>@<vm ip> true                 # accept the host key once (check it on the Proxmox console)
make bootstrap ENV=test LIMIT=test-db           # admin user, SSH keys, sudo, sshd hardening
make check ENV=test                              # dry run with diff
make apply ENV=test                              # everything in site.yml
make apply ENV=test                              # a second run must report changed=0
```

What the roles set up:

- **bootstrap**:
  - creates the admin user with key-only SSH and NOPASSWD sudo;
  - checks that the admin can log in and use sudo before it disables root and password SSH logins.
- **common** (every VM):
  - hostname and `/etc/hosts`, DNS, time zone, NTP, base packages and the QEMU guest agent;
  - unattended security updates, with no automatic reboot;
  - the nftables firewall;
  - the `hc-run` wrapper that reports every scheduled job to healthchecks.io.

Details and lock-out recovery: [docs/runbooks/bootstrap-host.md](docs/runbooks/bootstrap-host.md).

## Database VM (`db`)

The `postgres` role installs PostgreSQL 17 and tunes it to the VM's RAM. Each entry in
`postgres_databases` gets its own database, its own role and an access rule:

```yaml
postgres_databases:
  - name: mealie                       # database and role "mealie"
    clients: "{{ groups['apps'] }}"    # hosts allowed to connect (pg_hba + firewall)
```

- The password comes from SOPS: `postgres_password_<name>`.
- `pg_hba.conf` allows each role only into its own database, only from its client hosts, with `scram-sha-256`.
- The firewall opens port 5432 to those hosts only.
- `postgres_readonly_roles` adds read-only roles, for example `grafana_ha_ro` on the Home Assistant database.
  They can also read tables created later.
- **Dumps**: `postgres-dump.timer` runs every night at 02:00. It writes `pg_dump -Fc` for each database,
  plus the roles without passwords, to `/var/backups/postgres/`.

To add a database:

1. Add an entry to the list.
2. Set its password with `sops set`.
3. Run `make apply ENV=test`.

## Applications VM (`apps`)

The `docker` role installs Docker CE and the Compose plugin at the versions pinned in
`roles/docker/defaults/main.yml` and holds them, so `apt upgrade` never changes them. Container logs
rotate at 10 MB x 3. To upgrade Docker, change the versions (`apt-cache madison docker-ce` on the host),
apply on `test`, then on `prod`.

Each app is a Compose stack: `/opt/<app>/compose.yml` plus `/opt/<app>/app.env` (settings and secrets,
mode 0600), data in `/srv/<app>/`, database on `db` (Trilium: SQLite in `/srv/trilium/`). Image tags are written in the Compose templates,
where Renovate updates them.

| App         | Image                                  | Port | Public URL (prod; test adds `-test` and `:8443`) | Secrets in SOPS |
|-------------|----------------------------------------|------|------------------------------------------|-----------------|
| Vaultwarden | `vaultwarden/server`                   | 8080 | `https://vault.<homelab_domain>`         | `postgres_password_vaultwarden`, `vaultwarden_admin_token` (argon2 hash) |
| Mealie      | `ghcr.io/mealie-recipes/mealie`        | 9000 | `https://ricette.<homelab_domain>`       | `postgres_password_mealie` |
| Grafana     | `grafana/grafana`                      | 3000 | `https://grafana.<homelab_domain>`       | `postgres_password_grafana`, `grafana_admin_password`, `grafana_secret_key` |
| Trilium     | `triliumnext/trilium`                  | 8081 | `https://trilium.<homelab_domain>`      | `trilium_oidc_client_secret` |

Public URLs come from `homelab_public_urls` in `inventories/<env>/group_vars/all/main.yml`.

- **Firewall**: Docker publishes ports through NAT, which bypasses the input chain. A `forward` chain in
  the `inet homelab` table drops new connections to published ports unless they come from
  `common_published_ports_allowed_cidrs`: on `apps`, only the `edge` VM.
- **Accounts**: no open signups. Vaultwarden users are invited from `/admin`; settings saved there are
  discarded at the next apply (change them in the role). Mealie opens in Italian in a new browser
  (`caddy_mealie_locale`); each browser remembers the language chosen in Mealie. Mealie starts with a default
  admin (`changeme@example.com` / `MyPassword`): change it at first login.
- **Direct access** (bypassing `edge`, e.g. while debugging): use an SSH tunnel,
  `ssh -L 8080:localhost:8080 <admin>@<apps host>`, then open `http://localhost:8080`.
- **Manage a stack**: `cd /opt/<app> && sudo docker compose ps|logs|restart`.

### Add an application

`roles/trilium` (SQLite) and `roles/mealie` (PostgreSQL) are the examples to copy.

1. Role `roles/<app>`: pinned image, healthcheck, data in `/srv/<app>`, a free port on `apps`. Add it to
   `playbooks/site.yml` with its tag.
2. `inventories/<env>/group_vars/all/main.yml`: its URL in `homelab_public_urls`. An unused name under the
   domain already resolves through Cloudflare.
3. `roles/caddy/defaults/main.yml`: a site, with `forward_auth: all` unless the app has clients that
   cannot log in to Authelia. `roles/authelia/defaults/main.yml`: the groups in `authelia_app_access` and, for single sign-on,
   the OIDC client.
4. Database: an entry in `postgres_databases` (`group_vars/db`). With SQLite, use `backup_sqlite_databases`
   and exclude the live files (`group_vars/apps`).
5. `group_vars/apps`: add `/srv/<app>` to `backup_paths`.
6. New secrets: add them to `scripts/secrets-init.py`, run `make secrets-init ENV=<env>`, document them in
   `SECRETS.md`.
7. Update the app table above, `BACKUP.md` and a decision in `ARCHITECTURE.md`. Then test a restore.

## Edge VM (`edge`)

Two Compose stacks on a shared Docker network `edge`:

- **Caddy** (`/opt/caddy`) publishes only port 443. It serves the Cloudflare Origin CA certificate
  (`caddy_origin_cert`, `caddy_origin_key`) and proxies every `homelab_public_urls` entry to its app on
  `apps` (Home Assistant: to HAOS). `caddy_extra_sites` (per environment, `group_vars/edge`) proxies
  sites of LAN hosts outside this repo, without Authelia: on prod `salento.<domain>` to `192.168.12.88:80`.
  The firewall accepts 443 from Cloudflare's IP ranges and the LAN only.
- **Authelia** (`/opt/authelia`) has no published port. Caddy asks it (`forward_auth`) before Mealie,
  Grafana, Trilium and Vaultwarden's `/admin`; those need password + 2FA (Mealie: password only for the
  group `mealie`), or a passkey alone (Face ID, QR code on a computer). Each app is open only to its groups (`authelia_app_access`). The rest of Vaultwarden stays open for
  the Bitwarden apps. Users are in SOPS (`authelia_users`); 2FA devices are in the `authelia` database.
- **Single sign-on**: Authelia is also the OpenID Connect provider for Mealie and Grafana, so one Authelia
  login opens both. Accounts are matched by email; the Authelia group `admins` makes you admin in each
  app. Local logins as fallback: Mealie `/login?direct=1`, Grafana `/login?disableAutoLogin=true`.
  Trilium has one user: link it to Authelia once in Options > Password & Auth.

Setup and operations:
[docs/runbooks/cloudflare-edge.md](docs/runbooks/cloudflare-edge.md) (certificate, DNS, router, one time) and
[docs/runbooks/authelia-users.md](docs/runbooks/authelia-users.md) (family members, groups, 2FA enrolment and reset).

## Backups

The `backup` role installs pinned, checksum-verified restic and rclone binaries.

- **Repository**: one restic repository per host on Google Drive, at
  `rclone:gdrive:homelab/<env>/<host>`.
- **Schedule**, as systemd timers on the host clock:

| Job    | When              | What                                                       |
|--------|-------------------|------------------------------------------------------------|
| backup | daily 02:30       | snapshots the paths in `backup_paths` (on `db`, the dumps) |
| prune  | Sunday 03:30      | keeps 7 daily, 4 weekly and 6 monthly snapshots            |
| check  | Sunday 05:00      | checks the repository and reads 5% of the data             |

- **Monitoring**: every job pings healthchecks.io at start, on success and on failure. A missed run raises
  an alert too.
- **Admin command**: `sudo restic-db <command>` (and `restic-apps`, `restic-edge` on their hosts) runs
  restic with the right configuration, for example `sudo restic-db snapshots`.

### One-time setup (per environment)

1. **Google Drive (rclone)**:
   - In Google Cloud, enable the Drive API and create an OAuth client of type **Desktop app**.
   - Publish the consent screen to **In production**. It needs an app name, support email, home page and
     privacy policy URLs on an authorized domain. Don't upload a logo, or Google asks for verification.
   - Authorize rclone and store the config as a secret:

   ```bash
   mise exec rclone@1.76.0 -- rclone config create gdrive drive client_id=<id> client_secret=<secret> scope=drive.file
   python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))' < ~/.config/rclone/rclone.conf \
     | mise exec -- sops set --value-stdin inventories/<env>/group_vars/all/secrets.sops.yml '["rclone_gdrive_config"]'
   ```

   Afterwards delete `~/.config/rclone/rclone.conf` if you don't use rclone locally.
2. **restic password**: generate it and write a copy into the offline break-glass kit **first**. Then:

   ```bash
   read -rs P && printf '"%s"' "$P" \
     | mise exec -- sops set --value-stdin inventories/<env>/group_vars/all/secrets.sops.yml '["restic_password"]'; unset P
   ```

3. **healthchecks.io**:
   - Create one check per host and job: `postgres_dump` (on `db` only), `restic_backup`, `restic_prune`,
     `restic_check`.
   - Give each a cron schedule in the **host's time zone**, and connect Telegram.
   - Store the ping URLs in the `healthchecks_urls` secret:
     `{"<host>": {"postgres_dump": "https://hc-ping.com/<uuid>", ...}}`.
4. Set `backup_enabled: true` and `healthchecks_required: true`, then run `make apply ENV=<env>`.
   The repository is created on the first run.

More: [BACKUP.md](BACKUP.md).

## Restore a database

Restoring is **destructive**: it drops the current database and restores it from the latest dump.

```bash
make restore ENV=test SERVICE=mealie                 # from restic (Google Drive)
make restore ENV=test SERVICE=mealie SOURCE=local    # from the dump on the host
```

Prod also needs `CONFIRM=yes`. Stop the application first; full procedure in
[docs/runbooks/restore-database.md](docs/runbooks/restore-database.md).
To restore an app's database and its files together, follow
[docs/runbooks/restore-app.md](docs/runbooks/restore-app.md).
Every rehearsal is logged in [docs/runbooks/restore-tests.md](docs/runbooks/restore-tests.md).

## Everyday commands

```bash
make help                                   # list targets
make lint                                   # all pre-commit hooks
make syntax ENV=test                        # syntax check, no host contact
make check  ENV=test [TAGS=postgres] [LIMIT=db]
make apply  ENV=test [TAGS=postgres] [LIMIT=db]
make apply  ENV=prod CONFIRM=yes            # only after reviewing `make check ENV=prod`
make secrets-init ENV=prod                  # create/complete the secrets file (random values + CHANGE_ME)
EXTRA='-e var=value'                        # extra arguments for ansible-playbook
```

Rules:

- `test` is the default.
- `prod` changes are refused without `CONFIRM=yes`, and only after a reviewed `make check ENV=prod`.
- Commits must pass pre-commit, including gitleaks and the SOPS check.

## Documentation

| File                                   | Content                                         |
|----------------------------------------|-------------------------------------------------|
| [ARCHITECTURE.md](ARCHITECTURE.md)     | Design, topology, tooling, decision log         |
| [SECRETS.md](SECRETS.md)               | Keys, SOPS usage, secret inventory, break-glass kit |
| [BACKUP.md](BACKUP.md)                 | Backup scope, schedule, retention, restore      |
| [ROADMAP.md](ROADMAP.md)               | Phases and their "done when" criteria           |
| [CLAUDE.md](CLAUDE.md)                 | Rules for the AI assistant working in this repo |
| [docs/runbooks/](docs/runbooks/)       | Tested step-by-step procedures                  |
