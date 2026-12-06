"""Finding templates are reused across clients: no secrets, addresses or identifiers
(review 2026-12-06), without refusing ordinary technical text."""

import pytest

from apps.api.templates import TemplateBody, template_problem


def problem(summary: str) -> str | None:
    return template_problem(
        TemplateBody(title="Weak TLS", category="encryption", summary=summary)
    )


@pytest.mark.parametrize(
    ("summary", "code"),
    [
        ("Host 192.0.2.10 accepts SSLv3.", "contains_address"),
        ("Seen on 010.000.000.001.", "contains_address"),
        ("Link-local fe80::1 answered.", "contains_address"),
        ("Mapped ::ffff:a00:1 answered.", "contains_address"),
        ("Contact jdoe@client.example for access.", "contains_identifier"),
        ("Logged on as ACME\\jdoe.", "contains_identifier"),
        ("The portal.client.example host is affected.", "contains_identifier"),
        ("Found on client.com.", "contains_identifier"),
        ("Key AKIA" + "Q" * 16 + " was exposed.", "contains_secret"),
    ],
)
def test_client_specific_wording_is_refused(summary, code):
    assert problem(summary) == code


@pytest.mark.parametrize(
    "summary",
    [
        "TLS 1.0 and 1.1 are accepted; use TLS 1.2 or 1.3.",
        "The banner shows OpenSSH 8.9p1 at 12:30:45 with ratio 1:2:3.",
        "config.php and web.xml are readable.",
        "See https://cheatsheetseries.owasp.org and cwe.mitre.org for guidance.",
        "e.g. the service answers with CVE-2024-1234 details.",
    ],
)
def test_ordinary_technical_wording_is_kept(summary):
    assert problem(summary) is None
