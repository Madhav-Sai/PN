"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../../lib/api";
import { can, useSession } from "../../lib/session";
import type { EngagementDetail, ScopeRevision } from "../../lib/types";
import { EngagementControls } from "./controls";
import { Notice, Status, When, withOrg } from "../../lib/ui";

function notInForce(reason: string | null): string {
  switch (reason) {
    case "engagement_stopped":
      return "the engagement is stopped.";
    case "global_stop":
      return "the operator's global stop is on.";
    case "scope_not_yet_valid":
      return "its window has not started.";
    case "scope_expired":
      return "its window has ended.";
    case "scope_revoked":
      return "it was revoked.";
    default:
      return reason ?? "unknown reason.";
  }
}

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
      <dt>Signed by</dt>
      <dd>
        {rules.client_authorizer ?? "not recorded"}
        {rules.authorization_signed_at ? <>, <When value={rules.authorization_signed_at} /></> : null}
      </dd>
      <dt>AI processing</dt>
      <dd>{rules.ai_processing === "none" ? "Not allowed" : "Local model only"}</dd>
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
  const [engagement, setEngagement] = useState<EngagementDetail | null>(null);
  const [revisions, setRevisions] = useState<ScopeRevision[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!org) return;
    Promise.all([
      api<EngagementDetail>(`/v1/engagements/${id}`, org.id),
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
  // "In force" is the server's verdict (authorized_scope): an approved revision can be
  // outside its window or under a stop, and then nothing is authorized.
  const inForce = engagement.in_force;
  const approved = inForce ? (revisions.find((revision) => revision.revision === inForce.revision) ?? null) : null;
  const approvedIdle = inForce ? null : (revisions.find((revision) => revision.status === "approved") ?? null);
  const pending = latest?.status === "draft" ? latest : null;

  async function activate() {
    if (!org || !pending) return;
    setBusy(true);
    setMessage(null);
    try {
      await api(`/v1/scope-revisions/${pending.id}/approval`, org.id, { method: "POST" });
      setConfirmed(false);
      setMessage(`Revision ${pending.revision} approved. Whether it is in force is shown below.`);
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
        {can(org, "read_inventory") && <Link href={withOrg(`/engagements/${id}/assets`, org.id)}>Assets</Link>}
        {can(org, "read_checks") && <Link href={withOrg(`/engagements/${id}/checks`, org.id)}>Checks</Link>}
        {can(org, "create_scope_draft") && can(org, "create_engagement_draft") && !pending && revisions.length > 0 && (
          <Link href={withOrg(`/engagements/new`, org.id) + `&engagement=${id}`}>Draft a new scope revision</Link>
        )}
      </p>
      {message && <Notice kind="info">{message}</Notice>}

      <section aria-labelledby="in-force">
        <h2 id="in-force">Authorized scope</h2>
        {approved ? (
          <div className="scope scope-active" data-scope="active">
            <p>
              <strong>In force: revision {approved.revision}</strong>, approved <When value={approved.approved_at} />, until{" "}
              <When value={inForce?.expires_at} />.
            </p>
            <RevisionRules revision={approved} />
          </div>
        ) : (
          <div className="scope scope-none" data-scope="none">
            <p>Nothing is authorized for this engagement.</p>
            {approvedIdle && (
              <p data-testid="not-in-force">
                Revision {approvedIdle.revision} is approved but not in force:{" "}
                {notInForce(engagement.not_in_force_reason)}
              </p>
            )}
          </div>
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
            {can(org, "create_scope_draft") && can(org, "create_engagement_draft") && (
              <Link href={withOrg(`/engagements/new`, org.id) + `&engagement=${id}`}>Draft a scope</Link>
            )}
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
      {can(org, "control_engagement") && <EngagementControls engagement={engagement} org={org.id} onDone={load} />}
    </div>
  );
}
