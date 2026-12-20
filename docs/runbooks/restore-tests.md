# Restore tests log

| Date       | Env  | What                                   | Source        | Result | Notes |
|------------|------|----------------------------------------|---------------|--------|-------|
| 2026-12-03 | test | `mealie` database (3-row test table, deleted, restored) | local dump | OK | Owner `mealie`, PUBLIC CONNECT still revoked; restic source pending Google Drive |
| 2026-12-03 | test | `mealie` database dropped (`DROP DATABASE`) and local dump deleted | restic (Google Drive) | OK | 3 test rows back, owner `mealie`, ACL `{mealie=CTc/mealie}`; second `make apply` unchanged |
| 2026-12-04 | test | Mealie end to end: `mealie` database dropped and `/srv/mealie` deleted (test recipe with image) | restic (Google Drive) | OK | Recipe and image back, files owned by UID 911, old API token still valid (`.secret` restored); next apply `changed=0` |
| 2026-12-04 | test | `restore-app.md` run verbatim for Mealie (current directory moved aside) | restic (Google Drive) | OK | App stopped during restore; recipe back; `changed=0` |
| 2026-12-20 | prod | Trilium files into a temporary folder (live app untouched) | restic (Google Drive) | OK | Integrity ok; same note, attachment and blob counts and blob ids as live (210 notes); an isolated container started from the copy |
| 2026-12-20 | prod | `vaultwarden` database into a temporary database, files into a temporary folder (live vault untouched) | restic (Google Drive) | OK | All 26 items, account keys and `rsa_key.pem` identical to live; temporary copies deleted |
