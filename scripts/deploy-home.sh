#!/bin/sh
# Deploy PN Sentinel on the owner's home server (M7-04/05). Production mode, private
# ingress only. Run from the checkout in a Linux shell with Docker (on Windows: the
# WSL Ubuntu shell with Docker Desktop's WSL integration).
#
#   PN_DOMAIN=<name> scripts/deploy-home.sh up      e.g. devil.tail1234.ts.net
#   PN_DOMAIN=<name> scripts/deploy-home.sh down    stop (keeps all data)
#   PN_DOMAIN=<name> scripts/deploy-home.sh check   production configuration, health
#
# The app listens on 127.0.0.1:8080 of this machine only; `tailscale serve` publishes
# it to your tailnet with a valid certificate (docs/deploy/HOME-SERVER.md).
#
# Creates three sign-in accounts (owner, lead, reviewer) with random passwords, kept
# in local-data/home/*-password, readable only by you. They are never printed: this
# script may run under an AI assistant, and its output would reach the model. Re-running
# `up` keeps every secret and all data, rebuilds the images and applies migrations:
# take a signed backup first (docs/operations/runbooks.md, section 3).
set -eu
cd "$(dirname "$0")/.."
: "${PN_DOMAIN:?set PN_DOMAIN to the address devices will use, e.g. devil.tail1234.ts.net}"
: "${PN_ORG:=PentestNotes}"
# The sign-in issuer is derived from this name and is part of every account's
# identity: refuse anything that is not a plain host name.
if ! printf '%s' "$PN_DOMAIN" | grep -Eq '^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$'; then
    echo "PN_DOMAIN must be a lower-case host name, e.g. devil.tail1234.ts.net" >&2
    exit 2
fi
export PN_DOMAIN
project=pn-sentinel-home
files="-f compose.yaml -f infra/home/compose.yaml"
# Test only: also publish the internal HTTPS site on loopback for a browser test.
if [ "${PN_HOME_TEST:-}" = 1 ]; then
    files="$files -f infra/home/compose.test.yaml"
fi
compose() {
    # shellcheck disable=SC2086
    docker compose -p "$project" $files "$@"
}
state=local-data/home
issuer="https://$PN_DOMAIN/dex"

case "${1:-up}" in
down)
    compose down
    exit 0
    ;;
check)
    compose exec -T api python -m apps.api.config
    compose exec -T api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=5).read().decode())"
    exit 0
    ;;
up) ;;
*)
    echo "usage: scripts/deploy-home.sh up|down|check" >&2
    exit 2
    ;;
esac

umask 077
mkdir -p "$state/api" local-data
chmod 0700 local-data
random() { openssl rand -hex 24; }
keep() { [ -s "$1" ] || random >"$1"; }
[ -s local-data/postgres-password ] || random >local-data/postgres-password
for name in auth runtime oidc-client-secret owner lead reviewer; do
    case "$name" in
    auth | runtime) keep "$state/$name-password" ;;
    oidc-client-secret) keep "$state/$name" ;;
    *) keep "$state/$name-password" ;;
    esac
done
cp "$state/oidc-client-secret" "$state/api/oidc-client-secret"
printf 'postgresql+psycopg://pn_auth_app:%s@db/pn_sentinel\n' "$(cat "$state/auth-password")" >"$state/api/auth-url"
printf 'postgresql+psycopg://pn_runtime_app:%s@db/pn_sentinel\n' "$(cat "$state/runtime-password")" >"$state/api/runtime-url"
printf 'postgresql+psycopg://pn_dev:%s@db/pn_sentinel\n' "$(cat local-data/postgres-password)" >"$state/admin-url"
# Containers read these through their bind mounts; local-data (0700) keeps them yours.
chmod 0755 "$state" "$state/api"
chmod 0644 "$state"/api/* local-data/postgres-password "$state/admin-url"

# Passwords go in on standard input, never as arguments (visible in ps).
hash() {
    docker run --rm -i caddy:2.8.4-alpine@sha256:af32e97399febea808609119bb21544d0265c58a02836576e32a2d082c262c17 \
        caddy hash-password <"$1" | tail -n 1
}
# Dex's subject for a static user: base64url(protobuf{1: user id, 2: "local"}).
subject() {
    python3 -c 'import base64,sys; u=sys.argv[1].encode(); c=b"local"
print(base64.urlsafe_b64encode(bytes([10,len(u)])+u+bytes([18,len(c)])+c).decode().rstrip("="))' "$1"
}
cat >"$state/dex.yaml" <<EOF
issuer: $issuer
storage:
  type: memory
web:
  http: 0.0.0.0:5556
oauth2:
  skipApprovalScreen: true
staticClients:
  - id: pn-sentinel
    name: PN Sentinel
    secret: $(cat "$state/oidc-client-secret")
    redirectURIs:
      - https://$PN_DOMAIN/v1/auth/callback
enablePasswordDB: true
staticPasswords:
  - email: owner@$PN_DOMAIN
    username: Owner
    userID: pn-owner
    hash: "$(hash "$state/owner-password")"
  - email: lead@$PN_DOMAIN
    username: Lead
    userID: pn-lead
    hash: "$(hash "$state/lead-password")"
  - email: reviewer@$PN_DOMAIN
    username: Reviewer
    userID: pn-reviewer
    hash: "$(hash "$state/reviewer-password")"
EOF
chmod 0644 "$state/dex.yaml"
cat >"$state/provision.json" <<EOF
{"organization": "$PN_ORG",
 "members": [
  {"issuer": "$issuer", "subject": "$(subject pn-owner)", "name": "Owner", "role": "owner"},
  {"issuer": "$issuer", "subject": "$(subject pn-lead)", "name": "Lead", "role": "lead"},
  {"issuer": "$issuer", "subject": "$(subject pn-reviewer)", "name": "Reviewer", "role": "reviewer"}
 ]}
EOF
chmod 0644 "$state/provision.json"

if [ -n "${PN_BUILD_CA_FILE:-}" ]; then  # Only behind a TLS-inspecting build proxy.
    # shellcheck disable=SC2086
    docker compose -p "$project" $files -f infra/compose.proxy-ca.yaml \
        build api web parser
else
    compose build api web parser
fi
compose up --detach --wait db caddy dex
for _ in 1 2 3 4 5 6 7 8 9 10; do
    if compose exec -T caddy cat /data/caddy/pki/authorities/local/root.crt \
        >"$state/api/caddy-root.crt" 2>/dev/null && [ -s "$state/api/caddy-root.crt" ]; then
        break
    fi
    sleep 2
done
chmod 0644 "$state/api/caddy-root.crt"

compose exec -T db psql -v ON_ERROR_STOP=1 -U pn_dev -d pn_sentinel <infra/postgres/bootstrap-roles.sql >/dev/null
compose exec -T db psql -v ON_ERROR_STOP=1 -U pn_dev -d pn_sentinel >/dev/null <<EOF
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'pn_auth_app') THEN
    CREATE ROLE pn_auth_app LOGIN IN ROLE sentinel_auth;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'pn_runtime_app') THEN
    CREATE ROLE pn_runtime_app LOGIN IN ROLE sentinel_runtime;
  END IF;
END \$\$;
ALTER ROLE pn_auth_app PASSWORD '$(cat "$state/auth-password")';
ALTER ROLE pn_runtime_app PASSWORD '$(cat "$state/runtime-password")';
EOF
admin() {
    compose run --rm --no-deps -T \
        -v "$PWD/$state:/run/admin:ro" -e DATABASE_URL_FILE=/run/admin/admin-url \
        api "$@"
}
admin alembic upgrade head
admin python -m apps.api.admin provision /run/admin/provision.json

compose up --detach --wait
compose exec -T api python -m apps.api.config
cat <<EOF

PN Sentinel is running in production mode on 127.0.0.1:8080 of this machine.
  Publish it to your tailnet (PowerShell on Windows, or any shell):
      tailscale serve --bg --https=443 http://127.0.0.1:8080
  Then open:  https://$PN_DOMAIN   from a device signed in to Tailscale
  Accounts:   owner@$PN_DOMAIN, lead@$PN_DOMAIN, reviewer@$PN_DOMAIN
  Passwords:  in $PWD/$state/owner-password, lead-password and reviewer-password
              (open them yourself; move them to a password manager)
EOF
