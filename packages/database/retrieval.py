"""Lexical and vector retrieval over approved knowledge, filtered before ranking.

Visibility is decided by the database twice: the knowledge tables' row security limits
a tenant transaction to curated documents and its own organisation's documents, and the
query below additionally requires approved status, the caller's namespace rules and a
classification ceiling. Ranking only ever sees rows that passed every filter.
"""

import hashlib
import math
import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from packages.domain.policy import CLASSIFICATION_RANK
from packages.domain.scope import Classification

DIMENSIONS = 384
MOCK_MODEL_VERSION = "mock-hash-384:1"
MAX_QUERY = 1000
MAX_LIMIT = 20
RRF_K = 60
_TOKEN = re.compile(r"[a-z0-9]+")


def mock_embedding(content: str) -> list[float]:
    """Deterministic hashed bag-of-words vector, for tests and offline development only."""
    vector = [0.0] * DIMENSIONS
    for token in _TOKEN.findall(content.lower()):
        digest = hashlib.sha256(token.encode()).digest()
        index = int.from_bytes(digest[:4], "big") % DIMENSIONS
        vector[index] += 1.0 if digest[4] % 2 else -1.0
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


MAX_DIMENSIONS = 4096


def vector_literal(values: list[float]) -> str:
    """Text form pgvector accepts; the database checks width against the model version."""
    if not 1 <= len(values) <= MAX_DIMENSIONS or not all(
        math.isfinite(v) for v in values
    ):
        raise ValueError(f"embeddings must be 1-{MAX_DIMENSIONS} finite numbers")
    return "[" + ",".join(repr(float(value)) for value in values) + "]"


@dataclass(frozen=True)
class Passage:
    chunk_id: UUID
    document_id: UUID
    namespace: str
    classification: str
    title: str
    source_name: str
    version: str
    anchor: str
    text: str
    score: float


def allowed_classifications(ceiling: Classification) -> list[str]:
    limit = CLASSIFICATION_RANK[ceiling]
    return [c.value for c, rank in CLASSIFICATION_RANK.items() if rank <= limit]


# Every filter is in this WHERE clause; both rankers below share it.
_VISIBLE = """
    document.status = 'approved'
    AND document.classification IN :classifications
    AND (document.namespace = 'curated'
         OR (:include_tenant AND document.namespace = 'tenant'
             AND document.org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid))
"""
_COLUMNS = """
    chunk.id AS chunk_id, document.id AS document_id, document.namespace,
    document.classification, document.title, document.source_name, document.version,
    chunk.anchor, chunk.text
"""

_LEXICAL = text(f"""
    SELECT {_COLUMNS}, ts_rank_cd(chunk.search, query) AS score
    FROM sentinel.knowledge_chunks AS chunk
    JOIN sentinel.knowledge_documents AS document ON document.id = chunk.document_id,
         websearch_to_tsquery('english', :query) AS query
    WHERE {_VISIBLE} AND chunk.search @@ query
    ORDER BY score DESC, chunk.id
    LIMIT :candidates
""").bindparams(bindparam("classifications", expanding=True))

_VECTOR = text(f"""
    SELECT {_COLUMNS}, 1 - (embedding.embedding <=> CAST(:vector AS vector)) AS score
    FROM sentinel.knowledge_embeddings AS embedding
    JOIN sentinel.knowledge_chunks AS chunk ON chunk.id = embedding.chunk_id
    JOIN sentinel.knowledge_documents AS document ON document.id = chunk.document_id
    WHERE {_VISIBLE} AND embedding.model_version = :model_version
    ORDER BY embedding.embedding <=> CAST(:vector AS vector), chunk.id
    LIMIT :candidates
""").bindparams(bindparam("classifications", expanding=True))


def retrieve(
    connection: Connection,
    query: str,
    *,
    ceiling: Classification,
    include_tenant: bool = True,
    embedding: list[float] | None = None,
    model_version: str | None = None,
    limit: int = 5,
) -> list[Passage]:
    """Return up to `limit` passages, fusing lexical and vector ranks (reciprocal rank).

    Vector search runs only when both an embedding and its model version are given and
    that version is the active one, so vectors from different embedding models are never
    compared and a building or retired version is never searched. Otherwise only the
    lexical ranking is used.
    """
    query = query.strip()
    if not query or len(query) > MAX_QUERY:
        raise ValueError(f"query must be 1-{MAX_QUERY} characters")
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    if (embedding is None) != (model_version is None):
        raise ValueError("embedding and model_version go together")
    parameters: dict[str, object] = {
        "classifications": allowed_classifications(ceiling),
        "include_tenant": include_tenant,
        "candidates": limit * 4,
    }
    if embedding is not None:
        version = connection.execute(
            text(
                "SELECT dimensions, state FROM sentinel.embedding_versions "
                "WHERE model_version = :model_version"
            ),
            {"model_version": model_version},
        ).one_or_none()
        if version is None or version.state != "active":
            embedding = None  # not the version retrieval uses: lexical only
        elif version.dimensions != len(embedding):
            raise ValueError("query embedding width does not match its model version")
    rankings = [
        connection.execute(_LEXICAL, {**parameters, "query": query}).mappings().all()
    ]
    if embedding is not None:
        rankings.append(
            connection.execute(
                _VECTOR,
                {
                    **parameters,
                    "vector": vector_literal(embedding),
                    "model_version": model_version,
                },
            )
            .mappings()
            .all()
        )
    fused: dict[UUID, float] = {}
    rows: dict[UUID, dict[str, object]] = {}
    for ranking in rankings:
        for position, row in enumerate(ranking):
            chunk_id = row["chunk_id"]
            fused[chunk_id] = fused.get(chunk_id, 0.0) + 1.0 / (RRF_K + position + 1)
            rows.setdefault(chunk_id, dict(row))
    order = sorted(fused, key=lambda chunk_id: (-fused[chunk_id], str(chunk_id)))
    return [
        Passage(**{**rows[chunk_id], "score": fused[chunk_id]})  # type: ignore[arg-type]
        for chunk_id in order[:limit]
    ]


def store_embedding(
    connection: Connection, chunk_id: UUID, model_version: str, values: list[float]
) -> None:
    """Record a chunk's embedding for one model version. Rows are append-only."""
    vector = vector_literal(values)
    connection.execute(
        text(
            "INSERT INTO sentinel.knowledge_embeddings (chunk_id, model_version, embedding) "
            "VALUES (:chunk_id, :model_version, CAST(:vector AS vector))"
        ),
        {
            "chunk_id": chunk_id,
            "model_version": model_version,
            "vector": vector,
        },
    )
