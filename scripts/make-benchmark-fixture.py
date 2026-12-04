#!/usr/bin/env python3
"""Generate the synthetic 250-asset Nmap fixture for M7-11 (deterministic).

    python3 scripts/make-benchmark-fixture.py > fixtures/benchmark/v1/imports/nmap-250.xml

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


def main() -> None:
    rng = random.Random(20260115)
    out = sys.stdout
    out.write('<?xml version="1.0" encoding="UTF-8"?>\n')
    out.write(
        "<!-- Synthetic benchmark fixture (M7-11); documentation addresses only. -->\n"
    )
    out.write(
        f'<nmaprun scanner="nmap" args="nmap -sV -oX - 192.0.2.0/24" start="{START}"'
        ' version="7.95" xmloutputversion="1.05">\n'
    )
    for host in range(1, 251):
        began = START + host
        out.write(
            f'<host starttime="{began}" endtime="{began + 30}">'
            '<status state="up" reason="syn-ack"/>'
            f'<address addr="192.0.2.{host}" addrtype="ipv4"/>'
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
