"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../../lib/api";
import { can, useSession } from "../../lib/session";
import type { Engagement, ScopeRevision } from "../../lib/types";
import { Notice, Status, When, withOrg } from "../../lib/ui";

function RevisionRules({ revision }: { revision: ScopeRevision }) {
  const rules = revision.rules;
  return (
    <dl className="rules">
      <dt>Targets</dt>
      <dd>{rules.targets?.join(", ") || "—"}</dd>
      <dt>Exclusions</dt>
      <dd>{rules.exclusions?.join(", ") || "none"}</dd>
      <dt>Authorization reference</dt>
      <dd>{rules.authorization_reference}</dd>
      <dt>Window</dt>
      <dd>
        <When value={rules.starts_at} /> to <When value={rules.expires_at} />
      </dd>
      <dt>Activities</dt>
      <dd>{rules.allowed_activities?.join(", ")}</dd>
      <dt>Classification and retention</dt>
      <dd>
        {rules.classification}, {rules.retention_days} days
      </dd>
    </dl>
  );
}

export default function EngagementPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [engagement, setEngagement] = useState<Engagement | null>(null);
  const [revisions, setRevisions] = useState<ScopeRevision[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!org) return;
    Promise.all([
      api<Engagement>(`/v1/engagements/${id}`, org.id),
      api<ScopeRevision[]>(`/v1/engagements/${id}/scope-revisions`, org.id),
    ])
      .then(([loaded, history]) => {
        setEngagement(loaded);
        setRevisions(history);
      })
      .catch((failure) => setError(failure instanceof ApiError ? failure.message : "Could not load the engagement"));
  }, [id, org]);
  useEffect(load, [load]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!engagement || !revisions) return <p>Loading…</p>;
  const latest = revisions[0] ?? null;
  const approved = revisions.find((revision) => revision.status === "approved") ?? null;
  const pending = latest?.status === "draft" ? latest : null;

  async function activate() {
    if (!org || !pending) return;
    setBusy(true);
    setMessage(null);
    try {
      await api(`/v1/scope-revisions/${pending.id}/approval`, org.id, { method: "POST" });
      setConfirmed(false);
      setMessage(`Revision ${pending.revision} approved and in force.`);
      load();
    } catch (failure) {
      setMessage(failure instanceof ApiError ? `Not approved: ${failure.message}` : "Not approved");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page">
      <h1>{engagement.name}</h1>
      <p>
        Status <Status value={engagement.status} /> · created <When value={engagement.created_at} />
      </p>
      <p className="actions">
        {can(org, "read_findings") && <Link href={withOrg(`/engagements/${id}/findings`, org.id)}>Findings</Link>}
        {can(org, "read_checks") && <Link href={withOrg(`/engagements/${id}/coverage`, org.id)}>Coverage</Link>}
        {can(org, "read_runs") && <Link href={withOrg(`/engagements/${id}/runs`, org.id)}>Runs</Link>}
      </p>
      {message && <Notice kind="info">{message}</Notice>}

      <section aria-labelledby="in-force">
        <h2 id="in-force">Authorized scope</h2>
        {approved ? (
          <div className="scope scope-active" data-scope="active">
            <p>
              <strong>In force: revision {approved.revision}</strong>, approved <When value={approved.approved_at} />.
            </p>
            <RevisionRules revision={approved} />
          </div>
        ) : (
          <p className="scope scope-none" data-scope="none">
            Nothing is authorized for this engagement.
          </p>
        )}
      </section>

      {pending && (
        <section aria-labelledby="draft">
          <h2 id="draft">Scope draft awaiting approval</h2>
          <div className="scope scope-draft" data-scope="draft">
            <p>
              <strong>Draft revision {pending.revision}: not authorized.</strong> Saving a draft never activates it.
            </p>
            <RevisionRules revision={pending} />
          </div>
          {can(org, "decide_scope") ? (
            <div className="activation">
              <label className="check">
                <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I have
                checked that authorization {pending.rules.authorization_reference} covers exactly these targets and
                window.
              </label>
              <button type="button" disabled={!confirmed || busy} onClick={activate}>
                Approve and activate revision {pending.revision}
              </button>
              {approved && <p className="hint">Approving replaces revision {approved.revision}.</p>}
            </div>
          ) : (
            <p className="hint">A lead must approve this draft.</p>
          )}
        </section>
      )}

      <section aria-labelledby="history">
        <h2 id="history">Scope history</h2>
        {revisions.length === 0 ? (
          <p>
            No scope yet.{" "}
            {can(org, "create_scope_draft") && "Draft one with the new engagement wizard or the API."}
          </p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Revision</th>
                  <th>Status</th>
                  <th>Created</th>
                  <th>Approved</th>
                  <th>Revoked</th>
                </tr>
              </thead>
              <tbody>
                {revisions.map((revision) => (
                  <tr key={revision.id}>
                    <td>{revision.revision}</td>
                    <td>
                      <Status value={revision.status} />
                    </td>
                    <td>
                      <When value={revision.created_at} />
                    </td>
                    <td>
                      <When value={revision.approved_at} />
                    </td>
                    <td>
                      <When value={revision.revoked_at} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
