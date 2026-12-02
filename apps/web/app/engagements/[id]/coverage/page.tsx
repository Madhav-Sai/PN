"use client";

import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError, api, useOrg } from "../../../lib/api";
import type { CoverageBlock } from "../../../lib/types";
import { Notice } from "../../../lib/ui";

type Report = {
  checks: CoverageBlock;
  by_category: Record<string, CoverageBlock>;
  in_scope_assets: number;
  assessed_assets: number;
  asset_completion: string;
  catalog: string;
};

export default function CoveragePage() {
  const { id } = useParams<{ id: string }>();
  const org = useOrg(useSearchParams());
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!org) return;
    api<Report>(`/v1/engagements/${id}/coverage`, org)
      .then(setReport)
      .catch((failure) =>
        setError(failure instanceof ApiError ? failure.message : "Could not load coverage"),
      );
  }, [id, org]);

  if (!org) return <Notice kind="error">Choose an organization (missing ?org=).</Notice>;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!report) return <p>Loading…</p>;
  return (
    <div className="page">
      <h1>Coverage</h1>
      <p>
        {report.catalog}: <strong data-testid="completion">{report.checks.completion}</strong> of{" "}
        {report.checks.applicable} applicable checks assessed. Assets assessed:{" "}
        {report.assessed_assets}/{report.in_scope_assets} ({report.asset_completion}).
      </p>
      <p>Blocked, pending and partial checks are not counted as done.</p>
      <div className="table-scroll"><table>
        <thead>
          <tr>
            <th>Category</th>
            <th>Completion</th>
            <th>Applicable</th>
            <th>Blocked</th>
            <th>Pending</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(report.by_category).map(([name, block]) => (
            <tr key={name}>
              <td>{name}</td>
              <td>{block.completion}</td>
              <td>{block.applicable}</td>
              <td>{block.by_status.blocked ?? 0}</td>
              <td>{block.by_status.pending ?? 0}</td>
            </tr>
          ))}
        </tbody>
      </table></div>
    </div>
  );
}
