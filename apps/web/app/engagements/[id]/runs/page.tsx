"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError, api } from "../../../lib/api";
import { useSession } from "../../../lib/session";
import type { Run } from "../../../lib/types";
import { Notice, Status, When, withOrg } from "../../../lib/ui";

export default function RunsPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!org) return;
    api<Run[]>(`/v1/engagements/${id}/runs`, org.id)
      .then(setRuns)
      .catch((failure) => setError(failure instanceof ApiError ? failure.message : "Could not load runs"));
  }, [id, org]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!runs) return <p>Loading…</p>;
  return (
    <div className="page">
      <h1>Runs</h1>
      {runs.length === 0 ? (
        <p>No runs yet.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Purpose</th>
                <th scope="col">State</th>
                <th scope="col">Tasks</th>
                <th scope="col">Started</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id} data-run={run.id}>
                  <td>
                    <Link href={withOrg(`/runs/${run.id}`, org.id)}>{run.purpose}</Link>
                  </td>
                  <td>
                    <Status value={run.state} />
                    {run.state_reason ? ` ${run.state_reason}` : ""}
                  </td>
                  <td>{Object.values(run.tasks).reduce((sum, count) => sum + count, 0)}</td>
                  <td>
                    <When value={run.created_at} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
