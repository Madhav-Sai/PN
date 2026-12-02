"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ApiError, api, useOrg } from "../../lib/api";
import type { Finding, Revision } from "../../lib/types";
import { Notice, Status, withOrg } from "../../lib/ui";

export default function FindingPage() {
  const { id } = useParams<{ id: string }>();
  const org = useOrg(useSearchParams());
  const [finding, setFinding] = useState<Finding | null>(null);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [decision, setDecision] = useState<"confirm" | "reject" | "needs_evidence">("confirm");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!org) return;
    try {
      setFinding(await api<Finding>(`/v1/findings/${id}`, org));
      setRevisions(await api<Revision[]>(`/v1/findings/${id}/revisions`, org));
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "Could not load the finding");
    }
  }, [id, org]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!org) return <Notice kind="error">Choose an organization (missing ?org=).</Notice>;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!finding) return <p>Loading…</p>;

  async function submitReview(event: React.FormEvent) {
    event.preventDefault();
    if (!org || !finding) return;
    setMessage(null);
    try {
      await api(`/v1/findings/${finding.id}/review`, org, {
        method: "POST",
        body: { decision, reason, revision: finding.revision },
      });
      setReason("");
      setMessage("Decision recorded.");
      await load();
    } catch (failure) {
      setMessage(failure instanceof ApiError ? `Refused: ${failure.code ?? failure.message}` : "Refused");
    }
  }

  const conflicts = finding.conflicts;
  return (
    <div className="page">
      <p>
        <Link href={withOrg(`/engagements/${finding.engagement_id}/findings`, org)}>← Findings</Link>
      </p>
      <h1>{finding.title}</h1>
      <p>
        <Status value={finding.status} /> · revision {finding.revision} · uncertainty{" "}
        {finding.uncertainty} · {finding.category}
        {finding.cwe ? ` · ${finding.cwe}` : ""}
      </p>
      <p>
        CVSS:{" "}
        {finding.cvss_vector ? (
          <span>
            {String(finding.cvss_score)} ({finding.cvss_severity}) <code>{finding.cvss_vector}</code>
          </span>
        ) : (
          "unscored"
        )}
      </p>
      <p>{finding.summary}</p>
      {finding.review_reason && (
        <p>
          Review: {finding.review_reason} ({finding.reviewed_at})
        </p>
      )}

      {conflicts?.has_conflicts && (
        <Notice kind="error">
          Conflicting evidence: {conflicts.contradicting} contradicting,{" "}
          {conflicts.service_label_conflicts.length} service label conflicts
          {conflicts.advisory_bases.length > 1 ? `, advisory bases ${conflicts.advisory_bases.join(", ")}` : ""}.
        </Notice>
      )}

      <h2>Affected</h2>
      <ul>
        {finding.instances.map((instance) => (
          <li key={instance.id}>
            asset <code>{instance.asset_id}</code>
            {instance.service_id ? (
              <>
                {" "}
                service <code>{instance.service_id}</code>
              </>
            ) : null}{" "}
            ({instance.instance_status})
          </li>
        ))}
      </ul>

      <h2>Evidence</h2>
      <div className="table-scroll"><table>
        <thead>
          <tr>
            <th>Relation</th>
            <th>Locator</th>
            <th>Source</th>
          </tr>
        </thead>
        <tbody>
          {finding.evidence.map((item) => (
            <tr key={item.id} data-relation={item.relation}>
              <td>{item.relation}</td>
              <td>
                <code>{item.locator}</code>
                {item.note ? ` — ${item.note}` : ""}
              </td>
              <td>
                <Link href={withOrg(`/artifacts/${item.artifact_id}`, org)}>Inspect source artifact</Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table></div>

      <h2>Status history</h2>
      <ol data-testid="history">
        {revisions.map((entry) => (
          <li key={entry.revision}>
            r{entry.revision}: <Status value={entry.status} /> at {entry.changed_at}
            {entry.snapshot.finding.review_reason ? ` — ${entry.snapshot.finding.review_reason}` : ""}
          </li>
        ))}
      </ol>

      <h2>Reviewer decision</h2>
      <form onSubmit={submitReview}>
        <label>
          Decision{" "}
          <select value={decision} onChange={(e) => setDecision(e.target.value as typeof decision)}>
            <option value="confirm">Confirm</option>
            <option value="needs_evidence">Needs evidence</option>
            <option value="reject">Reject</option>
          </select>
        </label>
        <label>
          Reason{" "}
          <textarea
            value={reason}
            minLength={10}
            maxLength={2000}
            required
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        <button type="submit">Record decision</button>
      </form>
      {message && <Notice kind="info">{message}</Notice>}
    </div>
  );
}
