# Runbook: Home Assistant with the central PostgreSQL

Home Assistant OS (HAOS) is an appliance: Ansible never logs in to it. It is listed in the inventory
(`haos` group) only for its IP, which `db` allows into the `homeassistant` database (`pg_hba.conf` and
firewall). Everything below is done by the human, in Proxmox and in the HA UI. Examples use `test`
(`test-haos`, `192.168.13.103`).

## 1. Test VM (test only)

Prod keeps its existing HAOS VM. On the test Proxmox:

1. Download `haos_ova-<version>.qcow2.xz` from the newest stable release that has one on
   https://github.com/home-assistant/operating-system/releases (18.4 on 2026-12-16; some releases,
   such as 18.5, only ship Raspberry Pi / Yellow images) and unpack it with `xz -d`.
2. Create a VM without a disk: machine `q35`, BIOS `OVMF (UEFI)` with an EFI disk and **without**
   pre-enrolled keys, 2 vCPU, 4 GB RAM, network on the LAN bridge.
3. Import and attach the disk, then make it the boot disk:

   ```bash
   qm importdisk <vmid> haos_ova-<version>.qcow2 <storage>   # prints the new volume name
   qm set <vmid> --scsi0 <volume printed above> --boot order=scsi0
   qm resize <vmid> scsi0 32G
   ```

4. Start it, then give it `192.168.13.103`: a DHCP reservation on the router, or in HA
   Settings > System > Network > IPv4 "Static" (`192.168.13.103/22`, your gateway and DNS).
5. Open `http://192.168.13.103:8123`, create the owner account, set the time zone to Europe/Rome.
6. Test data: Settings > Devices & services > Add integration > **Demo** (fake sensors, energy,
   climate). Never restore a prod backup here: its integrations would control the real devices.

## 2. Recorder on PostgreSQL

1. Install the **File editor** add-on (Settings > Add-ons > Add-on store), start it, open it.
2. Get the database password on the admin PC (it prints to your terminal only; do not paste it anywhere
   else):

   ```bash
   mise exec -- sops decrypt --extract '["postgres_password_homeassistant"]' inventories/test/group_vars/all/secrets.sops.yml; echo
   ```

3. In `/homeassistant/secrets.yaml` add (the password is URL-safe, no encoding needed):

   ```yaml
   recorder_db_url: postgresql://homeassistant:<password>@192.168.13.101/homeassistant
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
   ssh test@192.168.13.101 "sudo -u postgres psql -d homeassistant -Atc 'select count(*) from states'"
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

1. Make sure `db` is up: `ssh test@192.168.13.101 systemctl is-active postgresql@17-main`.
2. In HA: Settings > System > Logs, search `recorder`. If it shows `Recorder setup failed`, or History
   shows no new data, restart HA (Settings > System > top-right menu > Restart Home Assistant).
3. Verify the newest recorded state is recent:

   ```bash
   ssh test@192.168.13.101 "sudo -u postgres psql -d homeassistant -Atc \"select to_timestamp(max(last_updated_ts)) from states\""
   ```

**Planned `db` maintenance**: expect a gap in HA history for the duration. Nothing to do on HA if it
stays running; check step 3 afterwards.
