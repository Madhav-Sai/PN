"""Operator workflow for moving retrieval to a new embedding model, with rollback.

1. register(version, dimensions)  -> state 'building'; retrieval keeps using the active one
2. backfill(version, embed)       -> embeds every live chunk that lacks this version
3. activate(version)              -> refused until coverage is complete; the previous
                                     active version is retired, not deleted
Rollback is activate(previous): it needs the previous version to cover every live chunk,
so chunks added after the switch must be backfilled for it first.

Retrieval searches vectors of the active version only. Chunks added later are covered
by maintain_coverage(), which ingestion calls with the embedders it has; until then they
are found by lexical search, and `status` shows how many vectors are missing.

Usage (administrative DATABASE_URL or DATABASE_URL_FILE):
    python -m packages.database.embeddings status
    python -m packages.database.embeddings register VERSION DIMENSIONS
    python -m packages.database.embeddings activate VERSION
"""

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection

from packages.database.connection import database_url
from packages.database.models import EmbeddingVersion
from packages.database.retrieval import store_embedding

type Embedder = Callable[[Sequence[str]], Sequence[list[float]]]


class MigrationRefused(Exception):
    pass


@dataclass(frozen=True)
class VersionStatus:
    model_version: str
    dimensions: int
    state: str
    missing: int


# Chunks that retrieval can return now or after approval: not retired.
_LIVE_MISSING = text("""
    SELECT chunk.id, chunk.text
    FROM sentinel.knowledge_chunks AS chunk
    JOIN sentinel.knowledge_documents AS document ON document.id = chunk.document_id
    WHERE document.status <> 'retired'
      AND NOT EXISTS (
          SELECT 1 FROM sentinel.knowledge_embeddings AS embedding
          WHERE embedding.chunk_id = chunk.id AND embedding.model_version = :version)
    ORDER BY chunk.id
""")


def active_version(connection: Connection) -> str | None:
    return connection.execute(
        select(EmbeddingVersion.model_version).where(EmbeddingVersion.state == "active")
    ).scalar_one_or_none()


def register(connection: Connection, model_version: str, dimensions: int) -> None:
    """Add a building version; registering the same version and width again is a no-op."""
    connection.execute(
        insert(EmbeddingVersion)
        .values(model_version=model_version, dimensions=dimensions)
        .on_conflict_do_nothing()
    )
    existing = connection.execute(
        select(EmbeddingVersion.dimensions).where(
            EmbeddingVersion.model_version == model_version
        )
    ).scalar_one()
    if existing != dimensions:
        raise MigrationRefused(
            f"{model_version} is registered with {existing} dimensions"
        )


def missing(connection: Connection, model_version: str) -> list[tuple[UUID, str]]:
    return [
        (row.id, row.text)
        for row in connection.execute(_LIVE_MISSING, {"version": model_version})
    ]


def backfill(
    connection: Connection, model_version: str, embed: Embedder, *, batch: int = 64
) -> int:
    """Embed every live chunk missing this version. Returns how many were added."""
    pending = missing(connection, model_version)
    for start in range(0, len(pending), batch):
        part = pending[start : start + batch]
        vectors = embed([body for _, body in part])
        if len(vectors) != len(part):
            raise MigrationRefused("embedder returned the wrong number of vectors")
        for (chunk_id, _), vector in zip(part, vectors, strict=True):
            store_embedding(connection, chunk_id, model_version, list(vector))
    return len(pending)


def maintain_coverage(
    connection: Connection, embedders: Mapping[str, Embedder]
) -> dict[str, int]:
    """Backfill the active and building versions for which an embedder is given.
    Returns, per active or building version, how many live chunks still lack a vector."""
    versions = connection.execute(
        select(EmbeddingVersion.model_version).where(
            EmbeddingVersion.state.in_(("active", "building"))
        )
    ).scalars()
    gaps = {}
    for version in versions:
        if version in embedders:
            backfill(connection, version, embedders[version])
        gaps[version] = len(missing(connection, version))
    return gaps


def activate(connection: Connection, model_version: str) -> str | None:
    """Make this version the one retrieval uses. Returns the version it replaced."""
    # Serialise switches so two operators cannot both pass the coverage check.
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('sentinel.embeddings', 0))")
    )
    if not connection.execute(
        select(func.count()).where(EmbeddingVersion.model_version == model_version)
    ).scalar_one():
        raise MigrationRefused(f"{model_version} is not registered")
    gaps = len(missing(connection, model_version))
    if gaps:
        raise MigrationRefused(f"{model_version} is missing {gaps} chunk embeddings")
    previous = active_version(connection)
    if previous == model_version:
        return previous
    connection.execute(
        update(EmbeddingVersion)
        .where(EmbeddingVersion.state == "active")
        .values(state="retired")
    )
    connection.execute(
        update(EmbeddingVersion)
        .where(EmbeddingVersion.model_version == model_version)
        .values(state="active")
    )
    return previous


def status(connection: Connection) -> list[VersionStatus]:
    rows = connection.execute(
        select(
            EmbeddingVersion.model_version,
            EmbeddingVersion.dimensions,
            EmbeddingVersion.state,
        ).order_by(EmbeddingVersion.created_at)
    ).all()
    return [
        VersionStatus(row[0], row[1], row[2], len(missing(connection, row[0])))
        for row in rows
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m packages.database.embeddings")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    add = commands.add_parser("register")
    add.add_argument("version")
    add.add_argument("dimensions", type=int)
    switch = commands.add_parser("activate")
    switch.add_argument("version")
    args = parser.parse_args(argv)
    engine = create_engine(database_url(), hide_parameters=True)
    try:
        with engine.begin() as connection:
            if args.command == "register":
                register(connection, args.version, args.dimensions)
            elif args.command == "activate":
                previous = activate(connection, args.version)
                print(f"active: {args.version} (previous: {previous})")
            for row in status(connection):
                print(
                    f"{row.model_version}\t{row.dimensions}\t{row.state}\t{row.missing}"
                )
    except MigrationRefused as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
