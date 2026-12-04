# Developer setup

Use a POSIX shell on Linux, macOS or WSL with Docker Compose v2. The verified setup used Python 3.13.18, uv 0.13.9, Node 24.22.3, npm 11.19.1 and Docker Compose 2.40.3. The project records its runtime versions in `.python-version` and `.node-version` and resolves dependencies from the committed locks.

## Clean checkout and checks

```sh
git clone https://github.com/Madhav-Sai/PN.git
cd PN
python3 design/verify_blueprint.py
uv sync --locked
npm --prefix apps/web ci
scripts/check.sh
scripts/check-db.sh
NEXT_TELEMETRY_DISABLED=1 npm --prefix apps/web run build
scripts/check-secrets.sh
```

The verifier checks the archived blueprint. `scripts/check.sh` checks the live backlog, lint, types and tests. The secret scanner reads local Git history and generates a synthetic test value at runtime. A successful scan reports zero matches in history and one expected match in the canary.

`scripts/check-db.sh` starts a disposable PostgreSQL container on a dynamically assigned loopback port, runs the database integration tests and removes the container. The development database volume is separate.

`scripts/check-parser-isolation.sh` builds and starts the parser worker on its own. It checks from outside (no network mode, no added capabilities, read-only root, only the spool volume mounted) and from inside (only loopback, no reachable or resolvable hosts, no host sockets, no capabilities, `no_new_privs`, non-executable `/tmp`). It then parses one job through the spool.

## Database migrations

On the intended private PostgreSQL instance, have the database administrator run `infra/postgres/bootstrap-roles.sql` with `psql`. It provisions the `sentinel_auth`, `sentinel_runtime` and `sentinel_worker` role groups. Each analysis worker gets its own login in `sentinel_worker`, registered by the operator in `sentinel.workers` (`INSERT INTO sentinel.workers (name, login) VALUES ('worker-1', '<login>')`); workers act only through the lease functions and cannot read tenant tables. Use separate login roles for these groups and dedicated credentials for migrations. The application pools check that their login belongs to the intended group and lacks elevated privileges and schema ownership.

Set `DATABASE_URL_FILE` to a restricted file containing the migration `postgresql+psycopg` URL while running `uv run --locked alembic upgrade head` from the repository root. Check the applied revision with `uv run --locked alembic current`. Validate any downgrade in the disposable test database before operating on a database with retained data.

## Local development processes

In separate shells from the checkout root:

```sh
uv run --locked uvicorn apps.api.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

```sh
NEXT_TELEMETRY_DISABLED=1 npm --prefix apps/web run dev
```

The API returns `{"status":"ok"}` at `/health/live`. The web shell is at `http://127.0.0.1:3000` on the development host. Use the ports printed by the processes if they differ.

## Authentication configuration

Configure a private HTTPS origin for `PUBLIC_BASE_URL` and register its `/v1/auth/callback` URL with the intended OIDC provider. Set `OIDC_ISSUER`, `OIDC_AUTHORIZATION_ENDPOINT`, `OIDC_TOKEN_ENDPOINT` and `OIDC_JWKS_URI` from that provider's verified configuration. The client uses authorization code with S256 PKCE, RS256 ID tokens and `client_secret_basic`. Supply `OIDC_CLIENT_ID` and a restricted `OIDC_CLIENT_SECRET_FILE`. Apply the migrations and use `AUTH_DATABASE_URL_FILE` for the `sentinel_auth` login and `DATABASE_URL_FILE` for the `sentinel_runtime` login when running the API.

Provision the user's exact issuer and subject in `sentinel.users` through a trusted administration path. Authentication grants an identity. Membership and tenant authorization are separate checks. Browser sessions use Secure cookies and require HTTPS. POST logout requires the configured origin and the `X-CSRF-Token` header with the CSRF cookie value. Keep access logging of callback query strings disabled throughout the ingress path.

An unset `OIDC_ISSUER` leaves the API health route available and authentication disabled. The integration suite exercises the real protocol and session database with a synthetic signed issuer. Verify the actual deployment provider before enabling authentication outside development.

## Compose development stack

From the checkout root, generate a per-checkout PostgreSQL password and wait for healthy services.

```sh
(umask 077; mkdir -p local-data; test -f local-data/postgres-password || openssl rand -hex 32 > local-data/postgres-password)
docker compose up --build --detach --wait
scripts/check-compose.sh
```

Compose publishes the web service on loopback. Set `PN_WEB_PORT` consistently for startup and checks to use another host port. Run `docker compose down` to stop the stack and keep its named volume and password file.

If a managed environment supplies a proxy CA, mount its certificate during the build with the optional Compose override. Use the environment's actual certificate path. For Codex Cloud it is available as `CODEX_PROXY_CERT`.

```sh
PN_BUILD_CA_FILE="$CODEX_PROXY_CERT" docker compose \
  -f compose.yaml -f infra/compose.proxy-ca.yaml build api web
docker compose up --detach --wait
scripts/check-compose.sh
```

## Work on a task

Use [the backlog](../planning/BACKLOG.csv), [progress tracker](../planning/PROGRESS.md) and [Git workflow](../planning/GIT-WORKFLOW.md). Record architectural changes with the [ADR template](adr/TEMPLATE.md). Use the [versioned synthetic fixture](../fixtures/network/v1/README.md) when developing import or review features.

The engagement draft API accepts `POST /v1/engagements` with `{"name":"Synthetic review","assessment_type":"network"}`. Supply the selected organization in `X-Organization-ID`, a per-operation `Idempotency-Key` and the same trusted origin and CSRF header used for logout. The caller needs an active lead membership. Follow the response's `Location` with the same organization header to read the draft. The draft remains inactive pending scope authorization.

Create a scope draft with `POST /v1/engagements/{id}/scope-revisions` and the same organization, idempotency and CSRF headers. Include `authorization_reference`, `emergency_contact`, timezone-aware `starts_at` and `expires_at`, `targets`, optional `exclusions`, `allowed_activities` and `retention_days`. Classification defaults to confidential. Targets are normalized without network access. The API assigns a revision number and returns the digest of the canonical snapshot. Changing the scope creates a new revision.

## Local staging rehearsal (full stack with sign-in)

`scripts/staging-local.sh up` builds the images and starts the whole stack on this machine, loopback only:
- Caddy for HTTPS, with its own local CA;
- a Dex identity provider with two demo users;
- PostgreSQL with dedicated auth and runtime logins;
- the migrations and a provisioned "Demo Assessments" organization (lead and reviewer);
- the API, parser and web app.

It prints the sign-in address (`https://sentinel.localhost:8443`) and the demo passwords. Secrets are generated under `local-data/staging/`, which git ignores. Behind a TLS-intercepting proxy, set `PN_BUILD_CA_FILE` to its CA certificate for the build. `node apps/web/e2e/staging-smoke.mjs` signs in through Dex and runs a real engagement end to end. Stop the stack with `scripts/staging-local.sh down`.

This is development only (`PN_ENV=development`). Production refuses `.localhost` origins, development credentials and secrets passed as plain variables (see `apps/api/config.py`). To give real people access, an operator runs `python -m apps.api.admin provision spec.json` with the migration login. Sign-in never creates users.
