"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ApiError, api } from "./lib/api";
import { can, type Organization } from "./lib/session";
import type { EngagementListItem } from "./lib/types";
import { Notice, ScopeBadge, Status, When, withOrg } from "./lib/ui";
import { Charts } from "./charts";

export function Dashboard({ org }: { org: Organization }) {
  const [engagements, setEngagements] = useState<EngagementListItem[] | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);
  const allowed = can(org, "read_engagement_draft");

  const [more, setMore] = useState(false);

  // Every page is loaded (newest first, 100 at a time), so the counts cover all
  // engagements rather than the first page.
  useEffect(() => {
    if (!allowed) return;
    let active = true;
    (async () => {
      const all: EngagementListItem[] = [];
      for (let page = 0; page < 50; page++) {
        const before = all.length
          ? `&before=${encodeURIComponent(all[all.length - 1].created_at)}`
          : "";
        const batch = await api<EngagementListItem[]>(
          `/v1/engagements?limit=100${before}`,
          org.id,
        );
        all.push(...batch);
        if (batch.length < 100) {
          if (active) setMore(false);
          break;
        }
        if (page === 49 && active) setMore(true);
      }
      if (active) setEngagements(all);
    })().catch((failure) => {
      if (active)
        setError(
          failure instanceof ApiError
            ? failure.message
            : "Could not load engagements",
        );
    });
    return () => {
      active = false;
    };
  }, [allowed, org.id]);

  if (!allowed) {
    return (
      <p>
        Your role ({org.role}) does not manage engagements here. Use the links
        you were given.
      </p>
    );
  }
  const authorized =
    engagements?.filter((e) => e.scope.in_force_revision !== null).length ?? 0;
  const drafts =
    engagements?.filter(
      (e) =>
        e.scope.in_force_revision === null && e.scope.latest_status === "draft",
    ).length ?? 0;
  return (
    <>
      <Charts org={org} />
      <section aria-labelledby="engagements-heading">
        <div className="actions">
          <h2 id="engagements-heading">Engagements</h2>
          {can(org, "create_engagement_draft") && (
            <Link className="button" href={withOrg("/engagements/new", org.id)}>
              New engagement
            </Link>
          )}
        </div>
        {error && <Notice kind="error">{error}</Notice>}
        {!engagements && !error && <p>Loading…</p>}
        {engagements && engagements.length === 0 && <p>No engagements yet.</p>}
        {engagements && engagements.length > 0 && (
          <>
            <p data-testid="engagement-counts">
              {engagements.length} engagements: {authorized} with an authorized
              scope in force, {drafts} with a scope draft awaiting approval.
              {more && " Only the newest 5,000 are counted."}
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Engagement</th>
                    <th>Status</th>
                    <th>Scope</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {engagements.map((engagement) => (
                    <tr key={engagement.id} data-engagement={engagement.id}>
                      <td>
                        <Link
                          href={withOrg(
                            `/engagements/${engagement.id}`,
                            org.id,
                          )}
                        >
                          {engagement.name}
                        </Link>
                      </td>
                      <td>
                        <Status value={engagement.status} />
                      </td>
                      <td>
                        <ScopeBadge
                          inForce={engagement.scope.in_force_revision}
                          until={engagement.scope.in_force_until}
                          latest={engagement.scope.latest_revision}
                          latestStatus={engagement.scope.latest_status}
                        />
                      </td>
                      <td>
                        <When value={engagement.created_at} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </>
  );
}
