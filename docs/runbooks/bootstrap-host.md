# Runbook: bootstrap a new VM

Brings a fresh Debian 13 VM (cloned from the template, root SSH key login) under Ansible.
Rehearse on `test` first. Status: **not yet tested on `test`** (phase 1 in progress).

## Prerequisites

- `make setup` done; `bootstrap_admin_user` and `bootstrap_admin_ssh_keys` set in
  `inventories/<env>/group_vars/all/main.yml` (no `CHANGE_ME` left).
- The VM is in `inventories/<env>/hosts.yml` with its static IP.
- Your SSH key works for root on the VM, and the host key is in `~/.ssh/known_hosts`:

```bash
ssh root@192.168.13.101 true      # accept the host key once, after checking it on the Proxmox console
```

## Steps

```bash
make bootstrap ENV=test LIMIT=test-db   # admin user, keys, sudo; then root + password SSH are disabled
make check ENV=test LIMIT=test-db       # dry run of site.yml as the admin user
make apply ENV=test LIMIT=test-db       # common role
make apply ENV=test LIMIT=test-db       # second run must report changed=0
```

Re-running bootstrap after root login is disabled:

```bash
make bootstrap ENV=test LIMIT=test-db EXTRA="-e bootstrap_initial_user=<admin user>"
```

## If you are locked out

The bootstrap role checks key login + sudo for the admin user before disabling root login,
and `common` refuses to run with an empty `common_ssh_allowed_cidrs`. If SSH still fails:

1. Open the VM console in Proxmox and log in locally.
2. `nft delete table inet homelab` (firewall) or remove
   `/etc/ssh/sshd_config.d/00-homelab-hardening.conf` and `systemctl reload ssh` (sshd).
3. Fix the inventory values and re-run.
