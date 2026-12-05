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
    # Linear: about 1.2 s/MB here. The quadratic bug this guards against took minutes;
    # the bound allows the documented ~3 s/MB of a slow host.
    assert time.monotonic() - started < 12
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
    # A masked value is not flagged. Input that merely looks like a mask is not
    # trusted as one: it is masked again (harmless) rather than skipped.
    masked = redact_text("password: [REDACTED:assigned_secret]\n")
    assert [h.kind for h in masked.hits] == ["assigned_secret"]
    assert not masked.ambiguous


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


AZURE = filler("azure", 44, MIXED)


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        (
            f"SMB 192.0.2.10 445 DC01 [+] corp.local\\admin:{PASSWORD} (Pwn3d!)",
            PASSWORD,
        ),
        (f"CORP\\svc_backup:{PASSWORD}", PASSWORD),
        (f"CORP\\admin  {PASSWORD}", PASSWORD),
        (f"[+] VALID LOGIN:  admin@corp.local:{PASSWORD}", PASSWORD),
        (f"net user helpdesk {PASSWORD} /add /domain", PASSWORD),
        (f"docker login -u admin -p {PASSWORD} registry.example", PASSWORD),
        (
            f"ipmitool -I lanplus -H 192.0.2.10 -U admin -P {PASSWORD} chassis status",
            PASSWORD,
        ),
        (f"mongo -u admin -p {PASSWORD} --authenticationDatabase admin", PASSWORD),
        (f"ldapsearch -x -D cn=admin -w{PASSWORD} -b dc=corp", PASSWORD),
        (f"curl -uadmin:{PASSWORD} https://192.0.2.10/", PASSWORD),
        (f"keytool -list -keystore k.jks -storepass {PASSWORD}", PASSWORD),
        (f"vncviewer -passwd {PASSWORD} 192.0.2.10", PASSWORD),
        (f"$s = ConvertTo-SecureString '{PASSWORD}' -AsPlainText -Force", PASSWORD),
        (f"PASS {PASSWORD}", PASSWORD),
        (f"AUTH {PASSWORD}", PASSWORD),
        (f"crypto isakmp key {PASSWORD} address 0.0.0.0", PASSWORD),
        (f" pre-shared-key ascii-text {PASSWORD}", PASSWORD),
        (f" ip ospf message-digest-key 1 md5 {PASSWORD}", PASSWORD),
        (f"ntp authentication-key 1 md5 {PASSWORD} 7", PASSWORD),
        (f" wpa-psk ascii 0 {PASSWORD}", PASSWORD),
        (f"set snmp community {PASSWORD} authorization read-only", PASSWORD),
        (f"    set password ENC {PASSWORD}", PASSWORD),
        (f'set system root-authentication encrypted-password "{PASSWORD}"', PASSWORD),
        (f"root:$y$j9T${PASSWORD}:19000:0:99999:7:::", PASSWORD),
        (f"DefaultEndpointsProtocol=https;AccountName=a;AccountKey={AZURE};", AZURE),
        (f"https://a.blob.example/c?sv=2022&sig={PASSWORD}", PASSWORD),
        (f"db.example:5432:app:svc:{PASSWORD}", PASSWORD),
        (f"psk={PASSWORD}", PASSWORD),
        (f"define( 'AUTH_KEY', '{PASSWORD}' );", PASSWORD),
        (f"SECRET_KEY = '{PASSWORD}'", PASSWORD),
        (f'{{"password": "a\\"{PASSWORD}"}}', PASSWORD),
        (f"machine h login admin password {PASSWORD}", PASSWORD),
        (f"htpasswd -b .htpasswd admin {PASSWORD}", PASSWORD),
        (f"|     admin:{PASSWORD} - Valid credentials", PASSWORD),
        (f"192.0.2.10 [{PASSWORD}] Cisco IOS Software", PASSWORD),
        (f"https://h/login?user=admin&pw={PASSWORD}", PASSWORD),
        (f"passwort: {PASSWORD}", PASSWORD),
        (f"-----BEGIN RSA PRIVATE KEY-----\n{KEY_BODY}\n{KEY_BODY}", KEY_BODY),
    ],
)
def test_seventh_review_formats_are_masked(line, secret):
    result = redact_text(line + "\n")
    assert secret not in result.text, line


@pytest.mark.parametrize(
    "line",
    [
        f"net user admin {PASSWORD} /add & rem password [REDACTED:x]",
        f"[REDACTED:x] sshpass_password_file {PASSWORD}",
        f"sqlcmd -S db -U sa -P {PASSWORD}; hidden password follows",
        f"pass\u200bword: {PASSWORD}",
        f"\uff50assword: {PASSWORD}",
    ],
)
def test_forged_masks_and_hidden_keywords_cannot_suppress_review(line):
    result = redact_text(line + "\n")
    assert PASSWORD not in result.text or result.ambiguous, line


@pytest.mark.parametrize(
    "line",
    [
        "Password last set: 2026-01-01",
        "Password complexity is disabled on DC01",
        "Secret management is weak",
        "auth sha256 fingerprint ok",
        "nmap -p 22,80,443 192.0.2.10",
        "docker run -p 8080:80 image",
        "mkdir -p /tmp/evidence",
    ],
)
def test_ordinary_prose_and_commands_are_not_masked(line):
    assert "[REDACTED" not in redact_text(line + "\n").text, line


def test_truncated_private_keys_are_masked_and_flagged():
    result = redact_text(f"-----BEGIN RSA PRIVATE KEY-----\n{KEY_BODY}\nAb12\n")
    assert KEY_BODY not in result.text and "Ab12" not in result.text
    assert {h.kind for h in result.hits} >= {"private_key", "unterminated_private_key"}


B64 = filler("b64", 24, MIXED) + "=="


@pytest.mark.parametrize(
    "line",
    [
        f"the password is {PASSWORD}, key id {AWS}",
        f"password {PASSWORD} and see https://u:x@h.example",
        f"secret {PASSWORD} {GITHUB}",
        f"new password {PASSWORD} -p 1234abc",
        f"Default password {PASSWORD} (also pwd=x)",
        f"the password is {PASSWORD} [REDACTED:x]",
        f"# root pass {PASSWORD}",
    ],
)
def test_a_mask_elsewhere_on_the_line_does_not_handle_a_keyword(line):
    """Eighth review, finding 1 and 3: only a mask right after a keyword handles it."""
    result = redact_text(line + "\n")
    assert PASSWORD not in result.text or result.ambiguous, line
    assert "unmasked_secret_keyword" in {h.kind for h in result.hits}, line


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        (f"impacket-psexec corp.local/admin:{PASSWORD}", PASSWORD),
        (f"secretsdump.py 'corp/admin:{PASSWORD}' -just-dc", PASSWORD),
        (f"alice:{PASSWORD}:1001:1001::/home/alice:/bin/bash", PASSWORD),
        (f"?:{PASSWORD}", PASSWORD),
        (f"{NT}:{PASSWORD}", PASSWORD),
        (f"[+] 192.0.2.1:22 - Success: 'root:{PASSWORD}' 'uid=0(root)'", PASSWORD),
        (f"CREATE USER 'app'@'%' IDENTIFIED BY '{PASSWORD}';", PASSWORD),
        (f"ALTER ROLE app WITH PASSWORD '{PASSWORD}';", PASSWORD),
        (f"sqlplus system/{PASSWORD}@ORCL", PASSWORD),
        (f"sqlplus scott/{PASSWORD}", PASSWORD),
        (f"requirepass {PASSWORD}", PASSWORD),
        (f"masterauth {PASSWORD}", PASSWORD),
        (f"redis-cli CONFIG SET requirepass {PASSWORD}", PASSWORD),
        (f"Rubeus.exe asktgt /user:admin /aes256:{AES} /ptt", AES),
        (f"Rubeus.exe asktgt /user:admin /rc4:{NT}", NT),
        (f"mimikatz # sekurlsa::pth /user:admin /ntlm:{NT}", NT),
        (f"schtasks /create /tn x /ru admin /rp {PASSWORD} /tr c:\\x.exe", PASSWORD),
        (f"schtasks /query /s host /u admin /p {PASSWORD}", PASSWORD),
        (f"echo {PASSWORD} | sudo -S id", PASSWORD),
        (f"echo '{PASSWORD}' | kinit admin@CORP", PASSWORD),
        (f"psql -h db -U app -W {PASSWORD}", PASSWORD),
        (f"rabbitmqctl add_user admin {PASSWORD}", PASSWORD),
        (f"EXEC sp_addlogin 'app', '{PASSWORD}'", PASSWORD),
        (f"bindpw {PASSWORD}", PASSWORD),
        (f"ldap_default_authtok = {PASSWORD}", PASSWORD),
        (f"rocommunity {PASSWORD} 192.0.2.0/24", PASSWORD),
        (f'createUser admin SHA "{PASSWORD}" AES "{B64}"', PASSWORD),
        (f'createUser admin SHA "{B64}" AES "{PASSWORD}"', PASSWORD),
        (f"cache_peer 192.0.2.1 parent 3128 0 login=admin:{PASSWORD}", PASSWORD),
        (f"KEY FOUND! [ {PASSWORD} ]", PASSWORD),
        (f"    Key Content            : {PASSWORD}", PASSWORD),
        (f"<auth-user-pass>\nadmin\n{PASSWORD}\n</auth-user-pass>", PASSWORD),
        (f'<Pass encoding="base64">{B64}</Pass>', B64),
        (f"    DefaultPassword    REG_SZ    {PASSWORD}", PASSWORD),
        (f"openssl pkcs12 -in x.p12 -passin pass:{PASSWORD}", PASSWORD),
    ],
)
def test_eighth_review_formats_are_masked(line, secret):
    result = redact_text(line + "\n")
    assert secret not in result.text, line


@pytest.mark.parametrize(
    "line",
    [
        f"password: {PASSWORD}",
        f'"db_password": "{PASSWORD}", "api_token": "{PASSWORD}"',
        f"<password>{PASSWORD}</password>",
        f'<adminPassword type="plain">{PASSWORD}</adminPassword>',
        f'<add key="DbPassword" value="{PASSWORD}" />',
        f"define('DB_PASSWORD', '{PASSWORD}');",
        f"enable secret 5 {PASSWORD}",
        f"username admin privilege 15 password 0 {PASSWORD}",
        f"set password ENC {PASSWORD}",
        f"machine host login admin password {PASSWORD}",
        f"mysql -u root --password={PASSWORD}",
        f"CREATE USER app IDENTIFIED BY '{PASSWORD}';",
        f"requirepass {PASSWORD}",
    ],
)
def test_recognised_secrets_are_masked_without_a_review_flag(line):
    result = redact_text(line + "\n")
    assert PASSWORD not in result.text, line
    assert not result.ambiguous, (line, result.hits)


def test_no_marker_fragment_reaches_the_output():
    """Eighth review, finding 4: a rule cutting into a mask takes the whole mask."""
    lines = [
        f"rc4_hmac:{NT}{NT}",
        f"[+] corp\\admin:{PASSWORD}password={PASSWORD}",
        f"password={PASSWORD}:{AWS}:x",
        f"corp/admin:{GITHUB}@host",
        f"user:{NT}:{AWS}:::",
    ]
    # The value runs into the mask of an earlier rule and stops at its length bound,
    # at every offset a marker could be cut.
    lines += ["[+] corp\\admin:" + "x" * n + "rc4_hmac:" + NT for n in range(230, 250)]
    for line in lines:
        result = redact_text(line + "\n")
        assert result.text is not None and "\x00" not in result.text, line
        assert "[REDACTED:" in result.text


def test_hit_lines_are_input_lines_after_multi_line_masks():
    """Eighth review, finding 5."""
    text = (
        f"{PEM}\n"  # Lines 1-3, one mask.
        f"password: {PASSWORD}\n"  # Line 4.
        "<auth-user-pass>\na\nb\n</auth-user-pass>\n"  # Lines 5-8.
        f"token = {PASSWORD}\n"  # Line 9.
        "the secret is elsewhere\n"  # Line 10.
        f"{RANDOM}\n"  # Line 11.
    )
    result = redact_text(text)
    lines = {(h.kind, h.line) for h in result.hits}
    assert ("private_key", 1) in lines
    assert ("assigned_secret", 4) in lines
    assert ("openvpn_credentials", 5) in lines
    assert ("assigned_secret", 9) in lines
    assert ("unmasked_secret_keyword", 10) in lines
    assert ("high_entropy_string", 11) in lines


def test_the_word_redacted_does_not_exempt_a_value_from_review():
    """Eighth review, finding 7."""
    value = filler("a", 20, MIXED) + "REDACTED" + filler("b", 20, MIXED)
    result = redact_text(value + "\n")
    assert "high_entropy_string" in {h.kind for h in result.hits}


def test_cracked_credential_scan_stays_fast():
    """Eighth review, finding 6: many [+] markers on one line."""
    import time

    hostile = "[+] " * 500_000 + "\n" + ("[+] " + "a" * 200 + "\n") * 5_000
    started = time.monotonic()
    redact_text(hostile)
    assert time.monotonic() - started < 10


def test_text_with_nul_bytes_is_not_redacted():
    """UTF-16 read as UTF-8 interleaves NULs that hide every keyword: fail closed."""
    utf16 = f"password={PASSWORD}\n".encode("utf-16-le")
    result = redact(utf16, "text/plain")
    assert result.text is None and result.ambiguous
    assert result.report()["unsupported"] == "nul_bytes"


def test_many_short_masks_stay_fast():
    import time

    hostile = "a/b:c " * (1024 * 1024 // 6)  # One mask every six characters.
    started = time.monotonic()
    result = redact_text(hostile)
    assert time.monotonic() - started < 6
    assert result.text is not None and "\x00" not in result.text


@pytest.mark.parametrize(
    "line",
    [
        "All checks pass; one is blocked.",
        "Pass, fail, blocked and not applicable are distinct.",
        "[PASS] 1.1.1 Ensure mounting of cramfs is disabled",
        "Community edition 4.2 installed",
        "Bypass of the WAF was not possible",
    ],
)
def test_common_words_are_not_secret_keywords(line):
    assert not redact_text(line + "\n").ambiguous, line


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        (f"psexec.py admin:{PASSWORD}@192.0.2.1", PASSWORD),
        (f"mssqlclient.py sa:{PASSWORD}@192.0.2.1 -windows-auth", PASSWORD),
        (f"wmiexec.py ./admin:{PASSWORD}@192.0.2.1", PASSWORD),
        (f"getTGT.py corp.local/admin:'{PASSWORD}'", PASSWORD),
        (f"psexec.py admin:'{PASSWORD}'@192.0.2.1", PASSWORD),
        (
            "| http-default-accounts: \n|   [Apache Tomcat] at /manager/html\n"
            f"|_    tomcat:{PASSWORD}",
            PASSWORD,
        ),
        (f'curl -H "Authorization: {BEARER}" http://a.example', BEARER),
        (f"Authorization: {PASSWORD}{PASSWORD}", PASSWORD),
        (f"X-Auth-Token: {PASSWORD}", PASSWORD),
        (f"use Bearer {BEARER} for the call", BEARER),
        (f"snmp-check 192.0.2.1 -c {PASSWORD}", PASSWORD),
    ],
)
def test_fourth_review_formats_are_masked(line, secret):
    result = redact_text(line + "\n")
    assert secret not in result.text, line


def test_lone_carriage_returns_ask_for_review():
    result = redact_text(f"USER admin\rPASS {PASSWORD}\r")
    assert result.ambiguous
    assert "cr_line_breaks" in {h.kind for h in result.hits}
    assert not redact_text("a\r\nb\r\n").ambiguous


@pytest.mark.parametrize(
    "line",
    [
        "Contact: admin@example.com",
        "mailto:security@example.com",
        "nmap -p 22,80 192.0.2.1",
        "|   fe80::1 ssh",
    ],
)
def test_fourth_review_rules_leave_ordinary_lines(line):
    assert "[REDACTED" not in redact_text(line + "\n").text, line


@pytest.mark.parametrize("unit", ["<token><![CDATA[", "/", "</a>", "|    a:b\n"])
def test_fourth_review_hostile_shapes_stay_fast(unit):
    import time

    hostile = unit * (1024 * 1024 // len(unit))
    started = time.monotonic()
    redact_text(hostile)
    assert time.monotonic() - started < 6, unit


@pytest.mark.parametrize(
    "unit",
    [
        "<token><![CDATA[",
        "/",
        "</a>",
        "[+] ",
        "a/b:c ",
        " a:x@",
        "psexec a:x@",
        " a:'x\"x",
        "bearer a",
        "|  a:x",
    ],
)
def test_no_single_rule_is_slow_on_hostile_shapes(unit):
    """Per rule, so one slow rule cannot hide inside the total."""
    import time

    from packages.domain.redaction import PATTERNS, XML_SECRET_EXTRA

    hostile = unit * (1024 * 1024 // len(unit))
    for kind, pattern, _ in PATTERNS + XML_SECRET_EXTRA:
        started = time.monotonic()
        for _ in pattern.finditer(hostile):
            pass
        # Linear rules take up to about 0.7 s on 1 MB here (tool_password on
        # "psexec a:x@": 0.19 s, 0.33 s, 0.66 s for 256 KB, 512 KB, 1 MB); 1.0 s
        # failed on load alone. A super-linear rule takes far longer than 2 s.
        assert time.monotonic() - started < 2.0, (kind, unit)


def test_a_bearer_header_is_one_mask():
    result = redact_text(f"Authorization: Bearer {BEARER}\n")
    assert result.text == "Authorization: Bearer [REDACTED:authorization_header]\n"


# --- Fifth review (M2-13) ----------------------------------------------------------

AT_PASSWORD = "P" + "@" + filler("at", 10, MIXED) + ":x"


@pytest.mark.parametrize(
    "line, secret",
    [
        # impacket splits on the last "@": the password may hold "@" and ":".
        (f"psexec.py admin:{AT_PASSWORD}@192.0.2.5", AT_PASSWORD),
        (f"psexec.py corp/admin:{AT_PASSWORD}@192.0.2.5", AT_PASSWORD),
        (f"wmiexec.py corp/admin:{AT_PASSWORD}@dc01.corp.example", AT_PASSWORD),
        (f"smbexec.py admin:{PASSWORD}@dc01.corp.example", PASSWORD),
        (f"admin:{PASSWORD}@[fe80::1]", PASSWORD),
        (f"psexec.py admin:{PASSWORD}@192.0.2.5:445", PASSWORD),
        (f"corp/admin:'{PASSWORD}\"x'@host", PASSWORD),
        # Nmap item lines at depth 1, last item and tab-indented.
        (f"|_  cisco:{PASSWORD}", PASSWORD),
        (f"|  admin:{PASSWORD}", PASSWORD),
        (f"|\tadmin:{PASSWORD}", PASSWORD),
        (f"|_    tomcat:{PASSWORD} - Path: /manager/html", PASSWORD),
        (f"bearer {BEARER}", BEARER),
    ],
)
def test_fifth_review_credential_forms_are_masked(line, secret):
    result = redact_text(line + "\n")
    assert secret not in result.text, result.text
    # No fragment of the password survives either (impacket's last-@ split).
    assert all(part not in result.text for part in secret.split("@")[1:]), result.text
    assert result.hits


def test_custom_credential_headers_are_masked_by_their_own_rule():
    """X-Session carries no generic secret keyword, so only the header rule masks it."""
    for header in ("X-Session", "X-Session-Id", "X-Auth", "X-Api-Key", "X-CSRF-Token"):
        result = redact_text(f"{header}: {PASSWORD}\n")
        assert PASSWORD not in result.text, header
        assert [hit.kind for hit in result.hits] == ["authorization_header"], header


@pytest.mark.parametrize(
    "line",
    [
        "email:alice@example.com",
        "From:alice@example.com",
        "reply-to:support@example.com",
        "maintainer:ops@example.com",
        "session opened for user root:x@host.example.com",
        "lodash:4.17.21@npmjs.org",
        "https://www.example.com:8443/login",
        "|_    http://192.0.2.5:8080/manager",
        "|     https://192.0.2.5/admin",
        "|_    Host:dc01",
        "|     Server:Apache",
        "| http-title: Site:Home",
        "X-Cache-Key: /static/app.js",
        "X-Forwarded-For: 192.0.2.1",
        "The Bearer authentication scheme is used everywhere",
        "git@github.com:org/repo.git",
    ],
)
def test_fifth_review_ordinary_lines_are_not_masked(line):
    assert "[REDACTED" not in redact_text(line + "\n").text, line


# --- Sixth review (M2-13) ----------------------------------------------------------


@pytest.mark.parametrize(
    "line, secret",
    [
        # Any Python script is tool context: impacket ships dozens of them.
        (f"goldenPac.py admin:{PASSWORD}@dc01.corp.example", PASSWORD),
        (f"ntlmrelayx.py admin:{PASSWORD}@dc01.corp.example", PASSWORD),
        (f"net.py admin:{PASSWORD}@dc01.corp.example user list", PASSWORD),
        (f"changepasswd.py admin:{PASSWORD}@dc01.corp.example", PASSWORD),
        # Account names that are also words Nmap prints.
        (f"|_    service:{PASSWORD}", PASSWORD),
        (f"|     Status:{PASSWORD}", PASSWORD),
        (f"X-Authentication: {PASSWORD}", PASSWORD),
        (f"X-Access-Key: /{PASSWORD}", PASSWORD),
        ("Bearer " + "AbCdEf" + "GhIjKlMnOp", "AbCdEfGhIjKlMnOp"),
    ],
)
def test_sixth_review_credential_forms_are_masked(line, secret):
    result = redact_text(line + "\n")
    assert secret not in result.text, result.text
    assert any(hit.action is Action.MASKED for hit in result.hits)


def test_an_unmasked_user_value_at_host_is_flagged():
    """A wrapped command line has no tool on the value's line: flag, never pass."""
    text = f"python3 /opt/impacket/examples/psexec.py \\\n  admin:{PASSWORD}@dc01.corp.example\n"
    result = redact_text(text)
    assert [(hit.kind, hit.line) for hit in result.hits] == [
        ("unmasked_credential_shape", 2)
    ]
    assert result.ambiguous


@pytest.mark.parametrize(
    "line",
    [
        "X-Cache-Key: /static/app.js",
        "X-RateLimit-Key: ip",
        "X-Session-Timeout: 3600",
        "Clients send bearer authentication.",
        "The bearer bond-holder receives payment",
        "image:app@sha256:" + "ab" * 8,
        "email:alice@example.com",
        "|   commonName:example.com",
        "|   Workgroup:WORKGROUP",
        "|     X-Powered-By:PHP/8.2",
        "|     CVE:CVE-2021-44228",
    ],
)
def test_sixth_review_ordinary_lines_are_neither_masked_nor_flagged(line):
    result = redact_text(line + "\n")
    assert result.text == line + "\n", result.text
    assert not result.hits, result.hits


@pytest.mark.parametrize("unit", [" a:b@c.d ", "x:y@", " u:" + "v" * 200 + "@h "])
def test_the_credential_shape_flag_is_fast(unit):
    import time

    hostile = unit * (1024 * 1024 // len(unit))
    started = time.monotonic()
    redact_text(hostile)
    assert time.monotonic() - started < 6, unit


# --- M6-05 preview review ---------------------------------------------------------


def test_line_break_and_obfuscation_flags_are_recorded_on_every_line():
    """The preview hides flagged lines, so each occurrence needs its own flag."""
    text = "a\rb\nok\nc\rd\npass​word x\nok\npass​word y\n"
    flagged = [
        (hit.kind, hit.line)
        for hit in redact_text(text).hits
        if hit.kind in ("cr_line_breaks", "obfuscated_text")
    ]
    assert flagged == [
        ("cr_line_breaks", 1),
        ("cr_line_breaks", 3),
        ("obfuscated_text", 4),
        ("obfuscated_text", 6),
    ]


def test_a_yaml_block_scalar_secret_is_masked():
    text = f"db:\n  password: |\n    {PASSWORD}\n    {BEARER}\n  host: db01\nnext: 1\n"
    result = redact_text(text)
    assert PASSWORD not in result.text and BEARER not in result.text
    assert "  host: db01\nnext: 1\n" in result.text
    assert redact_text("key: >-\n  folded text\n").text == "key: >-\n  folded text\n"


@pytest.mark.parametrize(
    "line",
    [
        f"owner:{PASSWORD}@dc01.corp.example",
        f"mail:{PASSWORD}@mail01.corp.example",
        f"to:{PASSWORD}@dc01.corp.example",
    ],
)
def test_account_names_like_mail_labels_are_flagged(line):
    result = redact_text(line + "\n")
    assert [hit.kind for hit in result.hits] == ["unmasked_credential_shape"], line


@pytest.mark.parametrize("line", ["|_    type:A", "|     method:GET"])
def test_nmap_type_and_method_fields_are_left_alone(line):
    assert redact_text(line + "\n").text == line + "\n"


def test_noexec_is_not_tool_context():
    """`noexec` is a mount option, not psexec: the value is flagged, never masked."""
    line = "tmpfs on /run type tmpfs (rw,nosuid,noexec) owner:ops@example.com\n"
    result = redact_text(line)
    assert result.text == line
    assert [hit.action for hit in result.hits] == [Action.FLAGGED]


def test_the_preview_is_withheld_unless_every_flag_is_located():
    from packages.database.redactions import must_withhold

    def report(*hits, unsupported=None):
        return {
            "unsupported": unsupported,
            "hits": [{"kind": k, "line": 1, "action": a} for k, a in hits],
        }

    assert not must_withhold(report())
    assert not must_withhold(report(("github_token", "masked")))
    assert not must_withhold(report(("high_entropy_string", "flagged")))
    for kind in (
        "unmasked_secret_keyword",
        "unmasked_credential_shape",
        "cr_line_breaks",
        "obfuscated_text",
        "too_many_hits",
    ):
        assert must_withhold(
            report(("high_entropy_string", "flagged"), (kind, "flagged"))
        )
    assert must_withhold(report(unsupported="redaction_conflict"))


def test_a_cvss_vector_is_not_a_domain_credential():
    for vector in (
        "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N",
        "Vector `CVSS:3.1/AV:L/AC:L/PR:H/UI:R/S:C/C:L/I:L/A:H`",
    ):
        assert redact_text(vector + "\n").text == vector + "\n"


def test_a_domain_credential_after_a_label_is_still_masked():
    """The CVSS exclusion is the metric shape (/AV:), not every colon."""
    for line in (f"target:corp/admin:{PASSWORD}", f"target:corp/admin:'{PASSWORD}'"):
        assert PASSWORD not in redact_text(line + "\n").text, line


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("rpcclient -U admin:Secretpass more 10.0.0.1", "Secretpass"),
        ("smbclient //h/s -U corp\\admin:Pa55word extra", "Pa55word"),
        ("smbmap -H 10.0.0.1 -U svc:Winter2026 -d corp", "Winter2026"),
        ("token bearer abcdefghijklmnopqrstuvwxyz used", "abcdefghijklmnopqrstuvwxyz"),
        # Review of S-12: long options, no space, continuation, %, "bearer:".
        ("smbclient //h/s --user=admin%Pass123 -c ls", "Pass123"),
        ("smbclient //h/s --user admin:Pass123", "Pass123"),
        ("rpcclient -Uadmin:Pass123 10.0.0.1", "Pass123"),
        ("rpcclient \\\n  -U admin:Pass123 10.0.0.1", "Pass123"),
        ("net rpc user -U admin%Pass123 -S h", "Pass123"),
        ("token bearer: abcdefghijklmnopqrstuvwxyz", "abcdefghijklmnopqrstuvwxyz"),
    ],
)
def test_s12_known_misses_are_now_masked(text, secret):
    """S-12: these values stayed in the redacted copy."""
    result = redact_text(text)
    assert secret not in (result.text or "")


@pytest.mark.parametrize(
    "text",
    [
        "the bearer bond matured",
        "psql -U admin dbname",
        "net user guest /active:no",
        "the net result was fine; docker run -U user:group image",
        "smbclient -L //h -N",
        "ls -U user:staff",
        "WWW-Authenticate: Bearer realm=x",
    ],
)
def test_s12_rules_leave_ordinary_text(text):
    assert redact_text(text).text == text
