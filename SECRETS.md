# Secrets

All secrets live in this public repository **encrypted with SOPS + age**.
**Every value** is encrypted; keys, structure and file names stay readable so that reviews and diffs work.
There is deliberately no `encrypted_regex`: sops stores the rule in each file, and any variable whose
name does not match it would be committed in plain text.

## Principles

1. No plaintext secret ever enters git (enforced by `.gitignore`, pre-commit and gitleaks).
2. Recovery must **not** depend on any service deployed by this repo (in particular **not** on Vaultwarden).
3. Two age recipients can decrypt everything: a *daily key* and an *offline recovery key*.
4. Private keys are generated and handled by the human only. Claude Code never reads them (see `CLAUDE.md`).

## Keys

| Key            | Purpose                       | Where the private part lives                                             |
|----------------|-------------------------------|--------------------------------------------------------------------------|
| Daily key      | Day-to-day edit and deploy    | `~/.config/sops/age/keys.txt` on trusted PCs; passphrase-protected copy on Proton Drive |
| Recovery key   | Disaster recovery only        | Offline: 2 copies in 2 physical places (USB stick and/or paper), never online in clear text |

Public keys (`age1...`) are not secret and are committed in `.sops.yaml`.

### Generate keys (human only)

```bash
mkdir -p ~/.config/sops/age
age-keygen -o ~/.config/sops/age/keys.txt        # daily key
chmod 600 ~/.config/sops/age/keys.txt
age-keygen -y ~/.config/sops/age/keys.txt        # prints the PUBLIC key

age-keygen -o recovery-key.txt                   # recovery key: run on a trusted machine
age-keygen -y recovery-key.txt                   # prints the PUBLIC key
# Store recovery-key.txt offline (see Break-glass kit), then securely delete the local copy.
```

Passphrase-protected backup copy of the daily key (for Proton Drive):

```bash
age -p -o keys.txt.age ~/.config/sops/age/keys.txt
```

## Repository configuration

`.sops.yaml` (replace the placeholders with the two public keys):

```yaml
creation_rules:
  - path_regex: .*\.sops\.(ya?ml|json)$
    age: >-
      age1DAILYKEYPUBLICPLACEHOLDER,
      age1RECOVERYKEYPUBLICPLACEHOLDER
```

Ansible loads encrypted vars automatically through the `community.sops` vars plugin (`ansible.cfg`):

```ini
[defaults]
vars_plugins_enabled = host_group_vars,community.sops.sops
```

Files named `*.sops.yml` inside `group_vars/` or `host_vars/` are decrypted at runtime, in memory.

## File and variable conventions

- Encrypted vars: `inventories/<env>/group_vars/<group>/secrets.sops.yml` or `host_vars/<host>/secrets.sops.yml`.
- Variable names are prefixed by role and marked: `postgres_password_vaultwarden`, `authelia_jwt_secret`.
- Tasks that use secrets set `no_log: true`.
- Rendered secret files on hosts: mode `0600`, owned by the service user or root.
- Each environment (`test`, `prod`) has its **own** secrets. Never reuse a prod secret in test.

## Secret inventory (names and purpose only, never values)

| Secret                               | Used by          | Rotation notes                                  |
|--------------------------------------|------------------|-------------------------------------------------|
| `postgres_password_<app>`            | db, each app     | vaultwarden, mealie, authelia, grafana, homeassistant. Change in SOPS, apply `db` and the app role |
| `postgres_password_grafana_ha_ro`    | db, grafana      | Read-only role on the `homeassistant` database; same rotation |
| `authelia_jwt_secret`, `authelia_session_secret` | authelia | Random (`openssl rand -hex 48`). Rotating logs everybody out: set a new value, apply `TAGS=authelia` |
| `authelia_storage_encryption_key`    | authelia         | Random. Encrypts TOTP/WebAuthn data in the `authelia` database: change only with `authelia storage encryption change-key`, never by just replacing the value |
| `authelia_users`                     | authelia         | Map `<username>: {displayname, email, password, groups}`; `password` is an argon2id hash set by the human (`docs/runbooks/authelia-users.md`), `groups` decide which apps the user opens. Whole map in SOPS so emails are not public |
| `authelia_oidc_hmac_secret`, `authelia_oidc_jwks_key` | authelia | Random value and RSA private key (PEM) that sign OIDC tokens. Rotating either only forces new SSO logins: generate a new one, apply `TAGS=authelia` |
| `mealie_oidc_client_secret`, `grafana_oidc_client_secret`, `trilium_oidc_client_secret` | authelia, mealie, grafana, trilium | Random. Shared by Authelia and the app: after a change apply `TAGS=authelia,mealie,grafana,trilium` |
| `caddy_origin_cert`, `caddy_origin_key` | caddy         | Cloudflare Origin CA certificate and private key (PEM) for `<domain>` and `*.<domain>`, created by the human in the Cloudflare dashboard (SSL/TLS > Origin Server). Valid up to 15 years; rotate by creating a new one, `sops set` both, apply `TAGS=caddy`, then revoke the old one |
| `vaultwarden_admin_token`            | vaultwarden      | argon2id PHC string (`$argon2id$...`) of the `/admin` token, set by the human: `sudo docker run --rm -it vaultwarden/server:<tag> /vaultwarden hash --preset owasp` on `apps`, keep only the part inside the quotes. Rotate: new hash, apply `TAGS=vaultwarden` |
| `grafana_admin_password`             | grafana          | Random (`make secrets-init`); read it with `sops edit` for the first local login. Only applied when the `grafana` database is first initialised; later changes: `sudo docker exec -it grafana-grafana-1 grafana cli admin reset-admin-password` |
| `grafana_secret_key`                 | grafana          | Random (generated with `openssl rand`). Encrypts data source credentials stored in the database: do not change without re-entering them |
| `restic_password`                    | backup           | **Losing it makes backups unreadable**: it is in the break-glass kit |
| `rclone_gdrive_config`               | backup           | Full `rclone.conf` text with a `[gdrive]` remote (client id/secret + OAuth token); see `BACKUP.md` for the expiry caveat and the seed/working copy |
| `healthchecks_urls`                  | postgres, backup | Ping URLs are semi-secret. Map `<host>: {postgres_dump, restic_backup, restic_prune, restic_check: <url>}` (`postgres_dump` only on `db`) |
| `haos_backup_encryption_key`        | HAOS (generated by HA, copied by hand) | Encrypts Home Assistant backups (NAS and Google Drive). **Without it no HA backup can be restored**: in the break-glass kit. Rotate in HA (Backups > settings > change encryption key) and `sops set`; keep the old key until the backups made with it have expired (7 days) |
| HA `secrets.yaml` (`recorder_db_url`, `healthchecks_ha_backup_*`) | HAOS | Not in this repo: live in HA's own `secrets.yaml` and in its backups. `recorder_db_url` embeds `postgres_password_homeassistant` (update both together); the healthchecks URLs come from the `<env>-haos-backup` check |
| `telegram_bot_token`                 | healthchecks     | Configured in the healthchecks.io UI, kept in the kit |
| `ssh_*` (only if private keys are needed) | bootstrap   | Prefer none: admin private keys stay on the admin PC; only public keys are in the repo |

Keep this table in sync with the code.

## New environment

```bash
make secrets-init ENV=prod     # creates inventories/prod/group_vars/all/secrets.sops.yml
```

`scripts/secrets-init.py` never decrypts anything and never prints a value:

- **Generated** (random, piped straight into `sops`): every `postgres_password_*`, `grafana_secret_key`,
  `grafana_admin_password`, the Authelia secrets, both OIDC client secrets and `authelia_oidc_jwks_key`
  (RSA 2048).
- **`CHANGE_ME` placeholders**, with the structure the roles expect: `restic_password`,
  `rclone_gdrive_config`, `healthchecks_urls` (one entry per host and job), `caddy_origin_cert`,
  `caddy_origin_key`, `vaultwarden_admin_token`, `authelia_users`. Fill them with `sops edit <file>`
  (how to get each value: table above).

Keys already in the file are never changed, so it can run again after a new secret is added to the
script. `playbooks/site.yml` starts with a preflight that fails, listing key names only, while any value
still contains `CHANGE_ME`. `haos_backup_encryption_key` is not created: HA generates it
(`docs/runbooks/home-assistant.md`, section 5).

## Daily operations

```bash
sops inventories/test/group_vars/all/secrets.sops.yml          # edit interactively (decrypts in $EDITOR)
sops set inventories/test/group_vars/all/secrets.sops.yml '["postgres_password_mealie"]' '"NEW_VALUE"'
```

Generate a random value without ever displaying it (machine-only secrets such as database passwords):

```bash
printf '"%s"' "$(openssl rand -hex 32)" | sops set --value-stdin inventories/test/group_vars/all/secrets.sops.yml '["postgres_password_mealie"]'
```

Create a new encrypted file: write the plaintext to a temporary file **outside the repo**, then
`sops -e --filename-override <target-path> tmp.yml > <target-path>` and delete the temporary file.

## Rotation and key changes

**Add or remove a recipient** (e.g. new recovery key): edit `.sops.yaml`, then for every encrypted file:

```bash
find . -name '*.sops.*' -not -path './.git/*' -exec sops updatekeys -y {} \;
```

**Rotate the data keys** of the files: `sops rotate -i <file>`.

**Daily key lost or stolen**
1. Generate a new daily key, replace its public key in `.sops.yaml`, run `updatekeys` (using the recovery key if the old one is gone).
2. Treat every secret as compromised if the key was stolen: rotate the secret values themselves
   (database passwords, Authelia secrets, tokens, Origin CA certificate, `restic_password` with `restic key`), prod first.
3. Rewriting git history does **not** undo exposure of a public repository: assume anything pushed is public.

## Break-glass kit (keep offline, update after every change)

Print or store on an encrypted USB stick, in two separate physical places:

1. The age **recovery private key**.
2. The `restic_password` and the `haos_backup_encryption_key`.
3. The Google account and rclone setup notes (client ID, how to re-authorize; see `BACKUP.md`).
4. The Cloudflare account recovery information and healthchecks.io/Telegram bot account details.
5. The repository URL and a one-page version of the recovery procedure below.

Nothing in this kit may depend on Vaultwarden being up.

## Recovery from zero

Scenario: all VMs and your PC are lost.

1. On any machine, install `git` and `mise`; clone the repository.
2. Retrieve the recovery key from the offline kit and point SOPS at it:
   `export SOPS_AGE_KEY_FILE=/path/to/recovery-key.txt` (temporary file, delete it afterwards).
3. `make setup` to install pinned tools.
4. Check decryption works without printing anything: `make check ENV=test` should start without secret errors.
5. Recreate the Proxmox VMs (Debian 13), then `make bootstrap` and `make apply` (`docs/runbooks/bootstrap-host.md`).
6. Restore data following `BACKUP.md` ("Full rebuild").
7. Generate a **new** daily key and re-key the repository (see above); retire the temporary use of the recovery key.
