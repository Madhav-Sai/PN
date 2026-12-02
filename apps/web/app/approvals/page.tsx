"use client";

import { useCallback, useEffect, useId, useState } from "react";

import { ApiError, api } from "../lib/api";
import { useSession } from "../lib/session";
import type { Approval } from "../lib/types";
import { Notice, Status, When } from "../lib/ui";

function Scope({ approval }: { approval: Approval }) {
  const scope = approval.scope;
  return (
    <dl className="rules">
      <dt>Engagement</dt>
      <dd>{approval.engagement_name}</dd>
      <dt>Scope revision</dt>
      <dd>
        {scope.revision} ({scope.status})
      </dd>
      <dt>Targets</dt>
      <dd>{scope.targets.join(", ") || "—"}</dd>
      <dt>Exclusions</dt>
      <dd>{scope.exclusions.join(", ") || "none"}</dd>
      <dt>Authorization reference</dt>
      <dd>{scope.authorization_reference ?? "—"}</dd>
      <dt>Scope window</dt>
      <dd>
        <When value={scope.starts_at} /> to <When value={scope.expires_at} />
      </dd>
    </dl>
  );
}

function Decide({ approval, org, onDecided }: { approval: Approval; org: string; onDecided: (a: Approval) => void }) {
  const id = useId();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function decide(decision: "grant" | "reject") {
    setBusy(true);
    setError(null);
    try {
      await api(`/v1/approvals/${approval.id}/decision`, org, { method: "POST", body: { decision, reason: reason.trim() } });
      onDecided(await api<Approval>(`/v1/approvals/${approval.id}`, org));
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        setError(`Not decided: ${failure.message}. The current state is shown.`);
        onDecided(await api<Approval>(`/v1/approvals/${approval.id}`, org).catch(() => approval));
      } else if (failure instanceof ApiError && failure.status === 403) {
        setError(`Not decided: ${failure.message}.`);
      } else {
        setError("Not decided: the request failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  const empty = reason.trim().length === 0;
  return (
    <div className="activation">
      <div className="field">
        <label htmlFor={`${id}-reason`}>Reason for your decision (required, recorded)</label>
        <textarea id={`${id}-reason`} rows={2} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
      </div>
      <div className="actions">
        <button type="button" disabled={busy || empty} onClick={() => decide("grant")}>
          Grant this request
        </button>
        <button type="button" disabled={busy || empty} onClick={() => decide("reject")}>
          Reject this request
        </button>
      </div>
      {error && <Notice kind="error">{error}</Notice>}
    </div>
  );
}

function Card({ approval, org, onDecided }: { approval: Approval; org: string; onDecided: (a: Approval) => void }) {
  const pending = approval.status === "pending";
  return (
    <li className="approval" data-approval={approval.id} data-state={approval.expired && pending ? "expired" : approval.status}>
      <h3>{approval.action.replaceAll("_", " ")}</h3>
      <p>
        <Status value={approval.status} />{" "}
        {pending &&
          (approval.expired ? (
            <strong>Expired: it can no longer be decided.</strong>
          ) : (
            <>
              Expires <When value={approval.expires_at} />
            </>
          ))}
      </p>
      <p>
        <strong>Request:</strong> {approval.input_summary}
      </p>
      <p className="hint">
        Input fingerprint (SHA-256) <code>{approval.input_hash}</code>. A different input cannot use this approval.
      </p>
      <p className="hint">
        Requested <When value={approval.requested_at} />
      </p>
      <Scope approval={approval} />
      {approval.reason && (
        <p>
          <strong>Reviewer reason:</strong> {approval.reason} (<When value={approval.decided_at} />)
        </p>
      )}
      {pending && !approval.expired && <Decide approval={approval} org={org} onDecided={onDecided} />}
    </li>
  );
}

export default function ApprovalsPage() {
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [approvals, setApprovals] = useState<Approval[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!org) return;
    api<Approval[]>("/v1/approvals", org.id)
      .then(setApprovals)
      .catch((failure) => setError(failure instanceof ApiError ? failure.message : "Could not load approvals"));
  }, [org]);
  useEffect(load, [load]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!approvals) return <p>Loading…</p>;
  const replace = (next: Approval) => setApprovals((all) => all?.map((a) => (a.id === next.id ? next : a)) ?? null);
  const open = approvals.filter((a) => a.status === "pending" && !a.expired);
  const rest = approvals.filter((a) => !(a.status === "pending" && !a.expired));
  return (
    <div className="page">
      <h1>Approvals</h1>
      <p className="hint">Each request is decided on its own, with a reason. There is no approve-all.</p>
      <section aria-labelledby="waiting">
        <h2 id="waiting">Waiting for a decision ({open.length})</h2>
        {open.length === 0 ? (
          <p>Nothing is waiting.</p>
        ) : (
          <ul className="approvals">
            {open.map((approval) => (
              <Card key={approval.id} approval={approval} org={org.id} onDecided={replace} />
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="decided">
        <h2 id="decided">Decided or expired ({rest.length})</h2>
        {rest.length > 0 && (
          <ul className="approvals">
            {rest.map((approval) => (
              <Card key={approval.id} approval={approval} org={org.id} onDecided={replace} />
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
