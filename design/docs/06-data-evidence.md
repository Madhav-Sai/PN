# 06 — Data model and evidence lifecycle

## Schema baseline
Use UUID primary keys, UTC timestamps, composite tenant/engagement foreign keys, version counters for optimistic concurrency, immutable created-by fields. Tenant tables use RLS (runtime roles must not own tables or bypass RLS). Set tenant context per transaction and clear on connection return. Enforce object storage access separately; never rely on an unpredictable UUID as permission.

| Table | Main fields and constraints |
|---|---|
| organizations | id, name, status, retention_policy_id |
| users | id, oidc_subject, display_name, status |
| memberships | org_id, user_id, role; unique pair |
| engagements | org_id, id, name, type, state, current_scope_id, stop_flag, lead_id |
| scope_revisions | org_id, engagement_id, id, revision, canonical_rules, rules_hash, approved_by, expires_at, status; immutable approved versions |
| assets | org_id, engagement_id, id, type, canonical_identifier, scope_status, first_seen, last_seen; unique per type/identifier |
| asset_aliases | asset_id, alias, evidence_id, confidence |
| services | asset_id, protocol, port, logical_endpoint, current_observation_id |
| relationships | from_asset, to_asset, type, evidence_id, confidence, observed_at |
| runs | engagement_id, scope_revision, mode, checkpoint_id, state, budgets, stop_reason |
| tasks | run_id, task_type, canonical_input_hash, idempotency_key, state, priority, version, deadline, prerequisites |
| approvals | task_id, input_hash, scope_revision, requester, reviewer, expires_at, consumed_at, decision, reason |
| job_attempts | task_id, worker_id, lease_until, attempt_no, state, error_code, timestamps |
| outbox | event_id, aggregate_id, event_type, payload, delivered_at, attempt_count |
| artifacts | id, sha256, size, media_type, private_object_key, classification, source, received_at, created_by |
| artifact_derivatives | original_artifact_id, derived_artifact_id, parser/redactor version, reason |
| observations | asset_id, service_id, evidence_id, source_type, normalized_value, observed_at, confidence |
| evidence_links | finding_id/check_id, artifact_id, observation_id, locator, created_by |
| findings | id, title, category, status, CWE/CVE, CVSS version/vector/score, business_impact, reviewer, revision |
| finding_instances | finding_id, asset_id, service_id, evidence_id, instance_status |
| finding_revisions | finding_id, revision, immutable_snapshot, created_by, reason |
| methodologies | name, version, source_url, content_hash, status |
| methodology_checks | engagement_id, versioned_check_id, asset/component_id, status, rationale, owner, evidence |
| knowledge_documents | namespace, tenant_id nullable for curated public, source, version, checksum, classification |
| knowledge_chunks | document_id, chunk_index, text, embedding, metadata, embedding_model_version |
| reports | engagement_id, revision, draft/final state, snapshot_hash, object_key, reviewed_by |
| retests | finding_id, retest_date, new_evidence, disposition, reviewer |
| audit_events | tenant_id, actor, action, object_type/id, event_time, reason, correlation_id, previous_hash, event_hash |
| model_usage | tenant, engagement, run, provider, model, token counts, cost estimate/actual, reservation_id, status |
| budget_reservations | tenant, engagement, maximum_cost, expires_at, state |
| integration_configs | tenant, provider, allowed_destination, secret_reference, status |
| integration_exports | report_id, external_id, idempotency_key, status, remote_revision, last_error |

Indexes: tenant+engagement+state, assets canonical identifier, observations asset/time, tasks lease/state, evidence hash within tenant, audit sequence and event time. Vector retrieval must constrain namespace and tenant before candidate selection. Use migrations with rollback/forward tests; no runtime schema auto-creation in production. Avoid cascading deletion of evidence without retention checks.

## Evidence pipeline
1. Authorize upload; enforce size and type limits; stage in quarantine with generated name.
2. Compute SHA-256 on received bytes, capture source/tool/version, timestamp, creator, scope and classification. Validate format without executing it.
3. Store original immutable object under opaque ID. Store normalized parser output separately; record parser version and errors. Redact a distinct derivative; never rewrite original.
4. Bind evidence to exact scoped observation and finding/check. Include byte/line/page locator where practical. Review completeness and contradictions.
5. Provide access-controlled view, authorized export and integrity verification. Avoid presigned URLs beyond short expiry. For screenshots record capture metadata when available, not invented values.
6. Retain per policy; delete originals and all derivative/cached copies/embeddings when permitted. Verify backup expiration and retain appropriate audit tombstone only.

## Finding lifecycle
Candidate -> needs evidence -> analyst review -> confirmed / rejected / duplicate / not applicable. Confirmed -> remediation pending -> retest scheduled -> fixed / partially fixed / still open / accepted risk / unable to verify. Reopening creates revision. AI recommendation cannot set confirmed. Severity calculated with approved CVSS library and vector; distinguish CVSS from business priority. Record calculation version and rationale. If not enough context, leave vector unscored rather than guess.

## Deduplication
Suggest candidate matches using stable category + affected component + root cause; similarity only recommends grouping. Analyst approves merges. Keep original IDs, evidence and individual asset instances. Never merge different tenants or unrelated weaknesses solely because CVE/title matches.
