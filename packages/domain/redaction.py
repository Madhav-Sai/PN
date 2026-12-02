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
)
SECRET_WORDS = r"password|passwd|secret|token|api[_-]?key|apikey|credential"

# Order matters: whole blocks first, then specific formats, then generic assignments.
# Every quantifier is bounded, so matching stays linear in the input size.
PATTERNS: tuple[tuple[str, re.Pattern[str], int], ...] = (
    # secretsdump / hashdump / nxc output: user:rid:LM:NT::: anywhere on a line.
    (
        "ntlm_hash",
        re.compile(
            r"(?<![\w$])([^:\s]{1,256}:\d{1,10}:)([0-9A-Fa-f]{32}:[0-9A-Fa-f]{32})(:::)"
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
        re.compile(r"(?m)^[^:\s]{1,64}:(\$(?:apr1|2[aby]|1|5|6)\$[^\s:]{4,200})"),
        1,
    ),
    # impacket style DOMAIN/user:password@host
    (
        "impacket_credentials",
        re.compile(
            r"(?<![\w/])[\w.-]{1,64}/[\w.$-]{1,64}:([^\s@:]{1,256})@[\w.-]{1,253}"
        ),
        1,
    ),
    (
        "smb_user_password",
        re.compile(r"(?i)(?:^|\s)-U\s+['\"]?[^\s%'\"]{1,64}%([^\s'\"]{1,256})"),
        1,
    ),
    ("rdp_password", re.compile(r"(?i)(?:^|\s)/p:(['\"]?)([^\s'\"]{1,256})\1"), 2),
    # Credential flags of common assessment and admin tools, on the same line.
    (
        "tool_password",
        re.compile(
            r"(?im)\b(?:nxc|netexec|crackmapexec|cme|sshpass|ldapsearch|redis-cli|evil-winrm|"
            r"hydra|snmpwalk|snmpget|onesixtyone|psexec(?:64)?(?:\.py|\.exe)?|paexec|winexe|"
            r"wmiexec\.py|smbexec\.py|sqlcmd|osql|bcp|smbmap|xfreerdp|runas)\b"
            r"[^\n]{0,500}?\s(?:-p|-w|-a|-c|-P|--password|--pass)(?:\s+|=)"
            r"(['\"]?)([^\s'\"]{1,256})\1"
        ),
        2,
    ),
    (
        "http_basic_user",
        re.compile(
            r"(?i)\b(?:curl|wget|http|httpie)\b[^\n]{0,500}?\s(?:-u|--user|--auth|-a)"
            r"(?:\s+|=)(['\"]?)[^\s:'\"]{0,256}:([^\s'\"]{1,256})\1"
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
            r"(?:bearer|basic|token|digest|negotiate|ntlm)\s+([^\s\"',;]{4,4096})"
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
            r"|key[ \t]+(?=7[ \t])"
            # Line and console passwords: ` password 7 0822455D0A16`, ` secret 0 x`.
            r"|password|secret)[ \t]+(?:\d[ \t]+)?(?![:=])(\S{1,512})"
        ),
        1,
    ),
    # SNMPv3 users: ... auth sha <key> priv aes 128 <key>
    (
        "snmpv3_key",
        re.compile(
            r"(?i)\b(?:auth[ \t]+(?:md5|sha[0-9-]{0,8})"
            r"|priv[ \t]+(?:3des|des[0-9]{0,3}|aes(?:[ \t]+\d{3})?))[ \t]+(\S{1,256})"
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
            rf"(?i)(?:{SECRET_KEYS})(?![a-z0-9])[\"']?[ \t]*[:=][ \t]*"
            r"(?:\"([^\"\r\n]{1,4096})\"|'([^'\r\n]{1,4096})')"
        ),
        -1,
    ),
    (
        "assigned_secret",
        re.compile(
            # No left boundary so dbPassword, db_password and API_TOKEN all match.
            # Unquoted values run to the end of the line: passphrases have spaces and
            # any character, so over-masking the rest of the line is the safe side.
            rf"(?im)(?:{SECRET_KEYS})(?![a-z0-9])[\"']?[ \t]*[:=][ \t]*"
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
            r"(?:\s[^<>]{0,512})?>\s{0,64}<!\[CDATA\[(.{1,4096}?)\]\]>"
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
# Our own masks. A value that is exactly one is already redacted; anything else that
# merely starts with "[REDACTED:" is attacker-controllable text and is masked.
REDACTION_TOKEN = re.compile(r"\[(?:REDACTED|FLAGGED):[a-z0-9_]{1,64}\]")
SECRET_WORD = re.compile(rf"(?i)(?:{SECRET_WORDS})")
MAX_KEY_BLOCK = 20_000
MAX_RECORDED_HITS = 10_000
# Redaction runs inside the request at up to ~2.5 s/MB on hostile input; bigger
# artifacts get no copy (fail closed) until redaction runs as a background job.
MAX_REDACTION_BYTES = 8 * 1024 * 1024


def _entropy(value: str) -> float:
    counts = Counter(value)
    return -sum(c / len(value) * math.log2(c / len(value)) for c in counts.values())


class _Lines:
    """Line numbers for increasing offsets in one pass over the text."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.position = 0
        self.line = 1

    def at(self, index: int) -> int:
        self.line += self.text.count("\n", self.position, index)
        self.position = index
        return self.line


def redact_text(text: str) -> Redaction:
    hits: list[Hit] = []
    overflow = 0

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
    for begin in PRIVATE_KEY_BEGIN.finditer(text):
        if begin.start() < position:
            continue
        # The next END marker is found once and reused, so many unclosed headers cost
        # one scan, not one window each.
        if closing is None or closing.start() < begin.end():
            closing = PRIVATE_KEY_END.search(text, begin.end())
            if closing is None:
                break
        if closing.end() - begin.end() > MAX_KEY_BLOCK:
            continue
        pieces_key.append(text[position : begin.start()])
        pieces_key.append("[REDACTED:private_key]")
        record(Hit("private_key", key_lines.at(begin.start()), Action.MASKED))
        position = closing.end()
    pieces_key.append(text[position:])
    text = "".join(pieces_key)

    for kind, pattern, group in PATTERNS + XML_SECRET_EXTRA:
        pieces: list[str] = []
        last = 0
        lines = _Lines(text)
        for match in pattern.finditer(text):
            chosen = group
            if group == -1:  # Whichever quoting alternative matched.
                chosen = 1 if match.group(1) is not None else 2
            if REDACTION_TOKEN.fullmatch(match.group(chosen).strip()):
                continue
            start, end = match.span(chosen)
            pieces.append(text[last:start])
            pieces.append(f"[REDACTED:{kind.removesuffix('_quoted')}]")
            last = end
            record(Hit(kind.removesuffix("_quoted"), lines.at(start), Action.MASKED))
        pieces.append(text[last:])
        text = "".join(pieces)

    # A secret keyword on a line where nothing was masked: no rule understood it, so a
    # human decides. Keywords in prose are flagged too; that only asks for a review.
    lines = _Lines(text)
    line_end = -1
    for match in SECRET_WORD.finditer(text):
        if match.start() <= line_end:
            continue
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.start())
        line_end = len(text) if line_end == -1 else line_end
        if "[REDACTED:" not in text[line_start:line_end]:
            record(
                Hit("unmasked_secret_keyword", lines.at(match.start()), Action.FLAGGED)
            )

    # Values that may be secrets but match no known format are flagged, not guessed.
    lines = _Lines(text)
    for match in HIGH_ENTROPY.finditer(text):
        value = match.group()
        if "REDACTED" in value or LONG_DIGEST.fullmatch(value):
            continue  # SHA-256/512 digests are routine in evidence.
        if SHORT_HEX.fullmatch(value) or _entropy(value) >= 4.0:
            # 32/40 hex may be NT hashes or API keys as easily as MD5/SHA-1 digests.
            record(Hit("high_entropy_string", lines.at(match.start()), Action.FLAGGED))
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
