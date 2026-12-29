# CLAUDE.md

Instructions for Claude Code working in this repository.
Read `ARCHITECTURE.md` first. Project documentation, comments and commit messages are in **English**.

## What this repo is

A **public** Ansible monorepo that deploys a homelab (Proxmox VMs: `edge`, `db`, `apps`, plus HAOS).
Secrets are encrypted with SOPS + age. Anything committed here is visible to the whole internet.
`prod` is live and holds real data (passwords, notes, home automation).
To add an application, follow the checklist in `README.md` ("Add an application").

## Autonomy and guardrails

You have broad autonomy: edit files, run linters, run Ansible, run `make` targets.
The following rules are non-negotiable and exist to protect production and the secrets.

### Environments
- Since 2026-12-29 the `test` VMs are shut down and changes go directly to `prod`. The `test`
  inventory stays in the repo (and stays the Makefile default) so `test` can be rebuilt later. Before
  starting the `test` VMs again, give them their own healthchecks.io ping URLs: `healthchecks_urls` in
  the test secrets still holds the prod ones.
- Never run anything against `prod` unless the human explicitly asked for it in the current conversation.
- Before any `prod` apply: run `make check ENV=prod` (`--check --diff`), show a summary of the diff,
  and **wait for explicit confirmation**.
- Keep `prod` changes small: limit them with `TAGS=` / `LIMIT=`, and where the service allows it
  validate a new configuration on the host before applying (e.g. `authelia validate-config` on a
  temporary copy). With no `test`, this is the only rehearsal.
- Never run destructive operations on `prod` (VM/volume deletion, `DROP DATABASE`, `restic forget --prune`,
  `docker volume rm`, firewall changes that may lock out SSH) without explicit confirmation.

### Secrets
- **Never** read, print, copy or cat the age private key (`~/.config/sops/age/*`, `keys.txt`, `SOPS_AGE_KEY*`).
  Do not search for it, do not include it in any command output.
- **Never** write plaintext secrets, tokens, password hashes or private keys into tracked files, logs or docs.
- Do not decrypt secrets to display them. Use `sops` only through Ansible (`community.sops`) or
  `sops set` / `sops edit` for changing values. Never `sops -d` to stdout.
- Plaintext secret files must be git-ignored; encrypted files are named `*.sops.yml` (or `*.sops.*`).
- If you suspect a secret was committed in clear text: stop, tell the human, do not try to hide it
  (rotation is required, history rewriting alone is not enough).
- Use `no_log: true` on tasks handling secrets.

### Git
- Work on branches, small commits, conventional-style messages (`feat(db): ...`, `fix(edge): ...`).
- Never force-push to `main`. Never push if pre-commit or gitleaks fails.

## Commands

```
make setup                 # install pinned tools (mise), Python deps, Ansible collections, pre-commit hooks
make lint                  # all pre-commit hooks: ansible-lint, yamllint, gitleaks, sops-encrypted check
make syntax ENV=test       # --syntax-check of all playbooks (no host contact)
make bootstrap ENV=test LIMIT=test-db  # first run on a fresh VM, as root
make check ENV=test        # ansible-playbook --check --diff
make apply ENV=test        # apply for real (ENV defaults to test)
make apply ENV=prod TAGS=postgres LIMIT=db CONFIRM=yes   # prod: only after the rules above
make secrets-init ENV=prod # create/complete secrets.sops.yml: random secrets + CHANGE_ME placeholders
```

`EXTRA="-e var=value"` passes extra arguments to ansible-playbook.
`make restore ENV=test SERVICE=<db> [SOURCE=restic|local]` restores one PostgreSQL database (destructive,
see `docs/runbooks/restore-database.md`).
Keep this list in sync with the Makefile.

## Conventions

### Ansible
- Use fully qualified collection names (`ansible.builtin.copy`, `community.docker.docker_compose_v2`).
- Roles must be **idempotent**: a second run reports zero changes. Prefer modules over `shell`/`command`;
  if `shell` is unavoidable, add `changed_when` / `creates`.
- Role variables are prefixed with the role name (`postgres_version`, `caddy_domain`).
- Environment differences live only in `inventories/<env>/group_vars` and `host_vars`.
- Pin everything: Ansible and collection versions, Docker image tags (never `latest`), package versions
  where it matters. Renovate keeps pins current.
- Tag tasks by role so `TAGS=` works. Supported OS: **Debian 13 only**.
- Keep it simple: no dynamic inventory, no custom plugins, no abstraction layers unless clearly needed.

### Docker Compose
- Compose files are templates in the role; the service stack lives in `/opt/<service>/`.
- Secrets are rendered into `.env` or secret files with mode `0600`, owned by root or the service user.
- Every service has a healthcheck, a restart policy (`unless-stopped`) and named volumes or bind mounts
  under `/srv/<service>/` so the backup role can find them.
- Services use the central PostgreSQL on `db` (one database + role per app); no per-app database containers.

### Secrets files
- `.sops.yaml` defines creation rules with two age recipients (daily key + offline recovery key).
- Encrypt values only where possible (keep keys readable for reviewability).
- Document every secret variable (name, purpose, how to rotate) in `SECRETS.md`, never its value.

### Backups
- Every stateful role registers its paths/dumps with the `backup` role.
- Large databases (e.g. the Home Assistant recorder) are dumped separately so they can be restored
  or excluded independently. There is no Prometheus in this stack.
- Every backup job pings healthchecks.io (start/success/fail). Do not add silent failure paths.

### Documentation
- When you change behavior, update `ARCHITECTURE.md`, `BACKUP.md` or `docs/runbooks/` in the same commit.
- Runbooks must be copy-pasteable and tested (on `prod` while `test` is off, with the date of the run).

## Definition of done

1. `make lint` passes.
2. `make check ENV=prod` reviewed, `make apply ENV=prod` succeeds after confirmation; a second `apply`
   shows no changes (on `test` instead, if it is running again).
3. Docs updated. No plaintext secret in the diff (`gitleaks` clean).
4. For prod changes: diff reviewed and confirmed by the human.

## When to ask the human

- Anything that touches `prod` data, networking or SSH access.
- Choices not covered by `ARCHITECTURE.md` (new service, new tool, new OS, changed topology).
- Missing information: IPs, domain names, VM sizing, credentials. Do not invent values;
  use clearly marked placeholders (`CHANGE_ME`, `example.com`) and list them in your summary.
