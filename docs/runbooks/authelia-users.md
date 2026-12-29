# Runbook: Authelia users and 2FA

Users live in SOPS (`authelia_users` in `inventories/<env>/group_vars/all/secrets.sops.yml`) and are
rendered to `/opt/authelia/config/users.yml` on `edge`. Password reset in the portal is disabled:
every change goes through SOPS and `make apply`. Examples use `test`; for prod replace the host (`prod-edge` `192.168.13.200`,
`prod-db` `192.168.13.201`, SSH user `petruz`), the file path and `ENV`, and follow the prod rules in `CLAUDE.md`.

## Who can open what

| App | Decided by | Allowed |
|-----|------------|---------|
| Mealie | Authelia | group `mealie` (password only), `admins` (password + 2FA) |
| Grafana | Authelia | groups `grafana`, `admins` (password + 2FA) |
| Trilium | Authelia | `admins` (password + 2FA): the app has a single user, so access means sharing its notes |
| Vaultwarden `/admin` | Authelia | `admins` (password + 2FA), then the admin token |
| Vaultwarden vault | Vaultwarden | invited accounts, each with its own master password |
| Home Assistant | Home Assistant | its own users |

A registered passkey replaces "password" and "password + 2FA" in Authelia ("Register a passkey" below).

The Authelia rules are `authelia_app_access` in `roles/authelia/defaults/main.yml`; a person's groups are in
SOPS. A user without groups can log in to the portal but opens nothing. `admins` also makes the user an
admin in Mealie and Grafana: use it only for people who run the homelab.

## Add a family member

1. Add the Authelia user with the groups they need ("Add a user" below), e.g. `["mealie"]` or
   `["mealie", "grafana"]`. The email must be the one of their Mealie/Grafana account, if they have one;
   otherwise the account is created at the first login.
2. Only with `grafana`: help them enrol 2FA ("Enrol 2FA" below), because the code is read over SSH.
3. Vault, if wanted: open `<vault URL>/admin`, Users > Invite User, enter their email. No email is sent: tell
   them to open the vault URL, choose "Create account" with that same address and pick a master password.
   Nobody can recover it.
4. Home Assistant, if wanted: Settings > People > Add person, allow login, leave "Administrator" off.

To take access away, change or remove the Authelia user, and delete the vault and Home Assistant accounts
separately: Authelia does not control them.

## Add a user or change a password

1. Hash the password on `edge` (interactive prompt, nothing is stored or logged; use the image tag from
   `roles/authelia/templates/compose.yml.j2`):

   ```bash
   ssh test@192.168.13.100
   sudo docker run --rm -it authelia/authelia:4.39.28 authelia crypto hash generate argon2
   # Digest: $argon2id$v=19$m=65536,t=3,p=4$...   <- copy everything after "Digest: "
   exit
   ```

2. On the admin PC, store the user (single quotes keep the `$` signs literal):

   ```bash
   mise exec -- sops set inventories/test/group_vars/all/secrets.sops.yml '["authelia_users"]["<username>"]' \
     '{"displayname": "<Name>", "email": "<email>", "password": "<argon2id hash>", "groups": ["mealie"]}'
   ```

   Groups: see "Who can open what"; the role rejects unknown names. To change only the groups:
   `... '["authelia_users"]["<username>"]["groups"]' '["mealie", "grafana"]'`.
   To change only the password: `... '["authelia_users"]["<username>"]["password"]' '"<argon2id hash>"'`.

3. Apply (Authelia restarts and reads the new file; sessions are in memory, so **everybody** logs in again):

   ```bash
   make apply ENV=test LIMIT=test-edge TAGS=authelia
   ```

## Remove a user

```bash
mise exec -- sops unset inventories/test/group_vars/all/secrets.sops.yml '["authelia_users"]["<username>"]'
make apply ENV=test LIMIT=test-edge TAGS=authelia
```

## Enrol 2FA (first login)

Not needed for users who only have the group `mealie`.

1. Open the portal (`homelab_public_urls.authelia`, e.g. `https://auth-test.petruz-central.it:8443`) and
   log in with username and password.
2. Choose "Register device" (TOTP app or security key). Authelia asks for a one-time code, which the
   filesystem notifier writes on `edge`:

   ```bash
   ssh test@192.168.13.100 sudo tail -n 20 /srv/authelia/notification.txt
   ```

3. Enter the code, finish the registration, then open a protected app to confirm the redirect back.

## Register a passkey (login without password)

A passkey that checks Face ID / Touch ID / PIN counts as both factors: no password and no TOTP code.
On iPhone and Mac it is saved in iCloud Keychain and synced to the user's other Apple devices.
Tested on prod with an iPhone on 2026-12-29.

1. On the iPhone, log in to the portal (`homelab_public_urls.authelia`, e.g. `https://auth.petruz-central.it`)
   with password (and 2FA if enrolled).
2. Open Settings (user menu, top right) > Two-Factor Authentication and add a WebAuthn credential
   (passkey), named e.g. `iphone`. Authelia asks for a one-time code, which the filesystem notifier
   writes on `edge`:

   ```bash
   ssh test@192.168.13.100 sudo tail -n 20 /srv/authelia/notification.txt
   ```

   Check that the `Date:` line and the user name in the notification match the request.
3. Enter the code and confirm with Face ID.
4. Mark the passkey as usable for passkey login. Authelia 4.39 learns this from the browser's `credProps`
   extension; iPhone browsers do not send it, so the passkey is saved with `discoverable = false` and
   passkey login fails with `Unable to find the credential for the returned credential ID` in the
   Authelia log. iCloud passkeys are always discoverable. On `db`, list the user's credentials:

   ```bash
   ssh test@192.168.13.101
   cd / && sudo -u postgres psql -d authelia -c "SELECT id, username, description, kid, discoverable, backup_eligible, created_at FROM webauthn_credentials WHERE username = '<username>';"
   ```

   Pick the new row (`created_at` matches the registration, `backup_eligible` is `t`) and update only that one:

   ```bash
   sudo -u postgres psql -d authelia -c "UPDATE webauthn_credentials SET discoverable = true WHERE id = <id> AND username = '<username>';"
   ```

   Expect `UPDATE 1`. No restart is needed. Skip this step if `discoverable` is already `t`.
5. Log out, then log in with "Sign in with a passkey" and Face ID. On a computer choose the phone /
   "other device" option, scan the QR code with the iPhone (Bluetooth on, phone close to the computer)
   and confirm on the phone.

Password and TOTP still work as a fallback. A lost iPhone restores the passkey from iCloud; to revoke it,
delete it in the portal or with the WebAuthn commands in "Reset a user's 2FA".

## Reset a user's 2FA (lost phone or key)

Run the steps on `edge` one at a time (not as one pasted block: a step fails when the user has no
device of that kind, which is fine but would stop a script).

```bash
ssh test@192.168.13.100
cd /opt/authelia
```

1. Authenticator app (TOTP):

   ```bash
   sudo docker compose exec -T authelia authelia storage user totp delete <username> --config /config/configuration.yml
   ```

   Expected: `Successfully deleted TOTP configuration for user '<username>'`, or
   `no TOTP configuration for user` when there was none.

2. Security keys (WebAuthn): list them, and delete only if there are any:

   ```bash
   sudo docker compose exec -T authelia authelia storage user webauthn list <username> --config /config/configuration.yml
   sudo docker compose exec -T authelia authelia storage user webauthn delete <username> --all --config /config/configuration.yml
   ```

   `user '<username>' has no WebAuthn credentials` from `list` means there is nothing to delete.

3. End open sessions (they survive the reset, e.g. on the lost phone). Sessions are kept in memory, so a
   restart logs **everybody** out:

   ```bash
   sudo docker compose restart
   ```

The user registers a device again at the next login ("Enrol 2FA" above).

## Locked out by too many attempts

Regulation bans a user for a few minutes after repeated failures. Wait, or restart Authelia:
`cd /opt/authelia && sudo docker compose restart`.
