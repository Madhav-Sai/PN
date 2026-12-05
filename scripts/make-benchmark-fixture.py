#!/usr/bin/env python3
"""Generate the synthetic benchmark Nmap fixtures (M7-11, P-14; deterministic).

    python3 scripts/make-benchmark-fixture.py > fixtures/benchmark/v1/imports/nmap-250.xml
    python3 scripts/make-benchmark-fixture.py --assets 1200 > nmap-1200.xml
    python3 scripts/make-benchmark-fixture.py --assets 5000 > nmap-5000.xml

Up to 250 assets use 192.0.2.0/24; larger sets use the IPv6 documentation range
2001:db8::/32, so every address stays synthetic. The 250-asset output is unchanged.

Hosts 192.0.2.1-192.0.2.250 (documentation range); each has 2-7 open or closed
ports picked from common services by a fixed pseudo-random sequence, so every run
writes identical bytes.
"""

import random
import sys

SERVICES = [
    (22, "ssh"),
    (25, "smtp"),
    (53, "domain"),
    (80, "http"),
    (110, "pop3"),
    (135, "msrpc"),
    (139, "netbios-ssn"),
    (143, "imap"),
    (389, "ldap"),
    (443, "https"),
    (445, "microsoft-ds"),
    (636, "ldapssl"),
    (1433, "ms-sql-s"),
    (3306, "mysql"),
    (3389, "ms-wbt-server"),
    (5432, "postgresql"),
    (5985, "wsman"),
    (8080, "http-proxy"),
    (8443, "https-alt"),
]
START = 1768471200


def address(host: int, total: int) -> tuple[str, str]:
    if total <= 250:
        return f"192.0.2.{host}", "ipv4"
    return f"2001:db8::{host:x}", "ipv6"


def main() -> None:
    total = 250
    if len(sys.argv) == 3 and sys.argv[1] == "--assets":
        total = int(sys.argv[2])
    if not 1 <= total <= 65_000:
        raise SystemExit("--assets must be between 1 and 65000")
    rng = random.Random(20260115)
    out = sys.stdout
    out.write('<?xml version="1.0" encoding="UTF-8"?>\n')
    out.write(
        "<!-- Synthetic benchmark fixture (M7-11); documentation addresses only. -->\n"
    )
    out.write(
        '<nmaprun scanner="nmap" args="nmap -sV -oX - '
        + ("192.0.2.0/24" if total <= 250 else "2001:db8::/32")
        + f'" start="{START}"'
        ' version="7.95" xmloutputversion="1.05">\n'
    )
    for host in range(1, total + 1):
        ip, kind = address(host, total)
        began = START + host
        out.write(
            f'<host starttime="{began}" endtime="{began + 30}">'
            '<status state="up" reason="syn-ack"/>'
            f'<address addr="{ip}" addrtype="{kind}"/>'
            f'<hostnames><hostname name="host{host:03d}.example.test" type="PTR"/>'
            "</hostnames><ports>"
        )
        for port, name in sorted(rng.sample(SERVICES, rng.randint(2, 7))):
            state = "open" if rng.random() < 0.85 else "closed"
            out.write(
                f'<port protocol="tcp" portid="{port}"><state state="{state}" '
                f'reason="syn-ack"/><service name="{name}" method="probed" conf="10"/>'
                "</port>"
            )
        out.write("</ports></host>\n")
    out.write(
        '<runstats><finished time="1768472000" exit="success"/></runstats></nmaprun>\n'
    )


if __name__ == "__main__":
    main()
