"""Content checks for quarantined uploads. Declared types are verified against bytes."""

import json
from enum import StrEnum

TEXT_TYPES = frozenset({"text/plain", "text/csv"})
XML_TYPES = frozenset({"application/xml", "text/xml"})
ALLOWED_TYPES = (
    TEXT_TYPES
    | XML_TYPES
    | {
        "application/json",
        "application/zip",
        "image/png",
        "image/jpeg",
    }
)
PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff"
# A local file header; an empty archive (end record only) has nothing to import.
ZIP = b"PK\x03\x04"
UTF8_BOM = b"\xef\xbb\xbf"


class UploadRejection(StrEnum):
    UNSUPPORTED_TYPE = "unsupported_media_type"
    ENCODED = "content_encoding_not_allowed"
    EMPTY = "empty_payload"
    TOO_LARGE = "payload_too_large"
    TYPE_MISMATCH = "content_does_not_match_type"
    INVALID_TEXT = "invalid_utf8_text"
    XML_ENTITY = "xml_entity_declaration"
    INVALID_JSON = "invalid_json"


def media_type(header: str | None) -> str | None:
    """The bare media type from a Content-Type header, lower-cased."""
    if header is None:
        return None
    value = header.split(";", 1)[0].strip().lower()
    return value or None


def _text(data: bytes) -> str | None:
    try:
        text = data.removeprefix(UTF8_BOM).decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None
    # NUL and other C0 controls besides whitespace indicate binary content.
    if any(ord(c) < 32 and c not in "\t\n\r" for c in text):
        return None
    return text


def check_content(declared: str, data: bytes) -> UploadRejection | None:
    """Return why the bytes are unacceptable for the declared type, or None."""
    if declared not in ALLOWED_TYPES:
        return UploadRejection.UNSUPPORTED_TYPE
    if not data:
        return UploadRejection.EMPTY
    if declared == "image/png":
        return None if data.startswith(PNG) else UploadRejection.TYPE_MISMATCH
    if declared == "image/jpeg":
        return None if data.startswith(JPEG) else UploadRejection.TYPE_MISMATCH
    if declared == "application/zip":
        # Contents are checked only inside the isolated parser, never in the API.
        return None if data.startswith(ZIP) else UploadRejection.TYPE_MISMATCH

    text = _text(data)
    if text is None:
        return UploadRejection.INVALID_TEXT
    if declared in XML_TYPES:
        if not text.lstrip().startswith("<"):
            return UploadRejection.TYPE_MISMATCH
        # Defence in depth; the isolated parser also disables entity expansion.
        if "<!entity" in text.lower():
            return UploadRejection.XML_ENTITY
    if declared == "application/json":
        try:
            json.loads(text)
        except (ValueError, RecursionError):
            return UploadRejection.INVALID_JSON
    return None
