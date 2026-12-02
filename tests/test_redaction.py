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


AES = filler("aes", 64, "0123456789abcdef")
LONGHEX = filler("hex", 48, "0123456789abcdef")


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        (f"nxc smb 192.0.2.10 -u admin -p '{PASSWORD}'", PASSWORD),
        (f"crackmapexec winrm 192.0.2.10 -u admin -p {PASSWORD}", PASSWORD),
        (f"psexec.py CORP/admin:{PASSWORD}@192.0.2.10", PASSWORD),
        (f"smbclient //192.0.2.10/c$ -U admin%{PASSWORD}", PASSWORD),
        (f"xfreerdp /v:192.0.2.10 /u:admin /p:{PASSWORD}", PASSWORD),
        (f"sshpass -p {PASSWORD} ssh admin@192.0.2.10", PASSWORD),
        (f"ldapsearch -x -H ldap://192.0.2.10 -D cn=admin -w {PASSWORD}", PASSWORD),
        (f"redis-cli -h 192.0.2.10 -a {PASSWORD}", PASSWORD),
        (f"snmpwalk -v2c -c {PASSWORD} 192.0.2.10", PASSWORD),
        (f'<add key="DbPassword" value="{SPACED}" />', SPACED),
        (f"<password><![CDATA[{SPACED}]]></password>", SPACED),
        (f"<Password><Value>{PASSWORD}</Value></Password>", PASSWORD),
        (f"tacacs-server key 7 {PASSWORD}", PASSWORD),
        (f"radius-server key {PASSWORD}", PASSWORD),
        (f"admin:$apr1${PASSWORD}", PASSWORD),
        (f"CORP\\\\admin:aes256-cts-hmac-sha1-96:{AES}", AES),
        (f"SMB 192.0.2.10 445 DC [+] Administrator:500:{LM}:{NT}:::", NT),
    ],
)
def test_third_review_formats_are_masked(line, secret):
    result = redact_text(line + "\n")
    assert secret not in result.text, line


def test_other_long_hex_runs_are_flagged():
    result = redact_text(f"blob {LONGHEX}\n")
    assert result.ambiguous and [h.kind for h in result.hits] == ["high_entropy_string"]


def test_unterminated_private_key_headers_stay_fast():
    import time

    hostile = "-----BEGIN RSA PRIVATE KEY-----\n" * 120_000  # About 4 MB, never closed.
    started = time.monotonic()
    redact_text(hostile)
    assert time.monotonic() - started < 5
    closed = redact_text("x\n" + PEM + "\ny\n")
    assert KEY_BODY not in closed.text and "[REDACTED:private_key]" in closed.text
    assert [(h.kind, h.line) for h in closed.hits] == [("private_key", 2)]


SNMP_AUTH = filler("snmp-auth", 14, MIXED)
SNMP_PRIV = filler("snmp-priv", 14, MIXED)
TYPE7 = filler("type7", 12, "0123456789ABCDEF")
PHRASE = " ".join(filler(f"word{i}", 7, MIXED.lower()) for i in range(4))
GOOGLE = "AI" + "za" + filler("google", 35, URLSAFE)
STRIPE = "sk" + "_live_" + filler("stripe", 24, MIXED)
HEX16 = filler("chal", 16, "0123456789abcdef")
HEX32 = filler("resp", 32, "0123456789abcdef")
PGP = (
    "-----BEGIN PGP "
    + "PRIVATE KEY BLOCK-----\n"
    + KEY_BODY
    + "\n-----END PGP "
    + "PRIVATE KEY BLOCK-----"
)


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        (f"line vty 0 4\n password 7 {TYPE7}", TYPE7),
        (f"line con 0\n password 0 {PASSWORD}", PASSWORD),
        (f"curl -u admin:{PASSWORD} https://192.0.2.10/", PASSWORD),
        (f"curl --user 'admin:{PASSWORD}' https://192.0.2.10/", PASSWORD),
        (f"psexec \\\\192.0.2.10 -u admin -p {PASSWORD} cmd", PASSWORD),
        (f"sqlcmd -S 192.0.2.10 -U sa -P {PASSWORD}", PASSWORD),
        (f"net use \\\\192.0.2.10\\c$ /user:CORP\\admin {PASSWORD}", PASSWORD),
        (f"net use Z: \\\\192.0.2.10\\c$ {PASSWORD} /user:CORP\\admin", PASSWORD),
        (f"snmp-server user u g v3 auth sha {SNMP_AUTH} priv aes 128 x", SNMP_AUTH),
        (f"snmp-server user u g v3 auth sha x priv aes 128 {SNMP_PRIV}", SNMP_PRIV),
        (f"password: {PHRASE}", PHRASE.split()[-1]),
        ("password: abc", "abc"),
        (f"password={PASSWORD[:4]}&{PASSWORD[4:]}", PASSWORD[4:]),
        (f"db_password={PASSWORD[:4]}<{PASSWORD[4:]}>", PASSWORD[4:]),
        (f"password=[{PASSWORD}]", PASSWORD),
        (f'password="[REDACTED:x] {PASSWORD}"', PASSWORD),
        (f"<password>[REDACTED:x] {PASSWORD}</password>", PASSWORD),
        (f"$krb5tgs$23$*svc$CORP$cifs/host*${HEX32}${HEX32}", HEX32),
        (f"$krb5asrep$23$user@CORP:{HEX32}${HEX32}", HEX32),
        (f"admin::CORP:{HEX16}:{HEX32.upper()}:{HEX32}", HEX32),
        (PGP, KEY_BODY),
        (f"maps key {GOOGLE}", GOOGLE),
        (f"billing {STRIPE}", STRIPE),
    ],
)
def test_sixth_review_formats_are_masked(line, secret):
    result = redact_text(line + "\n")
    assert secret not in result.text, line


def test_a_secret_keyword_no_rule_understood_is_flagged():
    result = redact_text("the password is in the vault\nnothing here\n")
    assert result.ambiguous
    assert [(h.kind, h.line) for h in result.hits] == [("unmasked_secret_keyword", 1)]
    # A masked line is not flagged again, and our own exact mask is left alone.
    masked = redact_text("password: [REDACTED:assigned_secret]\n")
    assert masked.hits == () and not masked.ambiguous


def test_masking_keeps_the_rest_of_a_json_line():
    result = redact_text(f'{{"password": "{PASSWORD}", "user": "alice"}}\n')
    assert (
        result.text == '{"password": "[REDACTED:assigned_secret]", "user": "alice"}\n'
    )


def test_too_large_content_is_not_redacted_inline():
    from packages.domain.redaction import MAX_REDACTION_BYTES

    result = redact(b"a" * (MAX_REDACTION_BYTES + 1), "text/plain")
    assert result.text is None and result.report()["unsupported"] == "too_large"


def test_the_version_changes_with_any_rule_change():
    """Cached redactions are keyed by version: a rule fix must not keep serving them."""
    from pathlib import Path

    import packages.domain.redaction as module

    source = Path(module.__file__).read_bytes()
    assert module.VERSION == "r-" + hashlib.sha256(source).hexdigest()[:16]
    assert len(module.VERSION) <= 32  # artifact_derivatives.tool_version
