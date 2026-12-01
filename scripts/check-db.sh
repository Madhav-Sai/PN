#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
test_dir=$(mktemp -d)
container=
cleanup() {
    if [ -n "$container" ]; then
        docker stop --time 5 "$container" >/dev/null 2>&1 || :
    fi
    rm -r -- "$test_dir"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
umask 077

image=$(docker compose config --format json |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["db"]["image"])')
openssl rand -hex 32 > "$test_dir/password"
container=$(docker run --detach --rm \
    --publish 127.0.0.1::5432 \
    --env POSTGRES_DB=pn_test --env POSTGRES_USER=pn_test \
    --env POSTGRES_PASSWORD_FILE=/run/test-password \
    --mount "type=bind,source=$test_dir/password,target=/run/test-password,readonly" \
    "$image")
remaining=30
until docker exec "$container" pg_isready --quiet --host 127.0.0.1 --dbname pn_test; do
    remaining=$((remaining - 1))
    if [ "$remaining" -eq 0 ]; then
        printf '%s\n' 'Disposable PostgreSQL did not become ready' >&2
        exit 1
    fi
    sleep 1
done

docker exec -i "$container" psql --quiet --username pn_test --dbname pn_test \
    --set ON_ERROR_STOP=1 < infra/postgres/bootstrap-roles.sql

binding=$(docker port "$container" 5432/tcp)
port=${binding##*:}
printf 'postgresql+psycopg://pn_test:%s@127.0.0.1:%s/pn_test\n' \
    "$(cat "$test_dir/password")" "$port" > "$test_dir/database-url"
unset DATABASE_URL
DATABASE_URL_FILE="$test_dir/database-url" uv run --locked pytest integration_tests "$@"
