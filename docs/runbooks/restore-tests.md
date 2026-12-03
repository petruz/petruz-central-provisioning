# Restore tests log

| Date       | Env  | What                                   | Source        | Result | Notes |
|------------|------|----------------------------------------|---------------|--------|-------|
| 2026-12-03 | test | `mealie` database (3-row test table, deleted, restored) | local dump | OK | Owner `mealie`, PUBLIC CONNECT still revoked; restic source pending Google Drive |
| 2026-12-03 | test | `mealie` database dropped (`DROP DATABASE`) and local dump deleted | restic (Google Drive) | OK | 3 test rows back, owner `mealie`, ACL `{mealie=CTc/mealie}`; second `make apply` unchanged |
