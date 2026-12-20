# Runbook: restore one application (database + files)

Restores an app on `apps` end to end: its PostgreSQL database on `db` and its data directory
`/srv/<app>/` on `apps`, both from the restic repositories on Google Drive.
**Destructive**: the current database and files are replaced. Always rehearse on `test` first.

Status: Mealie restored end to end on `test` (2026-12-04), see `restore-tests.md`.

| App           | Database      | Files                                      |
|---------------|---------------|--------------------------------------------|
| `vaultwarden` | `vaultwarden` | `/srv/vaultwarden` (attachments, sends, RSA keys; `icon_cache` is not backed up) |
| `mealie`      | `mealie`      | `/srv/mealie` (recipe images, `.secret`)   |
| `grafana`     | `grafana`     | `/srv/grafana` (`plugins` is not backed up) |
| `trilium`     | none (SQLite) | `/srv/trilium` (skip step 3, see step 4)   |

Set the variables once (test example):

```bash
APP=mealie
APPS=test@192.168.13.102
DB=test@192.168.13.101
```

## 1. Pick the snapshots

The database dump (02:00) and the file backup (02:30) of the same night belong together.

```bash
ssh $DB   sudo restic-db snapshots
ssh $APPS sudo restic-apps snapshots
```

`latest` is used below; replace it with a snapshot id to go back further.

## 2. Stop the application

```bash
ssh $APPS "cd /opt/$APP && sudo docker compose stop"
```

## 3. Restore the database

```bash
make restore ENV=test SERVICE=$APP                                   # latest db snapshot
# make restore ENV=test SERVICE=$APP EXTRA="-e restore_snapshot=<id>"
```

Details: `restore-database.md`.

## 4. Restore the files

Move the current directory aside (keep it until the app is verified), then restore with the original
paths, ownership and permissions:

```bash
ssh $APPS "sudo mv /srv/$APP /srv/$APP.old-\$(date +%F)"
ssh $APPS "sudo restic-apps restore latest --target / --include /srv/$APP"
```

Trilium only: the backup holds a copy of the database in `nightly/`. Put it in place of the live file:

```bash
ssh $APPS "sudo cp -p /srv/trilium/nightly/document.db /srv/trilium/document.db"
```

## 5. Start and verify

```bash
ssh $APPS "cd /opt/$APP && sudo docker compose start && sudo docker compose ps"
make apply ENV=test LIMIT=apps TAGS=$APP     # must report changed=0
```

Run the app's lines of the verification checklist in `BACKUP.md`. When everything is fine:

```bash
ssh $APPS "sudo rm -rf /srv/$APP.old-*"
```

Record the test in `restore-tests.md`.

## Prod

Same steps with the prod hosts, `make check ENV=prod` reviewed first, and `CONFIRM=yes` on
`make restore` and `make apply`.
