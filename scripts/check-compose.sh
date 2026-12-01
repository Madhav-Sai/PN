#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
web_port=${PN_WEB_PORT:-3000}

for service in api db web; do
    container=$(docker compose ps -q "$service")
    test -n "$container"
    test "$(docker inspect --format '{{.State.Health.Status}}' "$container")" = healthy
done
for service in api db; do
    container=$(docker compose ps -q "$service")
    test "$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$container")" = 0
done
test "$(docker compose port web 3000)" = "127.0.0.1:$web_port"
html=$(curl --fail --silent --show-error "http://127.0.0.1:$web_port/")
printf '%s\n' "$html" | grep -q 'PN Sentinel'
printf '%s\n' 'PASS: all services healthy and only the loopback web port is published'
