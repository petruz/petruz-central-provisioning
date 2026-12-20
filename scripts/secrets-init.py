#!/usr/bin/env python3
"""Create or complete inventories/<env>/group_vars/all/secrets.sops.yml.

- Random secrets (database passwords, Authelia/Grafana keys, OIDC secrets, the
  OIDC signing key) are generated here and go straight into the encrypted file.
  They are never printed or written to disk in plain text.
- Secrets that come from the human's accounts or must be remembered get a
  "CHANGE_ME" placeholder; fill them with `sops edit` (see SECRETS.md).
  `make check`/`make apply` refuse to run while any placeholder is left.
- Keys that already exist are never touched, so running it again is safe.
  The file is never decrypted: key names are readable in SOPS files.

Usage: scripts/secrets-init.py <env>   (via `make secrets-init ENV=<env>`)
"""
import json
import secrets
import subprocess
import sys
from pathlib import Path

import yaml

PLACEHOLDER = "CHANGE_ME"


def hex_secret(nbytes):
    return lambda: secrets.token_hex(nbytes)


def rsa_key():
    # Private key in PEM on stdout of openssl; captured, never shown.
    return subprocess.run(
        ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
        check=True, capture_output=True, text=True,
    ).stdout


# Generated: nobody needs to know these values.
RANDOM = {
    "postgres_password_vaultwarden": hex_secret(32),
    "postgres_password_mealie": hex_secret(32),
    "postgres_password_authelia": hex_secret(32),
    "postgres_password_grafana": hex_secret(32),
    "postgres_password_homeassistant": hex_secret(32),
    "postgres_password_grafana_ha_ro": hex_secret(32),
    "grafana_secret_key": hex_secret(32),
    "grafana_admin_password": hex_secret(24),
    "authelia_jwt_secret": hex_secret(48),
    "authelia_session_secret": hex_secret(48),
    "authelia_storage_encryption_key": hex_secret(48),
    "authelia_oidc_hmac_secret": hex_secret(48),
    "authelia_oidc_jwks_key": rsa_key,
    "mealie_oidc_client_secret": hex_secret(32),
    "grafana_oidc_client_secret": hex_secret(32),
    "trilium_oidc_client_secret": hex_secret(32),
}


def human_placeholders(hosts):
    """Secrets set by the human, with the structure the roles expect."""
    jobs = ["restic_backup", "restic_prune", "restic_check"]
    return {
        "restic_password": PLACEHOLDER,
        "rclone_gdrive_config": PLACEHOLDER,
        "healthchecks_urls": {
            host: {job: PLACEHOLDER for job in (["postgres_dump"] if group == "db" else []) + jobs}
            for group, host in hosts
        },
        "caddy_origin_cert": PLACEHOLDER,
        "caddy_origin_key": PLACEHOLDER,
        "vaultwarden_admin_token": PLACEHOLDER,
        "authelia_users": {
            PLACEHOLDER: {
                "displayname": PLACEHOLDER,
                "email": PLACEHOLDER,
                "password": PLACEHOLDER,
                "groups": ["admins"],
            }
        },
    }


def inventory_hosts(env):
    """(group, host) for the hosts Ansible manages (edge, db, apps)."""
    inv = yaml.safe_load(Path(f"inventories/{env}/hosts.yml").read_text(encoding="utf-8"))
    children = inv["all"]["children"]
    hosts = [(group, host) for group in ("db", "apps", "edge")
             for host in (children.get(group, {}).get("hosts") or {})]
    bad = [h for _, h in hosts if PLACEHOLDER in h]
    if bad:
        sys.exit(f"Set the real host names in inventories/{env}/hosts.yml first: {', '.join(bad)}")
    return hosts


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    env = sys.argv[1]
    target = Path(f"inventories/{env}/group_vars/all/secrets.sops.yml")
    human = human_placeholders(inventory_hosts(env))

    if not target.exists():
        data = {name: gen() for name, gen in RANDOM.items()} | human
        # Plain text only goes through a pipe into sops, never to disk.
        subprocess.run(
            ["sops", "encrypt", "--filename-override", str(target), "--output", str(target)],
            input=yaml.safe_dump(data, sort_keys=False, width=1000), text=True, check=True,
        )
        print(f"Created {target}")
        print("Generated:", ", ".join(RANDOM))
        print("To fill in (sops edit):", ", ".join(human))
        return

    existing = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    added_random, added_human = [], []
    for name, value in [(n, g) for n, g in RANDOM.items()] + list(human.items()):
        if name in existing:
            continue
        if name in RANDOM:
            value, added = value(), added_random
        else:
            added = added_human
        subprocess.run(
            ["sops", "set", "--value-stdin", str(target), json.dumps([name])],
            input=json.dumps(value), text=True, check=True,
        )
        added.append(name)
    print(f"Updated {target}" if added_random or added_human else f"{target}: nothing missing")
    if added_random:
        print("Generated:", ", ".join(added_random))
    if added_human:
        print("To fill in (sops edit):", ", ".join(added_human))


if __name__ == "__main__":
    main()
