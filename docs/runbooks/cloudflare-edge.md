# Runbook: Cloudflare and router setup for `edge`

One-time setup per environment, done by the human in the Cloudflare dashboard and on the router.
Values for `test` are shown; prod uses the names without `-test` and port 443 (`homelab_public_urls`).

## 1. Origin CA certificate (once per domain)

Cloudflare dashboard > the domain > SSL/TLS > Origin Server > **Create Certificate**:
key type **ECC** (not RSA-2048), hostnames `petruz-central.it` and `*.petruz-central.it`, validity 15 years, format PEM.
Save the certificate and the private key to two files **outside the repo** (the key is shown only once),
then store them in SOPS and delete the files:

```bash
F=inventories/test/group_vars/all/secrets.sops.yml
python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))' < ~/origin.pem | mise exec -- sops set --value-stdin $F '["caddy_origin_cert"]'
python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))' < ~/origin.key | mise exec -- sops set --value-stdin $F '["caddy_origin_key"]'
rm ~/origin.pem ~/origin.key
```

Each environment has its own SOPS file: create a separate certificate for prod.

## 2. SSL mode

SSL/TLS > Overview: **Full (strict)**. Edge Certificates: "Always Use HTTPS" on (Caddy does not listen on
port 80).

## 3. DNS records

Proxied (orange cloud) records to the home public IP, one per `homelab_public_urls` entry, e.g. `A`
records or `CNAME`s to an existing record that tracks the IP:
`auth-test`, `vault-test`, `recipes-test`, `grafana-test`.

## 4. Router port forward

| Environment | Public port (TCP) | Target               |
|-------------|-------------------|----------------------|
| test        | 8443              | `192.168.13.100:443` |
| prod        | 443               | prod `edge`:443      |

Cloudflare only proxies HTTPS on certain ports; 8443 is one of them. The `edge` firewall accepts only
Cloudflare's ranges and the LAN (`cloudflare_ip_ranges` in `inventories/<env>/group_vars/edge`; check
https://www.cloudflare.com/ips/ now and then and update both inventories).

## 5. Verify

```bash
curl -sI https://vault-test.petruz-central.it:8443/alive          # 200, server: cloudflare
curl -sI https://recipes-test.petruz-central.it:8443/ | grep -i location   # redirect to auth-test...:8443
```

From the LAN, bypassing Cloudflare (certificate is only trusted by Cloudflare, hence `-k`):

```bash
curl -sk --resolve vault-test.petruz-central.it:443:192.168.13.100 https://vault-test.petruz-central.it/alive
```
