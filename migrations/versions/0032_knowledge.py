"""Curated and tenant knowledge documents with provenance, license and approval.

Curated (public reference) documents have no tenant and are written only by the
operator. Tenant documents belong to one organization. Retrieval may only use
approved documents; content and provenance never change after creation.
"""

import sqlalchemy as sa
from alembic import op

revision = "0032_knowledge"
down_revision = "0031_model_usage"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
OWNER = f"sentinel.owns_organization({TENANT})"

GUARD = """
CREATE FUNCTION sentinel.protect_knowledge_document() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'knowledge documents are retired, not deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.namespace, NEW.org_id, NEW.title, NEW.source_name, NEW.source_url,
           NEW.version, NEW.license, NEW.published_at, NEW.retrieved_at, NEW.content_sha256,
           NEW.classification, NEW.created_by, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.namespace, OLD.org_id, OLD.title, OLD.source_name, OLD.source_url,
           OLD.version, OLD.license, OLD.published_at, OLD.retrieved_at, OLD.content_sha256,
           OLD.classification, OLD.created_by, OLD.created_at)
    THEN
        RAISE EXCEPTION 'knowledge provenance is immutable' USING ERRCODE = '23514';
    END IF;
    IF OLD.status = 'draft' AND NEW.status = 'approved' AND NEW.approved_by IS NOT NULL THEN
        NEW.approved_at := now();
        RETURN NEW;
    END IF;
    IF OLD.status = 'approved' AND NEW.status = 'retired'
       AND NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by THEN
        NEW.retired_at := now();
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'invalid knowledge document transition' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("namespace", sa.String(7), nullable=False),
        sa.Column("org_id", sa.Uuid(), sa.ForeignKey("sentinel.organizations.id")),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("source_name", sa.String(200), nullable=False),
        sa.Column("source_url", sa.String(2048)),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("license", sa.String(200), nullable=False),
        sa.Column("published_at", sa.Date()),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("classification", sa.String(12), nullable=False),
        sa.Column("status", sa.String(8), nullable=False, server_default="draft"),
        sa.Column("approved_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "namespace",
            "org_id",
            "source_name",
            "version",
            name="uq_knowledge_document_version",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "(namespace = 'curated' AND org_id IS NULL) OR (namespace = 'tenant' AND org_id IS NOT NULL)",
            name="ck_knowledge_namespace",
        ),
        sa.CheckConstraint(
            "source_url IS NULL OR source_url ~ '^https://[^\\s]+$'",
            name="ck_knowledge_source_url",
        ),
        sa.CheckConstraint(
            "content_sha256 ~ '^[0-9a-f]{64}$'", name="ck_knowledge_sha256"
        ),
        sa.CheckConstraint(
            "classification IN ('public', 'internal', 'confidential', 'restricted')",
            name="ck_knowledge_classification",
        ),
        sa.CheckConstraint(
            "namespace = 'tenant' OR classification = 'public'",
            name="ck_knowledge_curated_public",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'approved', 'retired')", name="ck_knowledge_status"
        ),
        sa.CheckConstraint(
            "(status = 'draft') = (approved_by IS NULL)", name="ck_knowledge_approval"
        ),
        sa.CheckConstraint(
            "btrim(title) <> '' AND btrim(source_name) <> '' AND btrim(license) <> '' "
            "AND btrim(version) <> ''",
            name="ck_knowledge_text",
        ),
        schema="sentinel",
    )
    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.knowledge_documents.id"),
            nullable=False,
        ),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("anchor", sa.String(200), nullable=False),
        sa.Column("text", sa.String(8000), nullable=False),
        sa.Column("text_sha256", sa.String(64), nullable=False),
        sa.UniqueConstraint(
            "document_id", "chunk_index", name="uq_knowledge_chunk_index"
        ),
        sa.UniqueConstraint("document_id", "anchor", name="uq_knowledge_chunk_anchor"),
        sa.CheckConstraint("chunk_index >= 0", name="ck_knowledge_chunk_index"),
        sa.CheckConstraint(
            "anchor ~ '^[a-z0-9][a-z0-9._-]{0,199}$'", name="ck_knowledge_anchor"
        ),
        sa.CheckConstraint(
            "text_sha256 ~ '^[0-9a-f]{64}$'", name="ck_knowledge_chunk_sha256"
        ),
        schema="sentinel",
    )
    op.execute(GUARD)
    op.execute("""
        CREATE TRIGGER knowledge_document_guard
        BEFORE UPDATE OR DELETE ON sentinel.knowledge_documents
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_knowledge_document()
    """)
    op.execute("""
        CREATE TRIGGER knowledge_chunks_append_only
        BEFORE UPDATE OR DELETE ON sentinel.knowledge_chunks
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    for table in ("knowledge_documents", "knowledge_chunks"):
        op.execute(f"ALTER TABLE sentinel.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE sentinel.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT ON sentinel.{table} TO sentinel_runtime")
    # Retrieval sees approved curated documents and approved documents of its own tenant;
    # an organization owner also sees its own drafts to review them.
    readable = f"""
        (namespace = 'curated' AND status = 'approved')
        OR (namespace = 'tenant' AND org_id = {TENANT}
            AND (status = 'approved' OR {OWNER}))
    """
    op.execute(f"""
        CREATE POLICY read_knowledge_documents ON sentinel.knowledge_documents
        FOR SELECT TO sentinel_runtime USING ({readable})
    """)
    op.execute("""
        CREATE POLICY read_knowledge_chunks ON sentinel.knowledge_chunks
        FOR SELECT TO sentinel_runtime
        USING (EXISTS (
            SELECT 1 FROM sentinel.knowledge_documents AS document
            WHERE document.id = knowledge_chunks.document_id))
    """)
    # Tenant owners add drafts and approve them; curated content is operator-only.
    op.execute("""
        GRANT INSERT (id, namespace, org_id, title, source_name, source_url, version, license,
                      published_at, retrieved_at, content_sha256, classification, created_by)
        ON sentinel.knowledge_documents TO sentinel_runtime
    """)
    op.execute(
        "GRANT UPDATE (status, approved_by) ON sentinel.knowledge_documents TO sentinel_runtime"
    )
    op.execute("""
        GRANT INSERT (id, document_id, chunk_index, anchor, text, text_sha256)
        ON sentinel.knowledge_chunks TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY add_knowledge_documents ON sentinel.knowledge_documents
        FOR INSERT TO sentinel_runtime
        WITH CHECK (namespace = 'tenant' AND org_id = {TENANT} AND {OWNER}
                    AND created_by = {ACTOR} AND status = 'draft')
    """)
    op.execute(f"""
        CREATE POLICY approve_knowledge_documents ON sentinel.knowledge_documents
        FOR UPDATE TO sentinel_runtime
        USING (namespace = 'tenant' AND org_id = {TENANT} AND {OWNER})
        WITH CHECK (namespace = 'tenant' AND org_id = {TENANT} AND {OWNER}
                    AND approved_by = {ACTOR})
    """)
    op.execute(f"""
        CREATE POLICY add_knowledge_chunks ON sentinel.knowledge_chunks
        FOR INSERT TO sentinel_runtime
        WITH CHECK (EXISTS (
            SELECT 1 FROM sentinel.knowledge_documents AS document
            WHERE document.id = knowledge_chunks.document_id AND document.status = 'draft'
              AND document.namespace = 'tenant' AND document.org_id = {TENANT}))
    """)


def downgrade() -> None:
    op.drop_table("knowledge_chunks", schema="sentinel")
    op.drop_table("knowledge_documents", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_knowledge_document()")
