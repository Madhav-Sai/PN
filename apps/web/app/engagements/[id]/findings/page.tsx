"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError, api, useOrg } from "../../../lib/api";
import type { Finding } from "../../../lib/types";
import { Notice, Status, withOrg } from "../../../lib/ui";

export default function FindingsPage() {
  const { id } = useParams<{ id: string }>();
  const org = useOrg(useSearchParams());
  const [findings, setFindings] = useState<Finding[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!org) return;
    api<Finding[]>(`/v1/engagements/${id}/findings`, org)
      .then(setFindings)
      .catch((failure) =>
        setError(failure instanceof ApiError ? failure.message : "Could not load findings"),
      );
  }, [id, org]);

  if (!org) return <Notice kind="error">Choose an organization (missing ?org=).</Notice>;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!findings) return <p>Loading…</p>;
  return (
    <div className="page">
      <h1>Findings</h1>
      <p>
        <Link href={withOrg(`/engagements/${id}/coverage`, org)}>Coverage</Link>
      </p>
      {findings.length === 0 ? (
        <p>No findings yet.</p>
      ) : (
        <div className="table-scroll"><table>
          <thead>
            <tr>
              <th>Title</th>
              <th>Status</th>
              <th>CVSS</th>
              <th>Uncertainty</th>
            </tr>
          </thead>
          <tbody>
            {findings.map((finding) => (
              <tr key={finding.id}>
                <td>
                  <Link href={withOrg(`/findings/${finding.id}`, org)}>{finding.title}</Link>
                </td>
                <td>
                  <Status value={finding.status} />
                </td>
                <td>{finding.cvss_score === null ? "unscored" : String(finding.cvss_score)}</td>
                <td>{finding.uncertainty}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}
    </div>
  );
}
