# petruz-central-provisioning

Ansible monorepo that builds and maintains a small homelab on Proxmox: a reverse proxy with
single sign-on, a central PostgreSQL server, a few self-hosted applications and Home Assistant.

Everything is reproducible from this repository, one private age key and the restic backups.
The repository is **public**: every secret is encrypted with SOPS + age before it is committed.

Every change is tested on a `test` Proxmox host first, then applied to `prod`.

## Status

| Phase | What                                                          | State                  |
|-------|---------------------------------------------------------------|------------------------|
| 1     | Foundation: tooling, SOPS, inventories, `bootstrap` + `common` | Done                   |
| 2     | Database VM: PostgreSQL, dumps, restic backups, restore       | Done on `test`         |
| 3–6   | Applications, edge (Caddy + Authelia), Home Assistant, prod   | Planned (`ROADMAP.md`) |

## Topology

| VM     | Role                          | Runtime                                        |
|--------|-------------------------------|------------------------------------------------|
| `edge` | Reverse proxy + auth          | Docker Compose: Caddy, Authelia (phase 4)      |
| `db`   | Central PostgreSQL            | Debian package (phase 2)                       |
| `apps` | Applications                  | Docker Compose: Vaultwarden, Mealie, Grafana (phase 3) |
| `haos` | Home Assistant                | Appliance, not managed by Ansible              |

Traffic flows Cloudflare → `edge` → `apps` / `haos`. Every application uses its own database and role on
`db`. See [ARCHITECTURE.md](ARCHITECTURE.md) for the design and the decision log.

## Technologies

| Area          | Tool                                                                       |
|---------------|----------------------------------------------------------------------------|
| Configuration | Ansible (`ansible-core`), collections pinned in `requirements.yml`         |
| OS            | Debian 13 only                                                             |
| Secrets       | SOPS + age (two recipients: daily key and offline recovery key), `community.sops` vars plugin |
| Database      | PostgreSQL 17 (Debian package), `community.postgresql`                     |
| Firewall      | nftables, one `inet homelab` table, inbound traffic dropped by default     |
| Backups       | restic + rclone to Google Drive, scheduled with systemd timers             |
| Monitoring    | healthchecks.io (dead-man switch) with alerts to Telegram                  |
| Tool versions | `mise` (python, sops, age, restic, gitleaks) + `requirements.txt` (Ansible, linters) |
| Quality       | pre-commit: ansible-lint, yamllint, gitleaks, a check that every `*.sops.*` file is fully encrypted |
| Updates       | Renovate (collections, pre-commit hooks, pinned binaries)                  |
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
roles/bootstrap, common, postgres, backup     roles implemented so far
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
`prod` still uses placeholders.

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
- **Admin command**: on `db`, `sudo restic-db <command>` runs restic with the right configuration, for
  example `sudo restic-db snapshots`.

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
   - Create one check per job: `postgres_dump`, `restic_backup`, `restic_prune`, `restic_check`.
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
Every rehearsal is logged in [docs/runbooks/restore-tests.md](docs/runbooks/restore-tests.md).

## Everyday commands

```bash
make help                                   # list targets
make lint                                   # all pre-commit hooks
make syntax ENV=test                        # syntax check, no host contact
make check  ENV=test [TAGS=postgres] [LIMIT=db]
make apply  ENV=test [TAGS=postgres] [LIMIT=db]
make apply  ENV=prod CONFIRM=yes            # only after reviewing `make check ENV=prod`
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
