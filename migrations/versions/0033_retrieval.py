"""Lexical and vector retrieval over knowledge chunks.

Embeddings are stored per model version (see M4-12). Visibility always comes from
the document's row security, applied before any ranking.
"""

from alembic import op

revision = "0033_retrieval"
down_revision = "0032_knowledge"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
DIMENSIONS = 384


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""
        ALTER TABLE sentinel.knowledge_chunks
        ADD COLUMN search tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
    """)
    op.execute(
        "CREATE INDEX ix_sentinel_knowledge_chunks_search "
        "ON sentinel.knowledge_chunks USING gin (search)"
    )
    op.execute(f"""
        CREATE TABLE sentinel.knowledge_embeddings (
            chunk_id uuid NOT NULL REFERENCES sentinel.knowledge_chunks (id),
            model_version varchar(80) NOT NULL,
            embedding vector({DIMENSIONS}) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (chunk_id, model_version),
            CONSTRAINT ck_embedding_model_version
                CHECK (model_version ~ '^[a-z0-9][a-z0-9._:-]{{0,79}}$')
        )
    """)
    op.execute("""
        CREATE TRIGGER knowledge_embeddings_append_only
        BEFORE UPDATE OR DELETE ON sentinel.knowledge_embeddings
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    op.execute("ALTER TABLE sentinel.knowledge_embeddings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.knowledge_embeddings FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.knowledge_embeddings TO sentinel_runtime")
    op.execute(
        "GRANT INSERT (chunk_id, model_version, embedding) ON sentinel.knowledge_embeddings "
        "TO sentinel_runtime"
    )
    # Visible exactly when the chunk (and so its document) is visible.
    op.execute("""
        CREATE POLICY read_knowledge_embeddings ON sentinel.knowledge_embeddings
        FOR SELECT TO sentinel_runtime
        USING (EXISTS (
            SELECT 1 FROM sentinel.knowledge_chunks AS chunk
            WHERE chunk.id = knowledge_embeddings.chunk_id))
    """)
    op.execute(f"""
        CREATE POLICY add_knowledge_embeddings ON sentinel.knowledge_embeddings
        FOR INSERT TO sentinel_runtime
        WITH CHECK (EXISTS (
            SELECT 1 FROM sentinel.knowledge_chunks AS chunk
            JOIN sentinel.knowledge_documents AS document ON document.id = chunk.document_id
            WHERE chunk.id = knowledge_embeddings.chunk_id
              AND document.namespace = 'tenant' AND document.org_id = {TENANT}
              AND document.status = 'draft'))
    """)


def downgrade() -> None:
    op.execute("DROP TABLE sentinel.knowledge_embeddings")
    op.execute("DROP INDEX sentinel.ix_sentinel_knowledge_chunks_search")
    op.execute("ALTER TABLE sentinel.knowledge_chunks DROP COLUMN search")
