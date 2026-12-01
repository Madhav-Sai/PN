#!/bin/sh
# Build and start the parser service, then prove from inside and outside that it
# has no network, no host sockets, no privileges and a read-only root.
set -eu

cd "$(dirname "$0")/.."
project=pn-parser-check
compose="docker compose --project-name $project"
cleanup() { $compose down --volumes --timeout 5 >/dev/null 2>&1 || :; }
trap cleanup EXIT

$compose build parser >/dev/null
$compose up --detach --wait parser >/dev/null
container=$($compose ps -q parser)

inspect() { docker inspect --format "$1" "$container"; }
test "$(inspect '{{.HostConfig.NetworkMode}}')" = none
test "$(inspect '{{.HostConfig.Privileged}}')" = false
test "$(inspect '{{.HostConfig.ReadonlyRootfs}}')" = true
test "$(inspect '{{json .HostConfig.CapAdd}}')" = null
inspect '{{json .HostConfig.CapDrop}}' | grep -q '"ALL"'
inspect '{{json .HostConfig.SecurityOpt}}' | grep -q 'no-new-privileges:true'
test "$(inspect '{{.HostConfig.PidsLimit}}')" = 64
test "$(inspect '{{len .HostConfig.PortBindings}}')" = 0
# The only mount besides tmpfs is the named spool volume: no host paths, no sockets.
test "$(inspect '{{range .Mounts}}{{.Type}}:{{.Destination}} {{end}}')" = "volume:/spool "

docker exec -i "$container" python -E -s - <<'PY'
import os, socket, sys

failures = []

def expect(condition, message):
    if not condition:
        failures.append(message)

# Network: only loopback exists, and nothing outside can be reached or resolved.
interfaces = [line.split(":")[0].strip() for line in open("/proc/net/dev").readlines()[2:]]
expect(interfaces == ["lo"], f"unexpected interfaces {interfaces}")
for address in [("192.0.2.1", 80), ("1.1.1.1", 53), ("10.0.0.1", 5432)]:
    try:
        socket.create_connection(address, timeout=2).close()
        failures.append(f"connected to {address}")
    except OSError:
        pass
try:
    socket.getaddrinfo("example.com", 443)
    failures.append("DNS resolution succeeded")
except OSError:
    pass

# Host sockets and devices.
for path in ["/var/run/docker.sock", "/run/docker.sock", "/run/containerd/containerd.sock"]:
    expect(not os.path.exists(path), f"{path} is present")
sockets = [os.path.join(root, name) for root, _, names in os.walk("/run") for name in names]
expect(not any(p.endswith(".sock") for p in sockets), f"sockets under /run: {sockets}")

# Identity and privileges.
expect(os.getuid() == 10002 and os.getgid() == 10003, "not running as the parser user")
status = dict(line.split(":", 1) for line in open("/proc/self/status"))
expect(status["CapEff"].strip() == "0000000000000000", "effective capabilities present")
expect(status["CapBnd"].strip() == "0000000000000000", "bounding capabilities present")
expect(status["NoNewPrivs"].strip() == "1", "no_new_privs is not set")

# Filesystem: root read-only, scratch not executable.
for path in ["/app/escape", "/etc/escape", "/escape"]:
    try:
        open(path, "w").close()
        failures.append(f"wrote {path}")
    except OSError:
        pass
mounts = open("/proc/mounts").read()
tmp = [line for line in mounts.splitlines() if line.split()[1] == "/tmp"]
expect(tmp and "noexec" in tmp[0], "/tmp is executable")

if failures:
    print("FAIL:", *failures, sep="\n  ")
    sys.exit(1)
print("inside: network, sockets, privileges and filesystem denied")
PY

# End to end through the spool, as the API would submit it.
docker exec -i "$container" python -E -s - <<'PY'
import json, os, secrets, time
job = secrets.token_hex(16)
staging = f"/spool/in/.{job}"
os.mkdir(staging)
open(f"{staging}/input", "wb").write(b"line one\nline two\n")
open(f"{staging}/request.json", "w").write(json.dumps({"parser": "byte_summary"}))
os.rename(staging, f"/spool/in/{job}")
for _ in range(100):
    path = f"/spool/out/{job}/result.json"
    if os.path.exists(path):
        result = json.load(open(path))
        assert result["status"] == "completed", result
        assert result["output"]["lines"] == 2, result
        print("spool: job parsed inside the isolated worker")
        break
    time.sleep(0.1)
else:
    raise SystemExit("worker did not publish a result")
PY
printf '%s\n' 'PASS: parser worker is isolated (no network, host sockets, privileges or writable root)'
