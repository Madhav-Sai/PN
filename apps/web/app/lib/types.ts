export type Evidence = {
  id: string;
  artifact_id: string;
  observation_id: string | null;
  locator: string;
  relation: "supports" | "contradicts" | "context";
  note: string | null;
};

export type Finding = {
  id: string;
  engagement_id: string;
  title: string;
  category: string;
  summary: string;
  cwe: string | null;
  origin: string;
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
  snapshot: { finding: { review_reason?: string | null; summary?: string } };
};

export type CoverageBlock = {
  total: number;
  applicable: number;
  assessed: number;
  completion: string;
  by_status: Record<string, number>;
};
