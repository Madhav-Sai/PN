"""Structured JSON logs (M7-08): one JSON object per line on standard error.

Every record carries time, level, logger, event and the request's correlation ID.
Extra fields are scrubbed before they are written:
  * a field whose name suggests a secret (password, token, cookie, key...) is
    replaced by "[redacted]", whatever its value;
  * string values pass through the evidence redactor, so a credential that slips
    into an ordinary field is masked; text it cannot check, or in which it finds
    a secret keyword it cannot mask, is withheld whole;
  * values are bounded, and nested structures are flattened to bounded JSON.
Exception messages can carry data, so only the exception type is logged.

Debug logs are not the audit log: audit events stay in the database hash chain.
"""

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from packages.database.audit import correlation
from packages.domain.redaction import redact_text

SECRET_NAME = re.compile(
    r"(?i)(pass(word|wd|phrase)?|secret|token|cookie|session|authori[sz]ation|"
    r"api[_-]?key|private|credential|bearer|^key$|_key$|signature|nonce|verifier|"
    r"^code$|_code$|authcode|^auth|dsn|community|kennwort|contrase|mot_de_passe)"
)
STANDARD = frozenset(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}
MAX_VALUE = 500


def _scrub(name: str, value: Any) -> Any:
    if SECRET_NAME.search(name):
        return "[redacted]"
    if value is None or isinstance(value, bool | int | float):
        return value
    if not isinstance(value, str):
        try:
            value = json.dumps(value, default=str, sort_keys=True)
        except (TypeError, ValueError):
            value = repr(value)
    value = value[: MAX_VALUE * 2]
    result = redact_text(value)
    # Flagged-but-unmasked hits (a secret keyword with its value) are withheld whole.
    if result.text is None or result.ambiguous:
        return "[withheld]"
    text = result.text
    return text if len(text) <= MAX_VALUE else text[: MAX_VALUE - 1] + "…"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": _scrub("event", record.getMessage()),
        }
        current = correlation.get()
        if current is not None:
            event["correlation_id"] = str(current)
        for name, value in vars(record).items():
            if name not in STANDARD and not name.startswith("_"):
                event[name] = _scrub(name, value)
        if record.exc_info and record.exc_info[0] is not None:
            event["exception"] = record.exc_info[0].__name__
        return json.dumps(event, sort_keys=True, ensure_ascii=False)


def configure_logging(level: str = "INFO", stream: Any = None) -> None:
    """Route the root logger to JSON on stderr. Safe to call more than once."""
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter())
    handler.set_name("pn-json")
    root = logging.getLogger()
    root.handlers = [h for h in root.handlers if h.get_name() != "pn-json"]
    root.addHandler(handler)
    root.setLevel(level)
    # Uvicorn's own access log prints raw paths with query strings; ours replaces it.
    logging.getLogger("uvicorn.access").disabled = True
