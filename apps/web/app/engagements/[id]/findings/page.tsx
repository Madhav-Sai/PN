"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useId, useState } from "react";

import { ApiError, api } from "../../../lib/api";
import { can, useSession } from "../../../lib/session";
import type { Finding } from "../../../lib/types";
import { Notice, Status, withOrg } from "../../../lib/ui";

const STATUSES = ["candidate", "needs_evidence", "confirmed", "rejected", "duplicate"] as const;

export default function FindingsPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const filterId = useId();
  const [status, setStatus] = useState("");
  const [findings, setFindings] = useState<Finding[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!org) return;
    // A response for an earlier filter that arrives late is ignored.
    let current = true;
    const query = status ? `?status=${status}` : "";
    setFindings(null);
    api<Finding[]>(`/v1/engagements/${id}/findings${query}`, org.id)
      .then((list) => {
        if (current) setFindings(list);
      })
      .catch((failure) => {
        if (current) setError(failure instanceof ApiError ? failure.message : "Could not load findings");
      });
    return () => {
      current = false;
    };
  }, [id, org, status]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  return (
    <div className="page">
      <h1>Findings</h1>
      {can(org, "draft_finding") && (
        <p>
          <Link href={withOrg(`/engagements/${id}/findings/new`, org.id)}>New finding</Link>
        </p>
      )}
      <div className="field">
        <label htmlFor={filterId}>Status</label>
        <select id={filterId} value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">All</option>
          {STATUSES.map((value) => (
            <option key={value} value={value}>
              {value.replace("_", " ")}
            </option>
          ))}
        </select>
      </div>
      {!findings ? (
        <p>Loading…</p>
      ) : findings.length === 0 ? (
        <p>No findings{status ? ` with status ${status.replace("_", " ")}` : " yet"}.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Title</th>
                <th scope="col">Status</th>
                <th scope="col">CVSS severity</th>
                <th scope="col">Uncertainty</th>
              </tr>
            </thead>
            <tbody>
              {findings.map((finding) => (
                <tr key={finding.id} data-finding={finding.id}>
                  <td>
                    <Link href={withOrg(`/findings/${finding.id}`, org.id)}>{finding.title}</Link>
                  </td>
                  <td>
                    <Status value={finding.status} />
                  </td>
                  <td data-testid="severity-cell">
                    {finding.cvss_score === null || finding.cvss_score === undefined
                      ? "not scored"
                      : `${String(finding.cvss_score)} ${finding.cvss_severity ?? ""}`}
                  </td>
                  <td>{finding.uncertainty}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
