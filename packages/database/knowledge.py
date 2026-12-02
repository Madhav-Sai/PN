"""Operator ingestion of allow-listed curated reference documents.

Usage (operator, administrative DATABASE_URL or DATABASE_URL_FILE):
    python -m packages.database.knowledge fixtures/knowledge/v1/manifest.json --approved-by UUID
"""

import argparse
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine, insert, select, update
from sqlalchemy.engine import Connection

from packages.database.connection import database_url
from packages.database.embeddings import Embedder, maintain_coverage
from packages.database.models import KnowledgeChunk, KnowledgeDocument
from packages.domain.knowledge import ManifestError, VerifiedDocument, load_manifest


def ingest_curated(
    connection: Connection,
    documents: tuple[VerifiedDocument, ...],
    approved_by: UUID,
    embedders: Mapping[str, Embedder] | None = None,
) -> dict[str, str]:
    """Insert each document once; identical re-ingestion is a no-op, changes are refused.

    With embedders (model version -> embedder), new chunks are embedded for those active
    or building versions, so vector retrieval keeps full coverage after a switch."""
    outcome: dict[str, str] = {}
    for document in documents:
        entry = document.entry
        existing = connection.execute(
            select(KnowledgeDocument.id, KnowledgeDocument.content_sha256).where(
                KnowledgeDocument.namespace == "curated",
                KnowledgeDocument.source_name == entry.source_name,
                KnowledgeDocument.version == entry.version,
            )
        ).one_or_none()
        if existing is not None:
            if existing.content_sha256 != entry.sha256:
                raise ManifestError(
                    f"{entry.source_name} {entry.version}: content changed; bump the version"
                )
            outcome[entry.source_name] = "unchanged"
            continue
        document_id = connection.execute(
            insert(KnowledgeDocument)
            .values(
                namespace="curated",
                title=entry.title,
                source_name=entry.source_name,
                source_url=entry.source_url,
                version=entry.version,
                license=entry.license,
                published_at=entry.published_at,
                retrieved_at=datetime.now(UTC),
                content_sha256=entry.sha256,
                classification="public",
            )
            .returning(KnowledgeDocument.id)
        ).scalar_one()
        for chunk in document.chunks:
            connection.execute(
                insert(KnowledgeChunk).values(
                    document_id=document_id,
                    chunk_index=chunk.index,
                    anchor=chunk.anchor,
                    text=chunk.text,
                    text_sha256=chunk.sha256,
                )
            )
        connection.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id)
            .values(status="approved", approved_by=approved_by)
        )
        outcome[entry.source_name] = f"ingested {len(document.chunks)} chunks"
    if embedders:
        maintain_coverage(connection, embedders)
    return outcome


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m packages.database.knowledge")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--approved-by", type=UUID, required=True)
    args = parser.parse_args(argv)
    try:
        documents = load_manifest(args.manifest)
    except ManifestError as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    engine = create_engine(database_url(), hide_parameters=True)
    try:
        with engine.begin() as connection:
            for name, result in ingest_curated(
                connection, documents, args.approved_by
            ).items():
                print(f"{name}: {result}")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
