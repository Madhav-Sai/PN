"""Secret-shaped values are assembled at runtime so the repository holds no token literal."""

import hashlib

import pytest

from packages.domain.redaction import Action, redact, redact_text


def filler(seed: str, length: int, alphabet: str) -> str:
    digest = hashlib.sha512(seed.encode()).digest() * 8
    return "".join(alphabet[b % len(alphabet)] for b in digest[:length])


UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
MIXED = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
URLSAFE = MIXED + "-_"

AWS = "AK" + "IA" + filler("aws", 16, UPPER)
GITHUB = "gh" + "p_" + filler("gh", 36, MIXED)
SLACK = "xo" + "xb-" + filler("slack", 24, MIXED)
JWT = (
    ".".join(["ey" + "J" + filler(f"jwt{i}", 24, URLSAFE) for i in range(2)])
    + "."
    + filler("sig", 30, URLSAFE)
)
KEY_BODY = filler("pem", 64, MIXED)
PEM = (
    "-----BEGIN "
    + "RSA PRIVATE KEY-----\n"
    + KEY_BODY
    + "\n-----END "
    + "RSA PRIVATE KEY-----"
)
PASSWORD = filler("pw", 14, MIXED)
BEARER = filler("bearer", 40, URLSAFE)
RANDOM = filler("unknown", 48, MIXED)

SECRETS = [AWS, GITHUB, SLACK, JWT, KEY_BODY, PASSWORD, BEARER]


@pytest.mark.parametrize(
    ("line", "kind", "secret"),
    [
        (f"aws_key={AWS}", "aws_access_key_id", AWS),
        (f"git remote token {GITHUB}", "github_token", GITHUB),
        (f"slack: {SLACK}", "slack_token", SLACK),
        (f"Cookie set from {JWT}", "jwt", JWT),
        (PEM, "private_key", KEY_BODY),
        (f'password = "{PASSWORD}"', "assigned_secret", PASSWORD),
        (f"db_password: {PASSWORD}", "assigned_secret", PASSWORD),
        (f"export API_TOKEN={PASSWORD}", "assigned_secret", PASSWORD),
        (f"smtp.passwd={PASSWORD}", "assigned_secret", PASSWORD),
        (f'{{"client_secret": "{PASSWORD}"}}', "assigned_secret", PASSWORD),
        (f"Authorization: Bearer {BEARER}", "authorization_header", BEARER),
        (f"https://admin:{PASSWORD}@192.0.2.10/login", "url_credentials", PASSWORD),
    ],
)
def test_known_secret_formats_are_masked(line, kind, secret):
    result = redact_text(f"before\n{line}\nafter\n")
    assert secret not in result.text
    assert f"[REDACTED:{kind}]" in result.text
    assert result.text.startswith("before\n") and result.text.endswith("\nafter\n")
    masked = [h for h in result.hits if h.action is Action.MASKED]
    assert masked and masked[0].kind == kind and masked[0].line == 2
    assert all(secret not in str(value) for value in result.report().values())


def test_mixed_document_masks_everything_and_reports_without_values():
    document = "\n".join(
        [
            "Host 192.0.2.10 port 443 open",
            f"AWS_ACCESS_KEY_ID={AWS}",
            f"token: {GITHUB}",
            PEM,
            f"curl -H 'Authorization: Bearer {BEARER}' https://192.0.2.10/",
            "sha256 " + hashlib.sha256(b"x").hexdigest(),
        ]
    )
    result = redact(document.encode(), "text/plain")
    for secret in SECRETS[:2] + [KEY_BODY, BEARER]:
        assert secret not in result.text
    assert "Host 192.0.2.10 port 443 open" in result.text
    assert hashlib.sha256(b"x").hexdigest() in result.text  # Hashes are not secrets.
    report = result.report()
    assert report["masked"] >= 4 and report["ambiguous"] is False
    assert not any(secret in repr(report) for secret in SECRETS)


def test_a_value_is_counted_once_even_when_two_rules_apply():
    result = redact_text(f"token: {GITHUB}\napi_key = {AWS}\n")
    assert [(h.kind, h.line) for h in result.hits] == [
        ("github_token", 1),
        ("aws_access_key_id", 2),
    ]
    assert (
        result.text
        == "token: [REDACTED:github_token]\napi_key = [REDACTED:aws_access_key_id]\n"
    )


def test_unclassified_high_entropy_strings_are_flagged_not_guessed():
    result = redact_text(f"value {RANDOM} end")
    assert RANDOM in result.text
    assert result.ambiguous
    assert [h.kind for h in result.hits] == ["high_entropy_string"]
    assert result.hits[0].action is Action.FLAGGED


def test_ordinary_evidence_is_unchanged():
    text = "Nmap scan report for 192.0.2.10\n443/tcp open https Example Gateway 1.0\n"
    result = redact_text(text)
    assert result.text == text and result.hits == () and not result.ambiguous


@pytest.mark.parametrize(
    ("data", "media_type", "reason"),
    [
        (b"\x89PNG\r\n\x1a\n", "image/png", "binary_media_type"),
        (b"\xff\xfe", "text/plain", "undecodable_text"),
    ],
)
def test_unsupported_content_is_flagged(data, media_type, reason):
    result = redact(data, media_type)
    assert result.text is None
    assert result.ambiguous
    assert result.report()["unsupported"] == reason


def test_redaction_is_linear_on_hostile_input():
    import time

    hostile = (
        ("password=" + "a" * 5000 + " ") * 200
        + "-----BEGIN PRIVATE KEY-----"
        + "x" * 100000
    )
    started = time.monotonic()
    redact_text(hostile)
    assert time.monotonic() - started < 5


NT = filler("nt", 32, "0123456789abcdef")
LM = filler("lm", 32, "0123456789abcdef")
SPACED = "correct horse " + filler("spaced", 10, MIXED)


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        (f"Administrator:500:{LM}:{NT}:::", NT),
        (f"Administrator:500:{LM}:{NT}:::", LM),
        (f"<config><password>{PASSWORD}</password></config>", PASSWORD),
        (f'<ns:apiKey type="x">{PASSWORD}</ns:apiKey>', PASSWORD),
        (f'password = "{SPACED}"', SPACED),
        (f"password='{SPACED}'", SPACED),
        (f"password=ab;{PASSWORD}", PASSWORD),
        (f"password=ab,{PASSWORD}", PASSWORD),
        (f"username admin password 0 {PASSWORD}", PASSWORD),
        (f"username admin privilege 15 secret 5 $1${PASSWORD}", PASSWORD),
        (f"enable secret 5 $1${PASSWORD}", PASSWORD),
        (f"snmp-server community {PASSWORD} RO", PASSWORD),
        (f"Cookie: a=1; sessid={PASSWORD}", PASSWORD),
        (f"dbPassword={PASSWORD}", PASSWORD),
        (f"https://:{PASSWORD}@192.0.2.10/", PASSWORD),
        (f"mysql -h 192.0.2.10 -u root -p{PASSWORD} app", PASSWORD),
    ],
)
def test_review_finding_f2_formats_are_masked(line, secret):
    result = redact_text(line + "\n")
    assert secret not in result.text, line


def test_short_hex_runs_are_flagged_long_digests_kept():
    result = redact_text(f"api_value {NT}\nsha256 {hashlib.sha256(b'x').hexdigest()}\n")
    assert [h.kind for h in result.hits] == ["high_entropy_string"]
    assert result.ambiguous and result.hits[0].line == 1


def test_redaction_scales_linearly_with_many_hits():
    import time

    big = "".join(f"password={PASSWORD}{i}\n" for i in range(300_000))  # ~7 MB
    started = time.monotonic()
    result = redact_text(big)
    elapsed = time.monotonic() - started
    assert PASSWORD not in result.text
    assert len(result.hits) == 10_001  # Capped, with a too_many_hits flag.
    assert result.ambiguous
    assert elapsed < 30, elapsed
