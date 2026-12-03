#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
image=ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f

# A worktree's .git points outside the mounted directory, so the scan would see no
# history and pass without scanning anything: refuse to run from one.
if [ ! -d .git ]; then
    printf '%s\n' 'Run from a full clone: .git is not a directory here, so no history would be scanned' >&2
    exit 1
fi
log=$(mktemp)
trap 'rm -f "$log"' EXIT
docker run --rm --network none \
    --env GIT_CONFIG_COUNT=1 \
    --env GIT_CONFIG_KEY_0=safe.directory \
    --env GIT_CONFIG_VALUE_0=/repo \
    --volume "$PWD:/repo:ro" \
    "$image" git --no-banner --no-color --redact=100 --log-opts=--all \
    --gitleaks-ignore-path=/repo/.gitleaksignore /repo >"$log" 2>&1 || scan=$?
cat "$log"
if [ "${scan:-0}" -ne 0 ]; then
    exit "$scan"
fi
scanned=$(sed -n 's/.* \([0-9][0-9]*\) commits scanned.*/\1/p' "$log" | tail -n 1)
if [ -z "$scanned" ] || [ "$scanned" -eq 0 ]; then
    printf '%s\n' 'The history scan saw no commits; refusing to pass' >&2
    exit 1
fi

# Generate an invalid fixture at runtime so the repository never contains a token-shaped literal.
status=0
suffix=$(printf '%s' 'PN Sentinel synthetic scanner canary' | sha256sum | cut -c 1-36)
printf 'token = "gh%s_%s"\n' p "$suffix" |
    docker run --rm -i --network none "$image" stdin --no-banner --redact=100 --exit-code=23 ||
    status=$?
if [ "$status" -ne 23 ]; then
    printf 'Expected scanner canary exit 23, got %s\n' "$status" >&2
    exit 1
fi
printf '%s\n' 'PASS: the scanner rejected the synthetic canary'
