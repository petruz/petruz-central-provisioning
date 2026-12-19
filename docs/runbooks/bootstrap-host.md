# Runbook: bootstrap a new VM

Brings a fresh Debian 13 VM under Ansible. Ansible first connects as `bootstrap_initial_user`
(per environment in `group_vars`): `root`, or an existing user with NOPASSWD sudo. On `test` it is `test`.
Rehearse on `test` first. Status: tested on `test` (test-edge, test-db, test-apps) on 2026-12-03; run on `prod` (prod-edge, prod-db, prod-apps, initial user `petruz`) on 2026-12-19.

## Prerequisites

- `make setup` done; `bootstrap_admin_user` and `bootstrap_admin_ssh_keys` set in
  `inventories/<env>/group_vars/all/main.yml` (no `CHANGE_ME` left).
- The VM is in `inventories/<env>/hosts.yml` with its static IP.
- Your SSH key works for `bootstrap_initial_user` on the VM, and the host key is in `~/.ssh/known_hosts`:

```bash
ssh test@192.168.13.101 true      # accept the host key once, after checking it on the Proxmox console
```

- `bootstrap_admin_ssh_keys` **replaces** the admin user's `authorized_keys`: list every key you still need.

## Steps

```bash
make bootstrap ENV=test LIMIT=test-db EXTRA="--check --diff"   # optional preview
make bootstrap ENV=test LIMIT=test-db   # admin user, keys, sudo; then root + password SSH are disabled
make check ENV=test LIMIT=test-db       # dry run of site.yml as the admin user
make apply ENV=test LIMIT=test-db       # common role
make apply ENV=test LIMIT=test-db       # second run must report changed=0
```

If `bootstrap_initial_user` is `root`, re-run bootstrap after root login is disabled with:

```bash
make bootstrap ENV=test LIMIT=test-db EXTRA="-e bootstrap_initial_user=<admin user>"
```

## If you are locked out

The bootstrap role checks key login + sudo for the admin user before disabling root login,
and `common` refuses to run with an empty `common_ssh_allowed_cidrs`. If SSH still fails:

1. Open the VM console in Proxmox and log in locally (the admin user's password is kept unless
   `bootstrap_admin_password_lock: true`).
2. `nft delete table inet homelab` (firewall) or remove
   `/etc/ssh/sshd_config.d/00-homelab-hardening.conf` and `systemctl reload ssh` (sshd).
3. Fix the inventory values and re-run.
