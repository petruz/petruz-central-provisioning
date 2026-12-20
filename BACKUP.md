# Backup and restore

Goal: restore any single service in **minutes**, and rebuild everything from this repo plus backups.
Backups are encrypted client-side before leaving the LAN; Google Drive only sees ciphertext.

## Design

- **Tool**: restic, repository on Google Drive through rclone (`rclone:gdrive:homelab/<env>/<host>`).
- **One restic repository per host** and environment, so a host can be restored independently.
- **Credentials**: `restic_password` and the rclone config are SOPS-encrypted and deployed by the `backup` role.
  A copy of `restic_password` is in the offline break-glass kit (`SECRETS.md`).
- **Scheduling**: systemd timers (not cron), with `Persistent=true` so missed runs are caught up.
- **Monitoring**: every job pings healthchecks.io (`/start`, success, `/fail`). healthchecks alerts on
  failure **and on missing pings**, and forwards to Telegram. Each check uses a cron schedule in the
  **same time zone as the host** (`common_timezone`), otherwise every run looks late.
- **Retention** (initial): 7 daily, 4 weekly, 6 monthly. `restic forget --prune` runs weekly (Sunday 03:30).
- **Binaries**: pinned upstream restic and rclone, verified by SHA-256 (`roles/backup/defaults/main.yml`).
  When Renovate bumps a version, update the checksum from the release's `SHA256SUMS`.
- **Switch**: `backup_enabled` (true by default). While false (test, until Google Drive exists) the
  binaries, wrapper and units are installed but no credentials are deployed and the timers are stopped.
- **Integrity**: weekly `restic check --read-data-subset=5%` (Sunday 05:00).
- **Locking**: every job waits up to `backup_retry_lock` (2h) for another job's repository lock, because
  after downtime `Persistent=true` can start the missed backup, prune and check at the same time.

## Scope

| Host   | What is backed up                                                                 | How                                    |
|--------|-----------------------------------------------------------------------------------|----------------------------------------|
| `db`   | All databases: Vaultwarden, Mealie, Authelia, Grafana, Home Assistant recorder; plus roles (globals, without passwords) | `postgres-dump.timer` (02:00): `pg_dump -Fc` per database into `/var/backups/postgres/`, then restic |
| `apps` | `/srv/vaultwarden/` (attachments, sends, RSA keys; not `icon_cache`), `/srv/mealie/`, `/srv/grafana/` (not `plugins`), `/srv/trilium/` (a checked copy of the SQLite database in `nightly/`, not the live file); Compose files are in git | restic on the paths at 02:30, stop-free (the databases are on `db`; `restic-nightly` copies Trilium's SQLite first, and a failed copy fails the job); helper `restic-apps` |
| `edge` | `/srv/authelia/` (notification file), `/srv/caddy/` (Caddy state); configuration is rebuilt from git + SOPS, Authelia's users' 2FA devices are in the `authelia` database on `db` | restic on the paths at 02:30; helper `restic-edge` |
| `haos` | Home Assistant configuration, add-ons and folders (not the recorder history, which is on `db`) | HA's built-in automatic backups at 04:45, encrypted, kept 7, Synology NAS + Google Drive (`test`: local + Google Drive); pinged to healthchecks.io by an HA automation (`docs/runbooks/home-assistant.md` section 5) |

Not backed up: Docker images, anything reproducible from git, the OS itself.
VM-level backups (Proxmox vzdump) are not used (optional, see `ROADMAP.md` phase 7).

### Notes

- The Home Assistant recorder database can be large. It is dumped as its own database so it can be restored
  or excluded separately. Keep `purge_keep_days` reasonable on the HA side.
- Vaultwarden keeps its data in PostgreSQL, but the **data directory** (attachments, RSA keys) must be
  backed up too. Without the RSA keys, existing sessions are invalidated.
- Dumps are taken at 02:00, restic runs at 02:30, so the dump is always included in that night's snapshot.

## Google Drive caveats

- Use your **own OAuth client ID** for rclone (the shared default is rate-limited).
- If the Google Cloud OAuth consent screen is in "Testing" mode, refresh tokens expire after 7 days and
  backups start failing. Set the app to "In production" (acceptable for personal use).
- The healthchecks "missing ping" alert is what tells you when the token has silently expired.
- rclone writes refreshed access tokens back into `/etc/restic/rclone.conf`. Ansible therefore manages
  `/etc/restic/rclone.conf.managed` and copies it over the working file only when `rclone_gdrive_config`
  changes (or the working file is missing), so `make apply` stays idempotent.
- The OAuth client is a **Desktop app** client, scope `drive.file` (rclone only sees what it created).
  Publishing the consent screen to production requires an app name, support email, home page and
  privacy policy URL on an **authorized domain** (`petruz-central.it`); no logo, so no verification.
- Home Assistant uploads its backups with its **own** OAuth client (type **Web application**, redirect URI
  `https://my.home-assistant.io/redirect/oauth`) in the same Google Cloud project; same production
  consent screen requirement.
- Optional later: a second copy (USB disk or NAS) to follow a 3-2-1 strategy.

## Restore procedures

All commands assume the backup role has already deployed `restic` and the rclone config on the host.
Use the helper `restic-<host>` wrapper (it exports repository and password) created by the role.
**Always rehearse on `test` first.**

### List snapshots

```bash
sudo restic-<host> snapshots
```

### Restore a single database (example: Vaultwarden)

```bash
# 1. Stop the app that uses the database
cd /opt/vaultwarden && sudo docker compose stop       # on apps

# 2. On db: fetch the dump of the chosen snapshot
sudo restic-db restore latest --target /tmp/restore --include /var/backups/postgres/vaultwarden.dump

# 3. Recreate and restore
sudo -u postgres dropdb vaultwarden
sudo -u postgres createdb -O vaultwarden vaultwarden
sudo -u postgres pg_restore -d vaultwarden --no-owner --role=vaultwarden /tmp/restore/var/backups/postgres/vaultwarden.dump

# 4. Start the app and verify login and data
cd /opt/vaultwarden && sudo docker compose start
```

`make restore ENV=<env> SERVICE=<db> [SOURCE=restic|local]` wraps steps 2-3 (see
`docs/runbooks/restore-database.md`); stop and start the app yourself.

### Restore service files (example: Mealie data on `apps`)

```bash
cd /opt/mealie && sudo docker compose stop
sudo mv /srv/mealie /srv/mealie.old-$(date +%F)       # delete once the app is verified
sudo restic-apps restore latest --target / --include /srv/mealie
cd /opt/mealie && sudo docker compose start
```

restic restores ownership and permissions (Mealie runs as UID 911, Grafana as 472).
Database and files together: `docs/runbooks/restore-app.md` (tested on `test`).

### Full rebuild of one VM (RTO target: under 1 hour)

1. Recreate the VM from the Debian 13 template with the same IP and hostname.
2. `make apply ENV=<env> LIMIT=<host>`: installs everything, but with empty data.
3. Stop the services, restore data as above (databases on `db`, files on `apps`/`edge`).
4. Start the services and run the verification checklist.

### Total loss

Follow `SECRETS.md` ("Recovery from zero") first to regain access to the secrets, then rebuild in order:
`db` -> `edge` -> `apps` -> Home Assistant (restore its backup from Google Drive with `haos_backup_encryption_key`, see
`docs/runbooks/home-assistant.md` section 5).

## Verification checklist

- Vaultwarden: login works, an old item with an attachment opens.
- Mealie: recipes present, images load.
- Trilium: notes present, an image or attachment opens.
- Authelia: login with 2FA works.
- Grafana: dashboards load, Home Assistant data shows recent and historical points.
- healthchecks.io: all checks green after the next scheduled run.

## Restore test

- Monthly, on `test`: restore the latest `prod` snapshot of one database and one file set into the test
  environment and run the checklist. Record the date and outcome in `docs/runbooks/restore-tests.md`.
- A backup that has never been restored is not a backup.
