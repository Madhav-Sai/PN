"""Allow-listed reference documents: manifest verification and stable chunking.

Nothing is fetched: a document is ingested only from a local file listed in a
manifest whose hash matches. Anchors come from the heading path, so adding or
reordering other sections never changes an existing section's anchor.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_CHUNK = 6000
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
HTML = re.compile(r"<[^>\n]{0,500}>")


class ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_name: Annotated[
        str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{2,199}$")
    ]
    title: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    version: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    license: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    source_url: (
        Annotated[str, StringConstraints(pattern=r"^https://\S+$", max_length=2048)]
        | None
    )
    published_at: date | None = None
    path: Annotated[
        str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9/_.-]{0,200}\.md$")
    ]
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int = Field(ge=1, le=1)
    documents: Annotated[tuple[ManifestEntry, ...], Field(min_length=1, max_length=500)]


class ManifestError(Exception):
    """The manifest or a listed file is not acceptable for ingestion."""


@dataclass(frozen=True)
class Chunk:
    index: int
    anchor: str
    text: str
    sha256: str


@dataclass(frozen=True)
class VerifiedDocument:
    entry: ManifestEntry
    content: str
    chunks: tuple[Chunk, ...]


def slug(text: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")
    return value[:60] or "section"


def chunk_markdown(text: str) -> tuple[Chunk, ...]:
    """Split by heading; anchor = heading path slug, de-duplicated deterministically."""
    text = HTML.sub("", text)  # Active or raw HTML content is never kept.
    sections: list[tuple[str, list[str]]] = []
    path: list[str] = []
    current: list[str] = []
    anchor = "preamble"
    for line in text.splitlines():
        match = HEADING.match(line)
        if match:
            if any(part.strip() for part in current):
                sections.append((anchor, current))
            level = len(match[1])
            path = path[: level - 1] + [slug(match[2])]
            anchor = ".".join(path)[:180]
            current = [line]
        else:
            current.append(line)
    if any(part.strip() for part in current):
        sections.append((anchor, current))

    chunks: list[Chunk] = []
    seen: dict[str, int] = {}
    for anchor_name, lines in sections:
        body = "\n".join(lines).strip()
        for offset in range(0, len(body), MAX_CHUNK):
            piece = body[offset : offset + MAX_CHUNK]
            name = (
                anchor_name
                if offset == 0
                else f"{anchor_name}.part{offset // MAX_CHUNK + 1}"
            )
            seen[name] = seen.get(name, 0) + 1
            if seen[name] > 1:
                name = f"{name}-{seen[name]}"
            chunks.append(
                Chunk(
                    len(chunks), name, piece, hashlib.sha256(piece.encode()).hexdigest()
                )
            )
    return tuple(chunks)


def load_manifest(path: Path) -> tuple[VerifiedDocument, ...]:
    root = path.parent.resolve()
    try:
        manifest = Manifest.model_validate(json.loads(path.read_text("utf-8")))
    except (OSError, ValueError) as error:
        raise ManifestError(f"invalid manifest: {type(error).__name__}") from None
    documents = []
    for entry in manifest.documents:
        file = (root / entry.path).resolve()
        if root not in file.parents or file.is_symlink():
            raise ManifestError(
                f"{entry.source_name}: path escapes the manifest directory"
            )
        try:
            data = file.read_bytes()
        except OSError:
            raise ManifestError(f"{entry.source_name}: file missing") from None
        if hashlib.sha256(data).hexdigest() != entry.sha256:
            raise ManifestError(f"{entry.source_name}: checksum mismatch")
        content = data.decode("utf-8")
        documents.append(VerifiedDocument(entry, content, chunk_markdown(content)))
    return tuple(documents)
