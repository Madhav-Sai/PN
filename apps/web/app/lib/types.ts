export type Evidence = {
  id: string;
  artifact_id: string;
  observation_id: string | null;
  locator: string;
  relation: "supports" | "contradicts" | "context";
  note: string | null;
  // P-02: computed by the server from stored facts.
  provenance?: "scanner_supplied" | "analyst_supplied" | "synthetic_fixture";
  observed_at?: string | null;
  received_at?: string | null;
};

export type Finding = {
  id: string;
  engagement_id: string;
  title: string;
  category: string;
  summary: string;
  cwe: string | null;
  origin: string;
  provenance?: "analyst_supplied" | "deterministic_rule" | "ai_inference";
  business?: { priority: string; criticality: string; exposure: string; rationale: string | null };
  validations?: { id: string; method: string; limitations: string; created_by: string; created_at: string; evidence_link_id: string }[];
  status: string;
  uncertainty: string;
  reviewed_by: string | null;
  review_reason: string | null;
  reviewed_at: string | null;
  revision: number;
  created_at: string;
  duplicate_of: string | null;
  cvss_vector: string | null;
  cvss_score: string | number | null;
  cvss_severity: string | null;
  cvss_rationale?: string | null;
  cvss_calculator?: string | null;
  created_by?: string;
  check_id?: string | null;
  instances: { id: string; asset_id: string; service_id: string | null; instance_status: string }[];
  evidence: Evidence[];
  conflicts: {
    supporting: number;
    contradicting: number;
    has_conflicts: boolean;
    service_label_conflicts: { service_id: string; labels: { name: string | null }[] }[];
    advisory_bases: string[];
  } | null;
};

export type Revision = {
  revision: number;
  status: string;
  changed_by: string | null;
  changed_at: string;
  snapshot: {
    finding: {
      review_reason?: string | null;
      summary?: string;
      cvss_vector?: string | null;
      cvss_score?: string | number | null;
      cvss_rationale?: string | null;
    };
  };
};

export type CoverageBlock = {
  total: number;
  applicable: number;
  assessed: number;
  completion: string;
  by_status: Record<string, number>;
};

export type ScopeState = {
  latest_revision: number | null;
  latest_status: "draft" | "approved" | "revoked" | null;
  in_force_revision: number | null;
  in_force_until: string | null;
};

export type Engagement = {
  id: string;
  name: string;
  assessment_type: string;
  status: string;
  version: number;
  created_at: string;
  stopped_at: string | null;
  stop_reason: string | null;
};

export type EngagementListItem = Engagement & { scope: ScopeState };

/** GET /v1/engagements/{id}: the server's authorization verdict, never computed here. */
export type EngagementDetail = Engagement & {
  in_force: { revision: number; starts_at: string; expires_at: string } | null;
  not_in_force_reason: string | null;
};

export type ScopeRevision = {
  id: string;
  engagement_id: string;
  revision: number;
  rules: {
    authorization_reference?: string;
    client_authorizer?: string;
    authorization_signed_at?: string;
    ai_processing?: "none" | "local_only";
    emergency_contact?: string;
    starts_at?: string;
    expires_at?: string;
    targets?: string[];
    exclusions?: string[];
    allowed_activities?: string[];
    classification?: string;
    retention_days?: number;
  };
  rules_hash: string;
  status: "draft" | "approved" | "revoked";
  created_at: string;
  approved_by: string | null;
  approved_at: string | null;
  revoked_by: string | null;
  revoked_at: string | null;
};

export type Run = {
  id: string;
  engagement_id: string;
  state: "created" | "running" | "paused" | "completed" | "stopped" | "failed" | "cancelled";
  state_reason: string | null;
  purpose: string;
  version: number;
  scope_revision: number | null;
  created_at: string;
  updated_at: string;
  tasks: Record<string, number>;
};

export type RunDetail = Run & { blocked: string[] };

export type RunTask = {
  id: string;
  task_type: string;
  state: string;
  state_reason: string | null;
  version: number;
  scope_revision: number | null;
  created_at: string;
  updated_at: string;
};

export type RunEvent = {
  id: string;
  object_type: string;
  object_id: string;
  from_state: string | null;
  to_state: string;
  reason: string | null;
  version: number;
  at: string;
};

export type Approval = {
  id: string;
  engagement_id: string;
  scope_revision_id: string;
  action: string;
  input_hash: string;
  input_summary: string;
  requested_by: string;
  requested_at: string;
  expires_at: string;
  status: "pending" | "granted" | "rejected" | "consumed";
  decided_by: string | null;
  decided_at: string | null;
  reason: string | null;
  consumed_at: string | null;
  engagement_name: string;
  expired: boolean;
  scope: {
    revision: number;
    status: string;
    targets: string[];
    exclusions: string[];
    allowed_activities: string[];
    authorization_reference: string | null;
    starts_at: string;
    expires_at: string;
  };
};

/** GET /v1/artifacts/{id}: metadata only; the private object key is never sent. */
export type Artifact = {
  id: string;
  engagement_id: string;
  sha256: string;
  size_bytes: number;
  media_type: string;
  classification: "public" | "internal" | "confidential" | "restricted";
  source: string;
  display_name: string | null;
  state: string;
  state_reason: string | null;
  received_at: string;
  created_by: string;
};

/** Counts only: the server never returns the masked values. */
export type RedactionStatus = { redacted_id: string; masked: number; flagged: number; ambiguous: boolean };

/** GET /v1/engagements/{id}/artifacts: originals with their current redacted copy. */
export type LastImport = { adapter: string; outcome: string; detail: string | null; at: string };
export type EvidenceItem = Artifact & { redaction: RedactionStatus | null; last_import?: LastImport | null };

export type RedactionReport = {
  ambiguous: boolean;
  unsupported: string | null;
  masked: number;
  flagged: number;
  hits: { kind: string; line: number; action: string }[];
};

export type RedactionResult = { original_id: string; derived_id: string | null; report: RedactionReport };

export type Preview = {
  derived_id: string;
  content: string;
  truncated: boolean;
  ambiguous: boolean;
  report: RedactionReport;
  /** Flagged values the server cannot locate: no content is sent. */
  withheld?: boolean;
};

// Asset inventory (Tier 1 screens).
export type AssetSummary = {
  id: string;
  canonical_identifier: string;
  asset_type: string;
  scope_status: string;
  stored_scope_status: string;
  scope_review: string;
  first_seen: string | null;
  last_seen: string | null;
  service_count: number;
};

export const SCOPE_LABELS: Record<string, string> = {
  in_scope: "In scope",
  out_of_scope: "Out of scope (held for review)",
  excluded: "Excluded (held for review)",
  unscoped: "Not yet classified",
};

