"""Registry of embedding model versions so re-embedding can be staged and rolled back.

Each version's vectors live in their own rows keyed by model_version, so an old and a
new index never mix. Exactly one version is active at a time; the previous one stays
retired (not deleted) so it can be re-activated if the new model misbehaves.
"""

from alembic import op

revision = "0034_embedding_versions"
down_revision = "0033_retrieval"
branch_labels = None
depends_on = None

GUARD = """
CREATE FUNCTION sentinel.check_embedding() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
DECLARE
    expected integer;
BEGIN
    SELECT dimensions INTO expected FROM sentinel.embedding_versions
    WHERE model_version = NEW.model_version;
    IF expected IS NULL OR public.vector_dims(NEW.embedding) <> expected THEN
        RAISE EXCEPTION 'embedding does not match its model version'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""

VERSION_GUARD = """
CREATE FUNCTION sentinel.protect_embedding_version() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'embedding versions are kept for rollback' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.model_version, NEW.dimensions, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.model_version, OLD.dimensions, OLD.created_at) THEN
        RAISE EXCEPTION 'embedding version identity is immutable' USING ERRCODE = '23514';
    END IF;
    IF NEW.state = 'building' AND OLD.state <> 'building' THEN
        RAISE EXCEPTION 'a used embedding version cannot return to building'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.state = 'active' AND OLD.state <> 'active' THEN
        NEW.activated_at := now();
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.execute("""
        CREATE TABLE sentinel.embedding_versions (
            model_version varchar(80) PRIMARY KEY,
            dimensions integer NOT NULL,
            state varchar(8) NOT NULL DEFAULT 'building',
            created_at timestamptz NOT NULL DEFAULT now(),
            activated_at timestamptz,
            CONSTRAINT ck_embedding_version_name
                CHECK (model_version ~ '^[a-z0-9][a-z0-9._:-]{0,79}$'),
            CONSTRAINT ck_embedding_version_dimensions
                CHECK (dimensions BETWEEN 1 AND 4096),
            CONSTRAINT ck_embedding_version_state
                CHECK (state IN ('building', 'active', 'retired')),
            CONSTRAINT ck_embedding_version_activation
                CHECK (state = 'building' OR activated_at IS NOT NULL)
        )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_embedding_version_active "
        "ON sentinel.embedding_versions (state) WHERE state = 'active'"
    )
    # Versions already in use before the registry existed are kept, retired.
    op.execute("""
        INSERT INTO sentinel.embedding_versions
            (model_version, dimensions, state, activated_at)
        SELECT DISTINCT model_version, 384, 'retired', now()
        FROM sentinel.knowledge_embeddings
    """)
    op.execute(VERSION_GUARD)
    op.execute("""
        CREATE TRIGGER embedding_version_guard
        BEFORE UPDATE OR DELETE ON sentinel.embedding_versions
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_embedding_version()
    """)
    op.execute("GRANT SELECT ON sentinel.embedding_versions TO sentinel_runtime")

    # Different models have different widths; each row is checked against its version.
    op.execute(
        "ALTER TABLE sentinel.knowledge_embeddings ALTER COLUMN embedding TYPE vector"
    )
    op.execute("""
        ALTER TABLE sentinel.knowledge_embeddings
        ADD CONSTRAINT fk_knowledge_embedding_version FOREIGN KEY (model_version)
        REFERENCES sentinel.embedding_versions (model_version)
    """)
    op.execute(GUARD)
    op.execute("""
        CREATE TRIGGER knowledge_embedding_dimensions
        BEFORE INSERT ON sentinel.knowledge_embeddings
        FOR EACH ROW EXECUTE FUNCTION sentinel.check_embedding()
    """)


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER knowledge_embedding_dimensions ON sentinel.knowledge_embeddings"
    )
    op.execute("DROP FUNCTION sentinel.check_embedding()")
    op.execute(
        "ALTER TABLE sentinel.knowledge_embeddings "
        "DROP CONSTRAINT fk_knowledge_embedding_version"
    )
    op.execute(
        "ALTER TABLE sentinel.knowledge_embeddings "
        "DISABLE TRIGGER knowledge_embeddings_append_only"
    )
    op.execute(
        "DELETE FROM sentinel.knowledge_embeddings WHERE vector_dims(embedding) <> 384"
    )
    op.execute(
        "ALTER TABLE sentinel.knowledge_embeddings "
        "ENABLE TRIGGER knowledge_embeddings_append_only"
    )
    op.execute(
        "ALTER TABLE sentinel.knowledge_embeddings "
        "ALTER COLUMN embedding TYPE vector(384)"
    )
    op.execute("DROP TABLE sentinel.embedding_versions")
    op.execute("DROP FUNCTION sentinel.protect_embedding_version()")
