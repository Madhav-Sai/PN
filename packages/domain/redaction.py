"""Mask known secret formats in text evidence and flag what cannot be decided.

The report never contains secret values: only the kind, line number and action.
Ambiguous content (high-entropy strings, binary data) is flagged for human review,
and a derived copy with any flag must not be shared without that review.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum

REDACTOR = "pn-redactor"
VERSION = "1"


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
    r"|auth[_-]?token|api[_-]?key|apikey|private[_-]?key|session[_-]?id|cookie"
)

# Order matters: whole blocks first, then specific token formats, then generic assignments.
PATTERNS: tuple[tuple[str, re.Pattern[str], int], ...] = (
    (
        "private_key",
        re.compile(
            r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----[\s\S]{0,20000}?-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----"
        ),
        0,
    ),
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
            r"(?i)\b(authorization|proxy-authorization)(\s*[:=]\s*)(?:bearer|basic|token|digest|negotiate|ntlm)\s+([^\s\"',;]{4,4096})"
        ),
        3,
    ),
    (
        "url_credentials",
        re.compile(
            r"(?i)\b[a-z][a-z0-9+.-]{1,20}://([^\s:/@\"']{1,256}):([^\s@/\"']{1,256})@"
        ),
        2,
    ),
    (
        "assigned_secret",
        re.compile(
            # Underscore and dot count as separators so db_password and API_TOKEN match.
            rf"(?i)(?<![A-Za-z0-9])(?:{SECRET_KEYS})(?![A-Za-z0-9])"
            rf"(\"?\s*[:=]\s*\"?)(?!\[REDACTED:)([^\s\"',;&<>]{{4,4096}})"
        ),
        2,
    ),
)
HIGH_ENTROPY = re.compile(r"[A-Za-z0-9+/=_-]{32,4096}")
HEX_DIGEST = re.compile(
    r"[0-9a-fA-F]{32}|[0-9a-fA-F]{40}|[0-9a-fA-F]{64}|[0-9a-fA-F]{128}"
)


def _entropy(value: str) -> float:
    counts = Counter(value)
    return -sum(c / len(value) * math.log2(c / len(value)) for c in counts.values())


def _line(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def redact_text(text: str) -> Redaction:
    hits: list[Hit] = []
    for kind, pattern, group in PATTERNS:
        pieces: list[str] = []
        last = 0
        for match in pattern.finditer(text):
            start, end = match.span(group)
            pieces.append(text[last:start])
            pieces.append(f"[REDACTED:{kind}]")
            last = end
            hits.append(Hit(kind, _line(text, start), Action.MASKED))
        pieces.append(text[last:])
        text = "".join(pieces)

    # Long random-looking strings may be secrets we cannot classify: flag, do not guess.
    for match in HIGH_ENTROPY.finditer(text):
        value = match.group()
        if "REDACTED" in value or HEX_DIGEST.fullmatch(value):
            continue  # Hashes are expected in evidence and are not credentials.
        if _entropy(value) >= 4.0:
            hits.append(
                Hit("high_entropy_string", _line(text, match.start()), Action.FLAGGED)
            )
    hits.sort(key=lambda hit: (hit.line, hit.kind))
    return Redaction(text, tuple(hits))


def redact(data: bytes, media_type: str) -> Redaction:
    """Redact text media types; everything else is unsupported and flagged."""
    if not (
        media_type.startswith("text/")
        or media_type in {"application/json", "application/xml"}
    ):
        return Redaction(None, unsupported="binary_media_type")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return Redaction(None, unsupported="undecodable_text")
    return redact_text(text)
