#!/bin/sh
# Local staging rehearsal (M7-04/05): the whole stack with HTTPS and sign-in on this
# machine, on loopback only. Development only: demo users, a local CA, PN_ENV=development.
#
#   scripts/staging-local.sh up      build, start, migrate and provision; print sign-in
#   scripts/staging-local.sh down    stop (keeps data); add -v to docker compose to wipe
#
# Secrets are generated under local-data/staging (git-ignored) and never printed except
# the demo users' passwords, once, to this terminal.
set -eu
cd "$(dirname "$0")/.."
# Its own project, so staging never touches the development stack's containers,
# database or volumes. PN_STAGING_PROJECT names another copy (one at a time per host:
# it publishes ports 8443 and 3000 on loopback).
project=${PN_STAGING_PROJECT:-pn-sentinel-staging}
compose() {
    docker compose -p "$project" -f compose.yaml -f infra/staging-local/compose.yaml "$@"
}
state=local-data/staging
issuer=https://idp.localhost:8443/dex

if [ "${1:-up}" = down ]; then
    compose down
    exit 0
fi

umask 077
mkdir -p "$state/api" local-data
# Containers read the files below through their bind mounts; on the host only you can.
chmod 0700 local-data
random() { openssl rand -hex 24; }
keep() { [ -s "$1" ] || random >"$1"; }
[ -s local-data/postgres-password ] || random >local-data/postgres-password
keep "$state/auth-password"
keep "$state/runtime-password"
keep "$state/oidc-client-secret"
keep "$state/lead-password"
keep "$state/reviewer-password"
cp "$state/oidc-client-secret" "$state/api/oidc-client-secret"
printf 'postgresql+psycopg://pn_auth_app:%s@db/pn_sentinel\n' "$(cat "$state/auth-password")" >"$state/api/auth-url"
printf 'postgresql+psycopg://pn_runtime_app:%s@db/pn_sentinel\n' "$(cat "$state/runtime-password")" >"$state/api/runtime-url"
printf 'postgresql+psycopg://pn_dev:%s@db/pn_sentinel\n' "$(cat local-data/postgres-password)" >"$state/admin-url"
# Containers read these as their own users; local-data (0700) keeps them private to you.
chmod 0755 "$state" "$state/api"
chmod 0644 "$state"/api/* local-data/postgres-password

# The password goes in on standard input, never as an argument (visible in ps).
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
  - id: pn-sentinel-local
    name: PN Sentinel (local)
    secret: $(cat "$state/oidc-client-secret")
    redirectURIs:
      - https://sentinel.localhost:8443/v1/auth/callback
enablePasswordDB: true
staticPasswords:
  - email: lead@pn.localhost
    username: Lena Lead
    userID: demo-lead
    hash: "$(hash "$state/lead-password")"
  - email: reviewer@pn.localhost
    username: Riya Reviewer
    userID: demo-reviewer
    hash: "$(hash "$state/reviewer-password")"
EOF
chmod 0644 "$state/dex.yaml"
cat >"$state/provision.json" <<EOF
{"organization": "Demo Assessments",
 "members": [
  {"issuer": "$issuer", "subject": "$(subject demo-lead)", "name": "Lena Lead", "role": "lead"},
  {"issuer": "$issuer", "subject": "$(subject demo-reviewer)", "name": "Riya Reviewer", "role": "reviewer"}
 ]}
EOF
chmod 0644 "$state/provision.json" "$state/admin-url"

if [ -n "${PN_BUILD_CA_FILE:-}" ]; then
    docker compose -p "$project" -f compose.yaml -f infra/staging-local/compose.yaml \
        -f infra/compose.proxy-ca.yaml build api web parser
else
    compose build api web parser
fi
compose up --detach --wait db caddy dex
# The API trusts the proxy's local CA for the identity provider: copy the public root
# certificate where the API can read it (it is not a secret).
for _ in 1 2 3 4 5 6 7 8 9 10; do
    if compose exec -T caddy cat /data/caddy/pki/authorities/local/root.crt \
        >"$state/api/caddy-root.crt" 2>/dev/null && [ -s "$state/api/caddy-root.crt" ]; then
        break
    fi
    sleep 2
done
chmod 0644 "$state/api/caddy-root.crt"

# Roles and logins (as the database owner), then migrations, then the demo tenant.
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
cat <<EOF

PN Sentinel local staging is running (development only).
  Open:      https://sentinel.localhost:8443  (accept the local certificate, or trust
             the CA in the caddy-data volume)
  Lead:      lead@pn.localhost      / $(cat "$state/lead-password")
  Reviewer:  reviewer@pn.localhost  / $(cat "$state/reviewer-password")
  Stop:      scripts/staging-local.sh down
EOF
