# Runbook: restore one PostgreSQL database

Restores a single database on `db` from a dump. **Destructive**: the current database is dropped.
Always rehearse on `test` first. `prod` additionally needs `CONFIRM=yes`.

Status: `SOURCE=local` tested on `test` (2026-12-03). `SOURCE=restic` not yet tested
(Google Drive repository pending, see `ROADMAP.md` phase 2).

## 1. Stop the application that uses the database

```bash
ssh <admin>@<apps host> 'cd /opt/mealie && sudo docker compose stop'   # from phase 3 on
```

## 2. Pick the source

```bash
ssh <admin>@<db host> sudo restic-db snapshots          # list snapshots (restic source)
ssh <admin>@<db host> sudo ls -l /var/backups/postgres  # last local dump (02:00 every night)
```

## 3. Restore

```bash
make restore ENV=test SERVICE=mealie                       # latest restic snapshot
make restore ENV=test SERVICE=mealie EXTRA="-e restore_snapshot=<snapshot id>"
make restore ENV=test SERVICE=mealie SOURCE=local          # dump already on the db host
make restore ENV=prod SERVICE=mealie CONFIRM=yes           # prod, after rehearsing on test
```

The playbook drops and recreates the database owned by its role, runs
`pg_restore --no-owner --role=<db>`, deletes the temporary files and re-applies the `postgres` role
(privileges, read-only grants). Roles and passwords are not restored from the dump: they come from SOPS.

## 4. Start the application and verify

```bash
ssh <admin>@<apps host> 'cd /opt/mealie && sudo docker compose start'
```

Then run the verification checklist in `BACKUP.md` and record the test in `restore-tests.md`.
