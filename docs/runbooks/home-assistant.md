# Runbook: Home Assistant with the central PostgreSQL

Home Assistant OS (HAOS) is an appliance: Ansible never logs in to it. It is listed in the inventory
(`haos` group) only for its IP, which `db` allows into the `homeassistant` database (`pg_hba.conf` and
firewall). Everything below is done by the human, in Proxmox and in the HA UI. Examples use `prod`:
`prod-haos` `192.168.13.203`, `prod-db` `192.168.13.201`, `prod-edge` `192.168.13.200`. On `test` use
`test-haos` `192.168.13.103`, `test-db` `192.168.13.101`, `test-edge` `192.168.13.100`, SSH user `test`
and `inventories/test`.

## 1. New HAOS VM

On the Proxmox host:

1. Download `haos_ova-<version>.qcow2.xz` from the newest stable release that has one on
   https://github.com/home-assistant/operating-system/releases (18.4 on 2026-12-16; some releases,
   such as 18.5, only ship Raspberry Pi / Yellow images) and unpack it with `xz -d`.
2. VM settings, applied by `qm create` below: machine `q35`, BIOS `OVMF (UEFI)` with an EFI disk and **without**
   pre-enrolled keys, 2 vCPU, 4 GB RAM, network on the LAN bridge.
3. Create the VM, import and attach the disk, then make it the boot disk:

   ```bash
   qm create <vmid> --name prod-haos --ostype l26 --machine q35 --bios ovmf \
      --efidisk0 local-lvm:1,efitype=4m,pre-enrolled-keys=0 \
      --cores 2 --memory 4096 --scsihw virtio-scsi-pci --net0 virtio,bridge=vmbr0
   qm importdisk <vmid> haos_ova-<version>.qcow2 <storage>   # prints the new volume name
   qm set <vmid> --scsi0 <volume printed above> --boot order=scsi0
   qm resize <vmid> scsi0 32G
   ```

4. Start it, then give it `192.168.13.203`: a DHCP reservation on the router, or in HA
   Settings > System > Network > IPv4 "Static" (`192.168.13.203/22`, your gateway and DNS).
5. Open `http://192.168.13.203:8123`. To move an existing HA here, stop at the welcome screen and follow
   the steps below. Otherwise create the owner account and set the time zone to Europe/Rome.

On `test` only: add fake devices with Settings > Devices & services > Add integration > **Demo**. Never
restore a prod backup on `test`: its integrations would control the real devices.

### Move an existing HA to the new VM

Done on prod on 2026-12-20 (`192.168.12.13` to `192.168.13.203`).

1. The new HA must run the same version as the old one, or a newer one.
2. Old HA: Settings > System > Backups > "Backup now" with everything selected. Download the file and copy
   the encryption key (Backup settings > Encryption key > Show).
3. Shut down the old VM and turn off its "Start at boot", but keep it as a fallback. Two running copies
   would both control the same devices.
4. Move USB radios (Zigbee, Z-Wave) on the Proxmox host. Without this, Zigbee2MQTT fails with
   `No such file or directory, cannot open /dev/ttyACM0`:

   ```bash
   lsusb                                    # ID of the stick, xxxx:yyyy
   grep -H usb /etc/pve/qemu-server/*.conf  # VM and usbN that use it now
   qm set <old vmid> --delete usb0
   qm set <new vmid> --usb0 host=xxxx:yyyy
   ```

   Then shut down and start the new VM from Proxmox.
5. New HA: on the welcome screen choose "Restore from backup", upload the file, enter the key, restore
   everything.
6. Set the new IP of `prod-haos` in `inventories/prod/hosts.yml`, then check, review and apply. This
   updates the Caddy upstream on `edge` and the PostgreSQL access list and firewall on `db`:

   ```bash
   make check ENV=prod LIMIT=prod-edge,prod-db
   make apply ENV=prod LIMIT=prod-edge,prod-db CONFIRM=yes
   ```

7. Check Settings > Repairs, the logs, the add-ons and the devices, then [public access](#6-public-access-through-edge).
   Delete the old VM after a few stable days.

## 2. Recorder on PostgreSQL

1. Install the **File editor** or **Studio Code Server** add-on (Settings > Add-ons > Add-on store), start
   it, open it.
2. Get the database password on the admin PC (it prints to your terminal only; do not paste it anywhere
   else):

   ```bash
   mise exec -- sops decrypt --extract '["postgres_password_homeassistant"]' inventories/prod/group_vars/all/secrets.sops.yml; echo
   ```

3. In `/homeassistant/secrets.yaml` add (the password is URL-safe, no encoding needed):

   ```yaml
   recorder_db_url: postgresql://homeassistant:<password>@192.168.13.201/homeassistant
   ```

4. In `/homeassistant/configuration.yaml` add:

   ```yaml
   recorder:
     db_url: !secret recorder_db_url
     # Detailed history; hourly long-term statistics are kept forever anyway.
     purge_keep_days: 30
     # Wait up to 10 minutes for db at startup (default 10 x 3 s, then the recorder stays off).
     db_max_retries: 60
     db_retry_wait: 10
   ```

   The retry settings matter: see [section 4](#4-when-db-is-down).

5. Settings > System > Repairs > "Restart Home Assistant" (or Developer tools > YAML > Check configuration,
   then Restart).
6. Verify: Settings > System > Logs shows no `recorder` errors, History shows new data, and on `db`
   the schema exists:

   ```bash
   ssh petruz@192.168.13.201 "sudo -u postgres psql -d homeassistant -Atc 'select count(*) from states'"
   ```

History recorded before the switch (HA's built-in SQLite file) is **not** migrated.

## 3. Grafana

The "Home Assistant" folder in Grafana (provisioned from `roles/grafana/files/dashboards`) has:

- **Entity history**: pick entities, see numeric states over time and a table of state changes.
- **Long-term statistics**: hourly mean/min/max and daily totals of counters (e.g. energy), kept forever.
- **Recorder database**: database and table sizes, busiest entities (candidates for recorder excludes).

Dashboards cannot be edited in the UI. To change one: edit it in the UI, "Export > Export as JSON"
(not for sharing externally), save it over the file in `roles/grafana/files/dashboards/`, apply
`TAGS=grafana`.

## 4. When `db` is down

Tested on `test` (2026-12-17) by stopping `postgresql@17-main` on `db`.

**`db` goes down while HA runs** (restart, crash, maintenance):

- HA keeps working: automations, dashboards and device control are not affected.
- The recorder logs `Unhandled database error while processing task ...` for every event and
  `Error executing query ... Connection refused`.
- When `db` is back, the recorder reconnects by itself within seconds. No HA restart needed.
- **Everything that happened during the outage is lost** (no buffering): History, Logbook and Grafana
  show a gap. Long-term statistics for that hour are computed from the states that were recorded.

**HA starts while `db` is down** (e.g. power loss, HAOS boots before `db`):

- The recorder retries the connection `db_max_retries` times, `db_retry_wait` seconds apart. With the
  defaults (10 x 3 s) it gives up after ~30 s with `Recorder setup failed, recorder shutting down`,
  and **History, Logbook and Energy fail to load** too (they depend on it).
- It does **not** recover when `db` comes back: nothing is recorded until HA is restarted. That is why
  section 2 sets `db_max_retries: 60` and `db_retry_wait: 10` (10 minutes). Tested: HA's UI starts
  normally meanwhile; `db` back after 2 minutes, recording resumed 16 s later and History, Logbook
  and Energy loaded, no restart.
- Prefer starting `db` before HAOS on the Proxmox host: VM Options > "Start/Shutdown order" (lower
  number for `db`) and a "Startup delay" on `db`.

**Recover**:

1. Make sure `db` is up: `ssh petruz@192.168.13.201 systemctl is-active postgresql@17-main`.
2. In HA: Settings > System > Logs, search `recorder`. If it shows `Recorder setup failed`, or History
   shows no new data, restart HA (Settings > System > top-right menu > Restart Home Assistant).
3. Verify the newest recorded state is recent:

   ```bash
   ssh petruz@192.168.13.201 "sudo -u postgres psql -d homeassistant -Atc \"select to_timestamp(max(last_updated_ts)) from states\""
   ```

**Planned `db` maintenance**: expect a gap in HA history for the duration. Nothing to do on HA if it
stays running; check step 3 afterwards.

## 5. Backups (HA's own, to the NAS and Google Drive)

HA backs itself up with its built-in backup feature: configuration, add-ons and folders, encrypted, to
a local copy and Google Drive. The recorder history is **not** in these backups: it lives in the
`homeassistant` database on `db` and is covered by the nightly dump + restic (`BACKUP.md`).

1. **Google OAuth client** (once per Google Cloud project): Google Cloud Console > APIs & Services >
   Credentials > Create OAuth client ID > **Web application**, authorized redirect URI
   `https://my.home-assistant.io/redirect/oauth`. The consent screen must be "In production" (see
   `BACKUP.md`, Google Drive caveats), or the token expires after 7 days.
2. **Google Drive integration**: Settings > Devices & services > Add integration > Google Drive, enter
   the client ID and secret, sign in with Google.
3. **Backup settings**: Settings > System > Backups > "Set up backups" (later: Backup settings):
   - Automatic backups: **daily at 04:45** (after the restic jobs at 02:00-02:30).
   - Retention: **7** backups.
   - Data: Home Assistant settings, all add-ons, all folders (media, share, ssl).
   - Locations: on prod the **Synology NAS** (offered by the Synology DSM integration) and **Google Drive**;
     on `test` **This system** and **Google Drive**. The NAS copy survives the loss of the Proxmox host,
     a copy on "This system" does not.
   - Encryption: on, for every location. HA generates the key (`XXXX-XXXX-...`) and offers the emergency kit.
4. **Encryption key**: copy it from HA (Backup settings > Encryption key > Show) into SOPS, without
   leaving it in the shell history, and into the break-glass kit (`SECRETS.md`). Without it no HA
   backup can be restored.

   ```bash
   printf 'HA backup key: '; read -rs K; echo
   printf '"%s"' "$K" | mise exec -- sops set --value-stdin inventories/prod/group_vars/all/secrets.sops.yml '["haos_backup_encryption_key"]'; unset K
   ```
5. **healthchecks.io**: create a check `<env>-haos-backup` (period 1 day, grace 3 hours, time zone
   Europe/Rome, Telegram integration). Add its ping URL three times to `/homeassistant/secrets.yaml`:

   ```yaml
   healthchecks_ha_backup_start: https://hc-ping.com/<uuid>/start
   healthchecks_ha_backup_success: https://hc-ping.com/<uuid>
   healthchecks_ha_backup_fail: https://hc-ping.com/<uuid>/fail
   ```

   and to `/homeassistant/configuration.yaml` (a restart is needed the first time `rest_command` is added):

   ```yaml
   # Pings for the healthchecks.io check of automatic backups (automation "Backup: ping healthchecks.io").
   rest_command:
     healthchecks_ha_backup_start:
       url: !secret healthchecks_ha_backup_start
     healthchecks_ha_backup_success:
       url: !secret healthchecks_ha_backup_success
     healthchecks_ha_backup_fail:
       url: !secret healthchecks_ha_backup_fail
   ```

6. **Automation**: Settings > Automations > Create > three-dot menu > Edit in YAML, paste, save:

   ```yaml
   alias: "Backup: ping healthchecks.io"
   description: Reports automatic backups to healthchecks.io (start, success, fail).
   mode: queued
   triggers:
     - trigger: state
       entity_id: event.backup_automatic_backup
   conditions:
     - condition: template
       value_template: "{{ trigger.to_state.state not in ['unknown', 'unavailable'] }}"
   actions:
     - choose:
         - conditions: "{{ trigger.to_state.attributes.event_type == 'in_progress' }}"
           sequence:
             - action: rest_command.healthchecks_ha_backup_start
         - conditions: "{{ trigger.to_state.attributes.event_type == 'completed' }}"
           sequence:
             - action: rest_command.healthchecks_ha_backup_success
         - conditions: "{{ trigger.to_state.attributes.event_type == 'failed' }}"
           sequence:
             - action: rest_command.healthchecks_ha_backup_fail
   ```

   A backup fires several `in_progress` events (one per stage): several `/start` pings are harmless.
7. **Test**: Developer tools > Actions > `backup.create_automatic` > Perform action. Check: Settings >
   System > Backups lists a new encrypted backup on both locations; the automation's traces show the
   start and success pings; the healthchecks.io check is green. Manual backups ("Backup now") do not
   trigger the automation; only automatic ones are monitored.

**Restore** (HA lost or rebuilt): install HAOS (section 1, without the Demo integration on prod), and in
the onboarding screen choose "Restore from backup" > Google Drive (or upload the file downloaded from
Drive), enter the encryption key from SOPS. The restored `secrets.yaml` still points the recorder at
`db`, so history continues. On `test` this is rehearsed only with a `test` backup: never restore a prod
backup on test (section 1).

## 6. Public access through `edge`

Caddy on `edge` publishes HA at `homelab_public_urls.homeassistant` (`https://ha.<domain>` on prod,
`https://ha-test.<domain>:8443` on test) and proxies to the `haos` host of the inventory on port 8123.
There is no Authelia in front: the HA apps log in with HA's own accounts (decision 35).

1. HA blocks proxied requests (`400: Bad Request`) until it trusts `edge`. Since HA 2026.8 this is
   set in the UI: Settings > System > Network > **HTTP server**:
   - **Trust X-Forwarded-For**: on.
   - **Trusted proxies**: add `192.168.13.200` (prod-edge; test: `192.168.13.100`). Keep any older
     proxy in the list until it is switched off.

   Saving restarts HA; afterwards confirm the new settings when HA asks, or it reverts them after
   5 minutes. Do it from the LAN (`http://<ha-ip>:8123`), not through the proxy being configured.
   Older versions used an `http:` block (`use_x_forwarded_for`, `trusted_proxies`) in
   `configuration.yaml`; from 2026.8 HA imports it into the UI once and asks to remove it.
2. Cloudflare: a proxied DNS record for the hostname (`ha`, or `ha-test` on test), like the other services.
3. Verify from the LAN, before or without DNS changes:

   ```bash
   curl -sk --resolve ha.petruz-central.it:443:192.168.13.200 -o /dev/null -w '%{http_code}\n' https://ha.petruz-central.it/
   ```

   `200` means HA answers through `edge`; `400` means step 1 is missing.
4. In the HA apps and in Settings > System > Network > "Home Assistant URL", the internet URL is
   the public one above.
