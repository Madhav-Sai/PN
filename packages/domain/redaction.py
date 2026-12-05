"""Mask known secret formats in text evidence and flag what cannot be decided.

The report never contains secret values: only the kind, line number and action.
Ambiguous content (high-entropy strings, binary data) is flagged for human review,
and a derived copy with any flag must not be shared without that review.
"""

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

REDACTOR = "pn-redactor"
# Derived from this file, so any rule change re-redacts: cached derivatives made by an
# older, leakier rule set are never served again (they are keyed by this version).
VERSION = "r-" + hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]


class Action(StrEnum):
    MASKED = "masked"
    FLAGGED = "flagged"


@dataclass(frozen=True)
class Hit:
    kind: str
    line: int
    action: Action


@dataclass(frozen=True)
class Redaction:
    text: str | None
    hits: tuple[Hit, ...] = field(default_factory=tuple)
    unsupported: str | None = None

    @property
    def ambiguous(self) -> bool:
        return self.unsupported is not None or any(
            h.action is Action.FLAGGED for h in self.hits
        )

    def report(self) -> dict[str, object]:
        return {
            "redactor": REDACTOR,
            "version": VERSION,
            "ambiguous": self.ambiguous,
            "unsupported": self.unsupported,
            "masked": sum(h.action is Action.MASKED for h in self.hits),
            "flagged": sum(h.action is Action.FLAGGED for h in self.hits),
            "hits": [
                {"kind": h.kind, "line": h.line, "action": h.action.value}
                for h in self.hits
            ],
        }


SECRET_KEYS = (
    r"pass(?:word|wd|phrase)?|pwd|secret|client[_-]?secret|token|access[_-]?token"
    r"|auth[_-]?token|api[_-]?key|apikey|private[_-]?key|session[_-]?id|credentials?"
    r"|account[_-]?key|shared[_-]?key|auth[_-]?key|psk|sig|pw|authtok|bindpw|rootpw"
    r"|pass-word|passwort|kennwort|contrase(?:ñ|n)a|mot[ _-]de[ _-]passe|senha"
)
SECRET_WORDS = (
    r"password|passwd|passphrase|secret|token|api[_-]?key|apikey|credential|authtok|bindpw|rootpw"
    # "pass" and "community" are common words ("checks pass", "community edition"):
    # only credential-shaped uses count, such as db_pass, -pass, <Pass>, pass:,
    # root pass, ro/rw/snmp community.
    r"|(?<=[<\w$.-])(?<!by)(?<!com)(?<!sur)(?<!tres)(?<!over)(?<!under)pass\b"
    r"|\bpass(?=[ \t]*[:=])|\b(?:root|admin|user|login|db|wifi|sudo|default)[ \t]+pass\b"
    r"|pw\b|pwd(?![ \t]*(?:[;&|)]|\r?\n|$))"
    r"|identified[ \t]+by|requirepass|masterauth|key[ \t]+content"
    r"|(?:ro|rw|snmp[ _-]?|server[ \t]+)community|community(?=[ \t]*(?:string|name)?[ \t]*[:=])"
    r"|pass-word|passwort|kennwort|contrase(?:ñ|n)a|mot de passe|senha"
)

# impacket targets are [[domain/]user[:password]@]host and split on the last "@", so a
# password may itself hold "@" or ":"; a greedy value backtracks to the final @host.
DNS_HOST = r"[\w-]{1,63}(?:\.[\w-]{1,63}){0,8}"
IP_HOST = r"(?:\d{1,3}(?:\.\d{1,3}){3}|\[[0-9A-Fa-f:.]{2,45}(?:%\w{1,16})?\])"
HOST_END = r"(?=[\s'\":/]|$)"
# Tools whose command lines take user:password@<host name>. Without one on the line,
# label:value@example.com is far more often an e-mail or package reference.
# Any Python script counts (impacket ships dozens), as do impacket-* wrappers and the
# common names without ".py"; a line without one is flagged instead (UNMASKED_TARGET).
CREDENTIAL_TOOLS = (
    r"(?i:[\w.-]{1,64}\.py|impacket-\w+|(?:ps|smb|wmi|dcom|at)exec|secretsdump"
    r"|getuserspns|getnpusers|gettgt|getst|lookupsid|mssqlclient|ticketer|rpcdump"
    r"|samrdump|addcomputer|dacledit|owneredit|rbcd|finddelegation|getadusers)"
)
# Field names Nmap scripts print as name:value with no space; not credentials.
# Names that are also plausible account names (service, status, admin ...) are not
# listed, so such lines are masked.
NMAP_FIELDS = (
    r"host|hostname|server|location|date|domain|dns_\w+|netbios_\w+|fqdn|os|title"
    r"|product_version|target_name|computer_name|system_time|uri|url|path|port"
    r"|protocol|version|ip|mac|commonname|workgroup|cve|receive|type|method|x-[\w-]+"
)
# user:value@host that no rule masked (no tool on the line, a wrapped command line).
# E-mail style labels are left alone; anything else is flagged for a person.
UNMASKED_TARGET = re.compile(
    r"(?<![\w/.:@$-])(?!(?i:from|cc|bcc|reply-to|sender|e-?mail|maintainer"
    r"|author|contact|mailto)\b)[A-Za-z_][\w.$-]{0,63}:(?!//)[^\s'\"\x00]{1,256}"
    r"@(?!sha\d{1,3}:)[\w-]{1,63}(?:\.[\w-]{1,63}){0,8}(?=[\s'\":/]|$)"
)

# Order matters: whole blocks first, then specific formats, then generic assignments.
# Every quantifier is bounded, so matching stays linear in the input size.
PATTERNS: tuple[tuple[str, re.Pattern[str], int], ...] = (
    # secretsdump / hashdump / nxc output: user:rid:LM:NT::: anywhere on a line.
    (
        "ntlm_hash",
        re.compile(
            r"(?<!\S)([^:\s]{1,256}:\d{1,10}:)([0-9A-Fa-f]{32}:[0-9A-Fa-f]{32})(:::)"
        ),
        2,
    ),
    # secretsdump Kerberos keys: user:aes256-cts-hmac-sha1-96:<hex>
    (
        "kerberos_key",
        re.compile(
            r"(?i)(?:aes(?:128|256)-cts-hmac-sha1-96|des-cbc-md5|rc4_hmac):([0-9a-f]{16,64})\b"
        ),
        1,
    ),
    # Roastable tickets: $krb5tgs$..., $krb5asrep$..., $krb5pa$...
    ("kerberos_roast_hash", re.compile(r"\$krb5(?:tgs|asrep|pa)\$[^\s]{8,8192}"), 0),
    # NetNTLMv1/v2 captured responses: user::DOMAIN:challenge:response:blob
    (
        "netntlm_response",
        re.compile(
            r"(?<![\w$])[^:\s]{1,64}::[^:\s]{0,64}:"
            r"([0-9A-Fa-f]{16}:[0-9A-Fa-f]{32,48}:[0-9A-Fa-f]{0,8192})"
        ),
        1,
    ),
    (
        "htpasswd_hash",
        re.compile(
            r"(?m)^[^:\s]{1,64}:(\$(?:apr1|2[aby]|1|5|6|y|gy|7|sha1|md5|argon2(?:id|i|d))\$[^\s:]{4,200})"
        ),
        1,
    ),
    # impacket style DOMAIN/user:password@host (the password runs to the last @host) ...
    (
        "impacket_credentials",
        re.compile(
            r"(?<![\w/.-])(?<!/[A-Z]:)(?<!/[A-Z]{2}:)(?<!/[A-Z]{3}:)[A-Za-z][\w.-]{0,63}/[A-Za-z_][\w.$-]{0,63}:([^\s'\"]{1,256})"
            rf"@(?:{DNS_HOST}|{IP_HOST}){HOST_END}"
        ),
        1,
    ),
    # ... or DOMAIN/user:password with no host.
    (
        "impacket_credentials",
        re.compile(
            r"(?<![\w/.-])(?<!/[A-Z]:)(?<!/[A-Z]{2}:)(?<!/[A-Z]{3}:)[A-Za-z][\w.-]{0,63}/[A-Za-z_][\w.$-]{0,63}:([^\s@'\"]{1,256})"
            r"(?=[\s'\"]|$)"
        ),
        1,
    ),
    (
        "smb_user_password",
        re.compile(r"(?i)(?:^|\s)-U\s+['\"]?[^\s%'\"]{1,64}%([^\s'\"]{1,256})"),
        1,
    ),
    # S-12: Samba tools take user:password (or user%password) after -U, -Uuser or
    # --user[=], anywhere later in the same command (a trailing backslash continues
    # it), never across ; | &. "net" counts only as net rpc / net ads.
    (
        "smb_user_password",
        re.compile(
            r"(?i)\b(?:smbclient|rpcclient|smbmap|smbcacls|smbget|net[ \t]+(?:rpc|ads))\b"
            r"(?:[^\n;|&]|\\\n){0,300}?"
            r"(?:\s-U[ \t]*|\s--user(?:=|[ \t]+))['\"]?[^\s:%'\"]{1,64}[:%]"
            r"([^\s'\"]{1,256})"
        ),
        1,
    ),
    ("rdp_password", re.compile(r"(?i)(?:^|\s)/p:(['\"]?)([^\s'\"]{1,256})\1"), 2),
    # Credential flags of common assessment and admin tools, on the same line.
    (
        "tool_password",
        re.compile(
            r"(?im)\b(?:nxc|netexec|crackmapexec|cme|sshpass|ldapsearch|redis-cli|evil-winrm|"
            r"hydra|snmpwalk|snmpbulkwalk|snmpget|snmpset|snmp-check|onesixtyone|psexec(?:64)?(?:\.py|\.exe)?|paexec|winexe|"
            r"wmiexec\.py|smbexec\.py|sqlcmd|osql|bcp|smbmap|xfreerdp|runas)\b"
            r"[^\n]{0,500}?\s(?:--password|--pass|-p|-w|-a|-c|-P)(?:\s+|=|(?=[^\s-]))"
            r"(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    # Password flags of any other tool. Port lists (-p 22,80 / -p 8080:80) and paths
    # (mkdir -p /x) are left alone; anything else after the flag is masked.
    (
        "password_flag",
        re.compile(
            r"(?m)(?:^|[ \t])(?:--password|--passwd|--pass|-passwd|-pass|-storepass|-keypass"
            r"|-srcstorepass|-deststorepass|-pw|-p|-P|-w)(?:[ \t]+|=)(['\"]?)"
            r"(?![\d,:-]+['\"]?(?:[ \t]|$))(?![/.~-])([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    # nxc/cme "[+] DOMAIN\\user:password", kerbrute "VALID LOGIN: user@realm:password".
    # The scan stops at the next "[+]", so a line of many of them stays linear.
    (
        "cracked_credentials",
        re.compile(
            r"(?im)(?:\[\+\]|VALID LOGIN:)(?:(?!\[\+\]|VALID LOGIN:)[^\n]){0,160}?(?<![\w.$\\-])"
            r"(?:[\w.-]{1,64}\\[\w.$-]{1,64}|[\w.$-]{1,64}@[\w.-]{1,253}):([^\s]{1,256})"
        ),
        1,
    ),
    # secretsdump LSA cleartext and similar: a line that is just DOMAIN\\user:value
    (
        "domain_credentials",
        re.compile(r"(?m)^[ \t]*[\w.-]{1,64}\\[\w.$-]{1,64}:(\S{1,256})[ \t]*$"),
        1,
    ),
    # lsassy and similar: DOMAIN\\user<two or more spaces>password
    (
        "domain_credentials",
        re.compile(
            r"(?m)^[ \t]*[\w.-]{1,64}\\[\w.$-]{1,64}[ \t]{2,}(\S{1,256})[ \t]*$"
        ),
        1,
    ),
    # Nmap brute scripts: "user:password - Valid credentials" or "community - Valid ..."
    (
        "valid_credentials",
        re.compile(
            r"(?im)^[|_ \t]*(?:[^\s:|]{1,256}:)?(\S{1,256})[ \t]+-[ \t]+Valid credentials"
        ),
        1,
    ),
    # onesixtyone: 192.0.2.1 [community] Cisco IOS ...
    (
        "snmp_community",
        re.compile(r"(?m)^(?:\d{1,3}\.){3}\d{1,3}[ \t]+\[([^\]\r\n]{1,256})\]"),
        1,
    ),
    (
        "netrc_password",
        re.compile(r"(?im)\bmachine\b[^\n]{0,300}?\bpassword[ \t]+(\S{1,256})"),
        1,
    ),
    (
        "htpasswd_password",
        re.compile(
            r"(?i)\bhtpasswd[ \t]+-\w{0,8}b\w{0,8}[ \t]+\S{1,256}[ \t]+\S{1,256}[ \t]+(\S{1,256})"
        ),
        1,
    ),
    # FortiGate "set password ENC <x>", Juniper "encrypted-password "<x>"", "set psksecret <x>"
    (
        "network_device_secret",
        re.compile(
            r"(?im)^[ \t]*set[ \t]+(?:\S{1,64}[ \t]+){0,6}?(?:encrypted-)?"
            r"(?:password|passwd|psksecret|secret|passphrase)[ \t]+(?:ENC[ \t]+)?"
            r"(['\"]?)([^\s'\"]{1,512})\1"
        ),
        2,
    ),
    # PuTTY .ppk private key lines
    (
        "private_key",
        re.compile(
            r"(?m)^Private-Lines:[ \t]*\d{1,4}\r?\n((?:[A-Za-z0-9+/=]{1,128}(?:\r?\n|$)){1,200})"
        ),
        1,
    ),
    (
        "net_user_password",
        re.compile(
            r"(?i)\bnet[ \t]+user[ \t]+\S{1,256}[ \t]+(?![/*])(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    (
        "secure_string",
        re.compile(
            r"(?i)ConvertTo-SecureString[ \t]+(?:-String[ \t]+)?(['\"])([^'\"\r\n]{1,256})\1"
        ),
        2,
    ),
    # FTP, POP3, Redis transcripts: PASS <x>, AUTH <x>
    (
        "protocol_password",
        re.compile(r"(?m)^[ \t]*(?:PASS|AUTH)[ \t]+(\S[^\r\n]{0,255})"),
        1,
    ),
    # .pgpass: host:port:database:user:password
    (
        "pgpass_password",
        re.compile(
            r"(?m)^[^:\s]{1,253}:(?:\d{1,5}|\*):[^:\s]{1,64}:[^:\s]{1,64}:(\S{1,256})[ \t]*$"
        ),
        1,
    ),
    # WordPress define('AUTH_KEY', '...') and similar PHP constants.
    (
        "php_secret_constant",
        re.compile(
            r"(?i)define\([ \t]*['\"]\w{0,64}(?:KEY|SALT|PASSWORD|SECRET)['\"][ \t]*,[ \t]*"
            r"['\"]([^'\"\r\n]{1,512})['\"]"
        ),
        1,
    ),
    (
        "http_basic_user",
        re.compile(
            r"(?i)\b(?:curl|wget|http|httpie)\b[^\n]{0,500}?\s(?:--user|--auth|-u|-a)"
            r"(?:\s+|=)?(['\"]?)[^\s:'\"]{0,256}:([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    # net use \\host\share /user:DOMAIN\name password  (either order)
    (
        "net_use_password",
        re.compile(
            r"(?i)\bnet[ \t]+use\b[^\n]{0,500}?/user:\S{1,256}[ \t]+(?![/\\])"
            r"(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    (
        "net_use_password",
        re.compile(
            r"(?i)\bnet[ \t]+use[ \t]+(?:[a-z]:[ \t]+)?\\\\\S{1,512}[ \t]+(?![/*])"
            r"(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    # impacket without a domain: user:password@<IP address> anywhere ...
    (
        "impacket_credentials",
        re.compile(
            r"(?<![\w/.:@$-])(?:\./)?[A-Za-z_][\w.$-]{0,63}:(?!//)([^\s'\"]{1,256})"
            rf"@{IP_HOST}{HOST_END}"
        ),
        1,
    ),
    # ... and user:password@<host name> on an impacket-style command line.
    (
        "impacket_credentials",
        re.compile(
            rf"\b{CREDENTIAL_TOOLS}\b[^\n]{{0,300}}?\s(?:\./)?[A-Za-z_][\w.$-]{{0,63}}:"
            rf"(?!//)([^\s'\"]{{1,256}})@{DNS_HOST}{HOST_END}"
        ),
        1,
    ),
    # impacket with a quoted password, which may hold the other quote character:
    # domain/user:'password'[@host], user:'pw'@host
    (
        "impacket_credentials",
        re.compile(
            r"(?<![\w/])(?<!/[A-Z]:)(?<!/[A-Z]{2}:)(?<!/[A-Z]{3}:)[A-Za-z][\w.-]{0,63}/[A-Za-z_][\w.$-]{0,63}:(['\"])"
            r"((?:(?!\1)[^\r\n]){1,256})\1"
        ),
        2,
    ),
    (
        "impacket_credentials",
        re.compile(
            r"(?<![\w/.:@$-])(?:\./)?[A-Za-z_][\w.$-]{0,63}:(['\"])"
            r"((?:(?!\1)[^\r\n]){1,256})\1@[\w.\[\]:%-]{1,253}"
        ),
        2,
    ),
    # Nmap script output that is only user:password on an item line ("|   ", "|_  "
    # or a tab), as http-default-accounts prints it; optionally followed by " - ...".
    # Not URLs, and not the field:value lines other scripts print.
    (
        "valid_credentials",
        re.compile(
            r"(?m)^\|_?(?:[ \t]{2,}|\t)(?!(?i:" + NMAP_FIELDS + r"):)"
            r"[A-Za-z][\w.@-]{0,63}:(?!//)([^\s:/]\S{0,255})(?=[ \t]*$|[ \t]+-[ \t])"
        ),
        1,
    ),
    # X-Auth-Token:, X-Api-Key:, X-Session: and similar custom headers. The name must
    # end in the credential word, so X-Request-Token-Count and X-Cache-Key are left.
    (
        "authorization_header",
        re.compile(
            r"(?im)\bx-(?:[\w-]{0,40}-)?(?:auth(?:orization|entication)?|token|api-?key"
            r"|(?<!cache-)(?<!ratelimit-)key"
            r"|secret|session(?:-?id)?|password|passwd|credentials?)"
            r"[ \t]*:[ \t]*([^\s\"',;][^\r\n\"']{0,4095})"
        ),
        1,
    ),
    # A bare Bearer token in any case. A token has a digit, an inner symbol or mixed
    # case (AbCd); a word, a hyphenated word or a word before a full stop does not.
    (
        "authorization_header",
        re.compile(
            r"(?i:\bbearer)[ \t]+"
            r"(?=[A-Za-z0-9._~+/=-]{0,4096}?(?:[0-9]|[._~+/=][A-Za-z0-9]|[a-z][A-Z]|[A-Z]{2}))"
            r"([A-Za-z0-9._~+/=-]{7,4095}[A-Za-z0-9_~+/=-])"
        ),
        1,
    ),
    # S-12: a bearer token of lowercase letters only, also after "bearer:". Common
    # English words are shorter than 20 letters, so prose ("the bearer bond") is
    # left alone; a rare very long word after "bearer" is masked, the safe side.
    (
        "authorization_header",
        re.compile(r"(?i:\bbearer):?[ \t]+([a-z]{20,4096})\b"),
        1,
    ),
    # Metasploit login scanners: Success: 'user:password'
    (
        "cracked_credentials",
        re.compile(
            r"(?i)\bSuccess:[ \t]*(['\"])[^:'\"\r\n]{0,128}:([^'\"\r\n]{1,256})\1"
        ),
        2,
    ),
    # john --show (user:password:uid:...), "?:password", hashcat --show (hash:password)
    (
        "cracked_credentials",
        re.compile(r"(?m)^[^:\s]{1,64}:([^:\s]{1,256}):\d{1,10}:\d{1,10}:"),
        1,
    ),
    ("cracked_credentials", re.compile(r"(?m)^\?:([^\r\n]{1,256})$"), 1),
    (
        "cracked_credentials",
        re.compile(
            r"(?im)^(?:[0-9a-f]{16,128}|\$[^\s:$]{1,32}\$[^\s:]{4,512}):([^\r\n]{1,256})$"
        ),
        1,
    ),
    # SQL: IDENTIFIED BY '...', WITH PASSWORD '...', sp_addlogin 'user', 'password'
    (
        "sql_password",
        re.compile(
            r"(?i)\b(?:identified[ \t]+(?:with[ \t]+\S{1,64}[ \t]+)?by(?:[ \t]+password)?"
            r"|with[ \t]+(?:encrypted[ \t]+|unencrypted[ \t]+)?password)[ \t]+(['\"])"
            r"([^'\"\r\n]{1,256})\1"
        ),
        2,
    ),
    (
        "sql_password",
        re.compile(
            r"(?i)\bsp_addlogin\b[ \t]*(?:@loginame[ \t]*=[ \t]*)?N?'[^'\r\n]{1,128}'[ \t]*,"
            r"[ \t]*(?:@passwd[ \t]*=[ \t]*)?N?'([^'\r\n]{1,256})'"
        ),
        1,
    ),
    # sqlplus user/password[@db]
    (
        "cli_password",
        re.compile(
            r"(?i)\bsqlplus\b[^\n]{0,256}?\s['\"]?[\w$#]{1,64}/([^\s@/'\"]{1,256})"
            r"(?=@|[\s'\"]|$)"
        ),
        1,
    ),
    # psql/pg_dump given a value after -W, schtasks /p and /rp
    (
        "cli_password",
        re.compile(
            r"(?i)\b(?:psql|pg_dump|pg_dumpall|pg_restore)\b[^\n]{0,500}?\s-W[ \t]+(?!-)"
            r"(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    (
        "cli_password",
        re.compile(
            r"(?i)\bschtasks\b[^\n]{0,500}?\s/r?p[ \t]+(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    # echo <password> | sudo -S / kinit / chpasswd ...
    (
        "piped_password",
        re.compile(
            r"(?i)\b(?:echo|printf)[ \t]+(?:-[a-z]{1,3}[ \t]+)?(['\"]?)([^\s'\"|]{1,256})\1"
            r"[ \t]*\|[ \t]*(?:sudo\b[^\n|]{0,64}?-S\b|kinit\b|passwd\b|chpasswd\b"
            r"|smbpasswd\b|su\b|docker[ \t]+login\b|podman[ \t]+login\b|openssl\b|net[ \t]+use\b)"
        ),
        2,
    ),
    # openssl -passin pass:<x>
    (
        "cli_password",
        re.compile(r"(?i)(?:^|\s)-pass(?:in|out)?[ \t]+pass:(\S{1,256})"),
        1,
    ),
    (
        "cli_password",
        re.compile(
            r"(?i)\brabbitmqctl\b[^\n]{0,128}?\b(?:add_user|change_password)[ \t]+\S{1,256}"
            r"[ \t]+(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    # Rubeus / mimikatz: /aes256:<key> /rc4:<hash> /ntlm:<hash> /password:<x>
    (
        "ticket_tool_secret",
        re.compile(
            r"(?i)(?:^|\s)/(?:aes128|aes256|rc4|ntlm|des|password|certificatepassword"
            r"|certpass)[:=](['\"]?)([^\s'\"]{1,512})\1"
        ),
        2,
    ),
    # Redis, LDAP client and slapd configuration: requirepass <x>, bindpw <x> ...
    (
        "config_password",
        re.compile(
            r"(?im)(?:^[ \t]*|\bconfig[ \t]+set[ \t]+)(?:requirepass|masterauth|bindpw|rootpw"
            r"|ldap_default_authtok|olcRootPW:?)[ \t]+(?![:=][ \t])(['\"]?)([^\s'\"]{1,512})\1"
        ),
        2,
    ),
    # net-snmp snmpd.conf communities and v3 users
    (
        "snmp_community",
        re.compile(r"(?im)^[ \t]*r[ow]community6?[ \t]+(\S{1,256})"),
        1,
    ),
    (
        "snmp_community",
        re.compile(
            r"(?im)^[ \t]*com2sec6?[ \t]+(?:-Cn[ \t]+\S{1,64}[ \t]+)?\S{1,64}[ \t]+\S{1,256}[ \t]+(\S{1,256})"
        ),
        1,
    ),
    (
        "snmpv3_key",
        re.compile(
            r"(?i)\bcreateUser[ \t]+(?:-e[ \t]+\S{1,64}[ \t]+)?\S{1,64}[ \t]+(?:MD5|SHA[\w-]{0,8})"
            r"[ \t]+(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    (
        "snmpv3_key",
        re.compile(
            r"(?i)\bcreateUser\b[^\n]{0,512}?[ \t](?:DES|AES(?:128|192|256)?)[ \t]+"
            r"(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    # Squid cache_peer login=user:password
    ("proxy_password", re.compile(r"(?i)\blogin=[^\s:]{1,128}:(\S{1,256})"), 1),
    # aircrack-ng KEY FOUND! [ key ], netsh wlan Key Content : key
    (
        "wireless_key",
        re.compile(r"(?i)KEY FOUND![ \t]*\[[ \t]*([^\]\r\n]{1,256}?)[ \t]*\]"),
        1,
    ),
    (
        "wireless_key",
        re.compile(r"(?im)^[ \t]*Key Content[ \t]*:[ \t]*(\S[^\r\n]{0,255})"),
        1,
    ),
    # Windows registry: DefaultPassword    REG_SZ    <x>
    (
        "registry_password",
        re.compile(
            r"(?im)^[ \t]*\w{0,64}(?:password|passwd|pass|pwd)\w{0,64}[ \t]+REG_\w{1,16}"
            r"[ \t]+(\S[^\r\n]{0,255})"
        ),
        1,
    ),
    # OpenVPN inline credentials: <auth-user-pass> user, password </auth-user-pass>
    (
        "openvpn_credentials",
        re.compile(r"(?is)<auth-user-pass>([^<]{1,1024})</auth-user-pass>"),
        1,
    ),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), 0),
    ("stripe_key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[0-9A-Za-z]{16,247}\b"), 0),
    ("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), 0),
    (
        "github_token",
        re.compile(
            r"\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{22,255})\b"
        ),
        0,
    ),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,200}\b"), 0),
    (
        "jwt",
        re.compile(
            r"\beyJ[A-Za-z0-9_-]{8,4096}\.eyJ[A-Za-z0-9_-]{8,8192}\.[A-Za-z0-9_-]{8,4096}\b"
        ),
        0,
    ),
    (
        "authorization_header",
        re.compile(
            r"(?i)\b(authorization|proxy-authorization)(\s*[:=]\s*)"
            r"(?:(?:bearer|basic|token|digest|negotiate|ntlm)\s+)?"
            r"(?!(?:bearer|basic|token|digest|negotiate|ntlm)\b)([^\s\"',;]{4,4096})"
        ),
        3,
    ),
    (
        "cookie_header",
        re.compile(r"(?im)^[ \t]*(?:set-)?cookie[ \t]*:[ \t]*([^\r\n]{1,8192})"),
        1,
    ),
    (
        "url_credentials",
        re.compile(
            r"(?i)\b[a-z][a-z0-9+.-]{1,20}://([^\s:/@\"']{0,256}):([^\s@/\"']{1,256})@"
        ),
        2,
    ),
    (
        "xml_secret_element",
        re.compile(
            rf"(?is)<((?:[a-z0-9_.-]{{0,64}}:)?[a-z0-9_.-]{{0,64}}(?:{SECRET_WORDS})"
            rf"[a-z0-9_.-]{{0,64}})(?:\s[^<>]{{0,512}})?>([^<]{{1,4096}})</\1>"
        ),
        2,
    ),
    (
        "network_device_secret",
        re.compile(
            r"(?im)^[ \t]*(?:enable[ \t]+(?:secret|password)"
            r"|username[ \t]+\S{1,64}(?:[ \t]+privilege[ \t]+\d{1,2})?[ \t]+(?:secret|password)"
            r"|snmp-server[ \t]+community|(?:tacacs|radius)-server[ \t]+(?:host[ \t]+\S{1,64}[ \t]+)?key"
            r"|key[ \t]+(?=7[ \t]))[ \t]+(?:\d[ \t]+)?(?![:=])(\S{1,512})"
        ),
        1,
    ),
    # Line and console passwords: ` password 7 0822455D0A16`, ` secret 0 x`. The value
    # must end the line, so prose such as "Password last set: ..." is left alone.
    (
        "line_password",
        re.compile(
            r"(?im)^[ \t]*(?:password|secret)(?:[ \t]+\d)?[ \t]+([^\s:=]\S{0,511})[ \t]*$"
        ),
        1,
    ),
    (
        "network_device_key",
        re.compile(
            r"(?im)\b(?:crypto[ \t]+isakmp[ \t]+key"
            r"|pre-shared-key(?:[ \t]+(?:ascii-text|ascii|hex))?(?:[ \t]+\d)?"
            r"|message-digest-key[ \t]+\d{1,3}[ \t]+md5(?:[ \t]+\d)?"
            r"|authentication-key[ \t]+\d{1,5}[ \t]+md5(?:[ \t]+\d)?"
            r"|wpa-psk[ \t]+(?:ascii|hex)(?:[ \t]+\d)?"
            r"|set[ \t]+snmp[ \t]+community|key-string(?:[ \t]+\d)?)"
            r"[ \t]+(['\"]?)([^\s'\"]{1,512})\1"
        ),
        2,
    ),
    # SNMPv3 users: ... auth sha <key> priv aes 128 <key>
    (
        "snmpv3_key",
        re.compile(
            r"(?i)\bv3\b[^\n]{0,256}?\bauth[ \t]+(?:md5|sha[0-9-]{0,8})[ \t]+(\S{1,256})"
        ),
        1,
    ),
    (
        "snmpv3_key",
        re.compile(
            r"(?i)\bv3\b[^\n]{0,256}?\bpriv[ \t]+(?:3des|des[0-9]{0,3}|aes(?:[ \t]+\d{3})?)"
            r"[ \t]+(\S{1,256})"
        ),
        1,
    ),
    (
        "cli_password",
        re.compile(r"(?i)\bmysql(?:dump|admin)?\b[^\n]{0,512}?[ \t]-p(\S{1,256})"),
        1,
    ),
    (
        "assigned_secret_quoted",
        re.compile(
            rf"(?i)(?=[psctakmbr])(?:{SECRET_KEYS})(?:[_.-][a-z0-9_]{{1,32}})?(?![a-z0-9])[\"']?[ \t]*[:=][ \t]*"
            r"(?:\"((?:[^\"\\\r\n]|\\[^\r\n]){1,4096})\"|'([^'\r\n]{1,4096})')"
        ),
        -1,
    ),
    # A YAML block scalar (`password: |` or `>-`): the value is every following line
    # indented deeper than the key, so mask those lines rather than the indicator.
    (
        "assigned_secret",
        re.compile(
            rf"(?im)^([ \t]{{0,64}})[\w.-]{{0,64}}(?:{SECRET_KEYS})[\w.-]{{0,32}}[\"']?[ \t]*:"
            r"[ \t]*[|>][+-]?[0-9]?[ \t]*(?:#[^\n]{0,256})?\n"
            r"((?:\1[ \t]{1,64}[^\n]{0,4096}\n){0,199}\1[ \t]{1,64}[^\n]{0,4096})"
        ),
        2,
    ),
    (
        "assigned_secret",
        re.compile(
            # No left boundary so dbPassword, db_password and API_TOKEN all match.
            # Unquoted values run to the end of the line: passphrases have spaces and
            # any character, so over-masking the rest of the line is the safe side.
            rf"(?im)(?=[psctakmbr])(?:{SECRET_KEYS})(?:[_.-][a-z0-9_]{{1,32}})?(?![a-z0-9])[\"']?[ \t]*[:=][ \t]*"
            r"([^\s\"'](?:[^\r\n]{0,4094}[^\s])?)"
        ),
        1,
    ),
)
HIGH_ENTROPY = re.compile(r"[A-Za-z0-9+/=_-]{32,4096}")
LONG_DIGEST = re.compile(r"[0-9a-fA-F]{64}|[0-9a-fA-F]{128}")
# Any other hex run of 32+ characters may be a hash or key: flag it for review.
SHORT_HEX = re.compile(r"[0-9a-fA-F]{32,4096}")
XML_SECRET_EXTRA: tuple[tuple[str, re.Pattern[str], int], ...] = (
    (
        "xml_secret_value",
        re.compile(
            r"(?i)<add\s[^>]{0,256}?key=\"[^\"]{0,128}(?:password|secret|token|key)[^\"]{0,128}\""
            r"[^>]{0,256}?value=\"([^\"]{1,4096})\""
        ),
        1,
    ),
    (
        "xml_secret_cdata",
        re.compile(
            r"(?is)<([a-z0-9_.:-]{0,64}(?:password|passwd|secret|token|credential)[a-z0-9_.:-]{0,64})"
            r"(?:\s[^<>]{0,512})?>\s{0,64}<!\[CDATA\[((?:(?!\]\]>|<!\[CDATA\[).){1,4096})\]\]>"
        ),
        2,
    ),
    (
        "unattend_value",
        re.compile(r"(?is)<Password>\s{0,64}<Value>([^<]{1,4096})</Value>"),
        1,
    ),
)
PRIVATE_KEY_BEGIN = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
PRIVATE_KEY_END = re.compile(r"-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
# The lookahead on first letters only makes the scan faster.
SECRET_WORD = re.compile(rf"(?i)(?=[pstacbrimkudwsl])(?:{SECRET_WORDS})")
# What may stand between a secret keyword and the mask of its value: a name suffix,
# closing quotes or brackets, XML attributes, an assignment or connecting word, an
# encoding digit, opening quotes. Anything longer leaves the keyword unhandled.
KEYWORD_GAP = (
    r"[\w.-]{0,32}[\"'\]>)]{0,2}"
    r"(?:(?:\s[\w.:-]{1,64}=(?:\"[^\"<>\n]{0,128}\"|'[^'<>\n]{0,128}')){1,8}\s{0,4}/?>)?"
    r"[ \t]{0,8}(?:(?:[:=]{1,2}>?|->|is|was|by|ENC|REG_\w{1,16}|\d|value=|,)[ \t]{0,8}){0,2}"
    r"[\"'(\[]{0,2}(?:<!\[CDATA\[|\s{0,64}<value>)?"
)
LONE_CR = re.compile(r"\r(?!\n)")
MARKER = re.compile(r"\x00(\d{1,9})\x00")
HANDLED = re.compile(rf"(?i){KEYWORD_GAP}\x00")
# The keyword in a closing tag right after a mask: <password><mask></password>.
CLOSING_TAG = re.compile(r"\x00</[\w.:-]{0,64}$")
# Invisible format characters and full-width letters can hide a keyword from every
# rule; their presence alone asks for a human look.
OBFUSCATION = re.compile(r"[​-‏‪-‮⁠-⁤﻿！-～]")
# Base64 lines after a BEGIN marker whose END is missing (a truncated key).
KEY_LINES = re.compile(r"(?:\r?\n[A-Za-z0-9+/=]{4,20000})+")
MAX_KEY_BLOCK = 20_000
MARKER_LENGTH = 1 + 9 + 1  # NUL, index, NUL.
MAX_RECORDED_HITS = 10_000
# Redaction runs inside the request: the measured worst case is about 2.4 s/MB on the
# development host and about 3 s/MB on a slower one (many short masks; many `|  a:b`
# lines), so up to ~6 s at this cap. Bigger artifacts get no copy (fail closed)
# until redaction runs as a background job.
MAX_REDACTION_BYTES = 2 * 1024 * 1024


def _entropy(value: str) -> float:
    counts = Counter(value)
    return -sum(c / len(value) * math.log2(c / len(value)) for c in counts.values())


class _Lines:
    """Original line numbers for increasing offsets in one pass over masked text.

    A mask can hide line breaks (a key block, a multi-line value); `hidden` holds how
    many each marker removed, so every hit reports the line of the input text.
    """

    def __init__(
        self,
        text: str,
        marker: re.Pattern[str] | None = None,
        hidden: list[int] | None = None,
    ) -> None:
        self.text = text
        self.position = 0
        self.line = 1
        self.marker = marker
        self.hidden = hidden

    def at(self, index: int) -> int:
        self.line += self.text.count("\n", self.position, index)
        if self.marker is not None and self.hidden is not None:
            for found in self.marker.finditer(self.text, self.position, index):
                self.line += self.hidden[int(found.group(1))]
        self.position = max(self.position, index)
        return self.line


def redact_text(text: str) -> Redaction:
    hits: list[Hit] = []
    overflow = 0
    if "\x00" in text:
        # NUL bytes are not text (UTF-16 read as UTF-8 hides every keyword), and they
        # delimit the masks below: fail closed, no copy.
        return Redaction(None, unsupported="nul_bytes")
    # While rules run, masks are NUL-delimited markers. The input has no NUL, so it
    # can neither forge one, pass as already redacted, nor hide a keyword below.
    kinds: list[str] = []
    hidden: list[int] = []  # Line breaks each marker replaced.
    marker = MARKER
    handled = HANDLED

    def mask(kind: str, original: str) -> str:
        removed = original.count("\n")
        removed += sum(hidden[int(m.group(1))] for m in marker.finditer(original))
        kinds.append(kind)
        hidden.append(removed)
        return f"\x00{len(kinds) - 1}\x00"

    def lines_of(current: str) -> _Lines:
        return _Lines(current, marker, hidden)

    def record(hit: Hit) -> None:
        nonlocal overflow
        if len(hits) < MAX_RECORDED_HITS:
            hits.append(hit)
        else:
            overflow += 1

    # Private key blocks first, with a linear scan (no backtracking over long input).
    pieces_key: list[str] = []
    position = 0
    key_lines = _Lines(text)
    closing: re.Match[str] | None = None
    no_end = False
    for begin in PRIVATE_KEY_BEGIN.finditer(text):
        if begin.start() < position:
            continue
        # The next END marker is found once and reused, so many unclosed headers cost
        # one scan, not one window each.
        if not no_end and (closing is None or closing.start() < begin.end()):
            closing = PRIVATE_KEY_END.search(text, begin.end())
            no_end = closing is None
        if closing is not None and closing.end() - begin.end() <= MAX_KEY_BLOCK:
            stop = closing.end()
        else:
            # Unterminated (truncated) key: mask the key lines that follow it.
            body = KEY_LINES.match(text, begin.end(), begin.end() + MAX_KEY_BLOCK)
            if body is None:
                continue
            stop = body.end()
            record(
                Hit(
                    "unterminated_private_key",
                    key_lines.at(begin.start()),
                    Action.FLAGGED,
                )
            )
        pieces_key.append(text[position : begin.start()])
        pieces_key.append(mask("private_key", text[begin.start() : stop]))
        record(Hit("private_key", key_lines.at(begin.start()), Action.MASKED))
        position = stop
    pieces_key.append(text[position:])
    text = "".join(pieces_key)

    for kind, pattern, group in PATTERNS + XML_SECRET_EXTRA:
        pieces: list[str] = []
        last = 0
        lines = lines_of(text)
        name = kind.removesuffix("_quoted")
        for match in pattern.finditer(text):
            chosen = group
            if group == -1:  # Whichever quoting alternative matched.
                chosen = 1 if match.group(1) is not None else 2
            start, end = match.span(chosen)
            # A match that cuts into a marker takes the whole marker, so no fragment
            # of one (a NUL byte, an index) can reach the output.
            # Markers are at most MARKER_LENGTH long, so only a window is searched.
            for found in marker.finditer(
                text, max(0, start - MARKER_LENGTH), end + MARKER_LENGTH
            ):
                if found.start() < start < found.end():
                    start = found.start()
                if found.start() < end < found.end():
                    end = found.end()
            start = max(start, last)
            if end <= start or marker.fullmatch(text[start:end].strip()):
                continue  # Already masked by an earlier rule.
            pieces.append(text[last:start])
            record(Hit(name, lines.at(start), Action.MASKED))
            pieces.append(mask(name, text[start:end]))
            last = end
        pieces.append(text[last:])
        text = "".join(pieces)

    # A secret keyword is handled only when a mask follows it closely (`password =
    # <mask>`, `<password><mask>`) or closes it (`<mask></password>`). Anything else
    # (prose, a format no rule knows, a mask further along the line) is flagged for a
    # human to decide. One flag per line.
    lines = lines_of(text)
    flagged_line = -1
    for match in SECRET_WORD.finditer(text):
        if match.start() <= flagged_line:
            continue
        if handled.match(text, match.end()) or CLOSING_TAG.search(
            text, max(0, match.start() - 80), match.start()
        ):
            continue
        flagged_line = text.find("\n", match.start())
        flagged_line = len(text) if flagged_line == -1 else flagged_line
        record(Hit("unmasked_secret_keyword", lines.at(match.start()), Action.FLAGGED))

    # user:value@host left unmasked (no tool context): flag it, once per line.
    lines = lines_of(text)
    flagged_line = -1
    for match in UNMASKED_TARGET.finditer(text):
        if match.start() <= flagged_line:
            continue
        flagged_line = text.find("\n", match.start())
        flagged_line = len(text) if flagged_line == -1 else flagged_line
        record(
            Hit("unmasked_credential_shape", lines.at(match.start()), Action.FLAGGED)
        )

    # A lone carriage return ends a line for the person reading the file but not for
    # the line-anchored rules above, which can then miss a value: ask for a review.
    # Each is recorded on every line it occurs, so the preview can hide each one.
    for kind, pattern in (
        ("cr_line_breaks", LONE_CR),
        ("obfuscated_text", OBFUSCATION),
    ):
        lines = lines_of(text)
        last_line = 0
        for found in pattern.finditer(text):
            line = lines.at(found.start())
            if line != last_line:
                record(Hit(kind, line, Action.FLAGGED))
                last_line = line

    # Values that may be secrets but match no known format are flagged, not guessed.
    # This runs while masks are still markers, which no run can include, so input
    # text cannot claim to be redacted.
    lines = lines_of(text)
    for match in HIGH_ENTROPY.finditer(text):
        value = match.group()
        if LONG_DIGEST.fullmatch(value):
            continue  # SHA-256/512 digests are routine in evidence.
        if SHORT_HEX.fullmatch(value) or _entropy(value) >= 4.0:
            # 32/40 hex may be NT hashes or API keys as easily as MD5/SHA-1 digests.
            record(Hit("high_entropy_string", lines.at(match.start()), Action.FLAGGED))
    text = marker.sub(lambda m: f"[REDACTED:{kinds[int(m.group(1))]}]", text)
    if "\x00" in text:
        # Fail closed: a piece of a marker survived, so the masking is not trusted.
        return Redaction(None, unsupported="redaction_conflict")
    if overflow:
        hits.append(Hit("too_many_hits", 0, Action.FLAGGED))
    hits.sort(key=lambda hit: (hit.line, hit.kind))
    return Redaction(text, tuple(hits))


def redact(data: bytes, media_type: str) -> Redaction:
    """Redact text media types; everything else is unsupported and flagged."""
    if not (
        media_type.startswith("text/")
        or media_type in {"application/json", "application/xml"}
    ):
        return Redaction(None, unsupported="binary_media_type")
    if len(data) > MAX_REDACTION_BYTES:
        return Redaction(None, unsupported="too_large")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return Redaction(None, unsupported="undecodable_text")
    return redact_text(text)
