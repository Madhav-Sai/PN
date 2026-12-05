"use client";

import { type FormEvent, useCallback, useEffect, useId, useState } from "react";

import { ApiError, api } from "../../lib/api";
import { type Organization, can, useSession } from "../../lib/session";
import type { EngagementListItem } from "../../lib/types";
import { Notice, When } from "../../lib/ui";

// Tier 2: organization administration. Every action is the server's rule: retention
// is owner-only, deletion needs two people and a cooling-off period, a legal hold
// blocks deletion, and the audit log is append-only and hash-chained.
type Deletion = {
  id: string;
  engagement_id: string;
  reason: string;
  requested_at: string;
  decision: string | null;
  decision_reason: string | null;
  executed_at: string | null;
};
type Hold = { id: string; engagement_id: string; reason: string; placed_at: string; released_by: string | null };
type Member = { id: string; display_name: string; status: string; role: string };
type AuditEvent = { id: string; sequence: number; action: string; outcome: string; reason: string | null; event_time: string };

function useEngagements(org: Organization) {
  const [list, setList] = useState<EngagementListItem[]>([]);
  useEffect(() => {
    api<EngagementListItem[]>("/v1/engagements", org.id).then(setList).catch(() => setList([]));
  }, [org.id]);
  return list;
}

function say(failure: unknown): string {
  return failure instanceof ApiError ? failure.message : "The request failed";
}

function Retention({ org }: { org: Organization }) {
  const [days, setDays] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const id = useId();
  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api("/v1/organizations/retention", org.id, {
        method: "PUT",
        body: { retention_days: days.trim() ? Number(days) : null },
      });
      setMessage(days.trim() ? `Closed engagements are kept for ${days} days.` : "Closed engagements are kept until deleted on request.");
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  return (
    <section aria-label="Retention">
      <h2>Retention</h2>
      <form onSubmit={submit}>
        <label htmlFor={id}>Keep closed engagements for (days, empty for until deleted on request)</label>
        <input id={id} type="number" min={1} max={3650} value={days} onChange={(e) => setDays(e.target.value)} />
        <button type="submit">Save retention</button>
      </form>
      <p className="hint">Backups keep data until they expire; keep this within your contracts' deletion deadlines.</p>
      {message && <Notice kind="info">{message}</Notice>}
    </section>
  );
}

function Holds({ org, engagements }: { org: Organization; engagements: EngagementListItem[] }) {
  const [holds, setHolds] = useState<Hold[]>([]);
  const [engagement, setEngagement] = useState("");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const id = useId();
  const load = useCallback(() => {
    api<Hold[]>("/v1/legal-holds", org.id).then(setHolds).catch(() => setHolds([]));
  }, [org.id]);
  useEffect(load, [load]);
  const name = (e: string) => engagements.find((x) => x.id === e)?.name ?? "an engagement";
  async function place(event: FormEvent) {
    event.preventDefault();
    try {
      await api("/v1/legal-holds", org.id, { method: "POST", body: { engagement_id: engagement, reason: reason.trim() } });
      setMessage("Legal hold placed. The engagement cannot be deleted while it holds.");
      setReason("");
      load();
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  async function release(hold: Hold) {
    const why = window.prompt("Why release this hold?") ?? "";
    if (!why.trim()) return;
    try {
      await api(`/v1/legal-holds/${hold.id}/release`, org.id, { method: "POST", body: { reason: why.trim() } });
      load();
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  return (
    <section aria-label="Legal holds">
      <h2>Legal holds</h2>
      <ul>
        {holds.filter((h) => !h.released_by).map((h) => (
          <li key={h.id}>
            {name(h.engagement_id)}: {h.reason} (since <When value={h.placed_at} />){" "}
            <button type="button" onClick={() => release(h)}>Release</button>
          </li>
        ))}
      </ul>
      <form onSubmit={place}>
        <label htmlFor={`${id}-e`}>Engagement</label>
        <select id={`${id}-e`} required value={engagement} onChange={(e) => setEngagement(e.target.value)}>
          <option value="">Choose…</option>
          {engagements.map((e) => (
            <option key={e.id} value={e.id}>
              {e.name}
            </option>
          ))}
        </select>
        <label htmlFor={`${id}-r`}>Reason</label>
        <input id={`${id}-r`} required maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        <button type="submit">Place legal hold</button>
      </form>
      {message && <Notice kind="info">{message}</Notice>}
    </section>
  );
}

function Deletions({ org, engagements }: { org: Organization; engagements: EngagementListItem[] }) {
  const [items, setItems] = useState<Deletion[]>([]);
  const [engagement, setEngagement] = useState("");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const id = useId();
  const load = useCallback(() => {
    if (!can(org, "read_deletion_requests")) return;
    api<Deletion[]>("/v1/deletion-requests", org.id).then(setItems).catch(() => setItems([]));
  }, [org]);
  useEffect(load, [load]);
  const name = (e: string) => engagements.find((x) => x.id === e)?.name ?? "an engagement";
  async function request(event: FormEvent) {
    event.preventDefault();
    try {
      await api(`/v1/engagements/${engagement}/deletion-requests`, org.id, {
        method: "POST",
        body: { reason: reason.trim() },
      });
      setMessage("Deletion requested. Another person must approve it after the waiting period.");
      setReason("");
      load();
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  async function decide(item: Deletion, decision: "approve" | "reject") {
    const why = window.prompt(`Why ${decision} this deletion?`) ?? "";
    if (!why.trim()) return;
    try {
      await api(`/v1/deletion-requests/${item.id}/decision`, org.id, { method: "POST", body: { decision, reason: why.trim() } });
      setMessage(decision === "approve" ? "Approved. The deletion runs after the waiting period." : "Rejected.");
      load();
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  async function cancel(item: Deletion) {
    const why = window.prompt("Why cancel this request?") ?? "";
    if (!why.trim()) return;
    try {
      await api(`/v1/deletion-requests/${item.id}/cancel`, org.id, { method: "POST", body: { reason: why.trim() } });
      load();
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  return (
    <section aria-label="Deletion requests">
      <h2>Deletion requests</h2>
      <ul>
        {items.map((d) => (
          <li key={d.id} data-deletion={d.id}>
            {name(d.engagement_id)}: {d.reason} — {d.executed_at ? "deleted" : d.decision ?? "awaiting a decision"}{" "}
            {!d.decision && can(org, "decide_deletion") && (
              <>
                <button type="button" onClick={() => decide(d, "approve")}>Approve</button>{" "}
                <button type="button" onClick={() => decide(d, "reject")}>Reject</button>{" "}
              </>
            )}
            {!d.executed_at && can(org, "request_deletion") && (
              <button type="button" onClick={() => cancel(d)}>Cancel</button>
            )}
          </li>
        ))}
      </ul>
      {can(org, "request_deletion") && (
        <form onSubmit={request}>
          <label htmlFor={`${id}-e`}>Engagement to delete (closed engagements only)</label>
          <select id={`${id}-e`} required value={engagement} onChange={(e) => setEngagement(e.target.value)}>
            <option value="">Choose…</option>
            {engagements.filter((e) => e.status === "closed").map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
              </option>
            ))}
          </select>
          <label htmlFor={`${id}-r`}>Reason</label>
          <input id={`${id}-r`} required maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
          <button type="submit">Request deletion</button>
        </form>
      )}
      {message && <Notice kind="info">{message}</Notice>}
    </section>
  );
}

function Members({ org }: { org: Organization }) {
  const [members, setMembers] = useState<Member[]>([]);
  useEffect(() => {
    api<Member[]>(`/v1/organizations/${org.id}/members`, org.id).then(setMembers).catch(() => setMembers([]));
  }, [org.id]);
  return (
    <section aria-label="Members">
      <h2>Members</h2>
      <ul>
        {members.map((m) => (
          <li key={m.id}>
            {m.display_name} — {m.role}
            {m.status !== "active" ? ` (${m.status})` : ""}
          </li>
        ))}
      </ul>
      <p className="hint">Members are added by the operator (see the deployment guide); sign-in never creates accounts.</p>
    </section>
  );
}

function Audit({ org }: { org: Organization }) {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [intact, setIntact] = useState<boolean | null>(null);
  useEffect(() => {
    api<{ events: AuditEvent[] }>("/v1/audit-events?limit=100", org.id).then((p) => setEvents(p.events)).catch(() => {});
    api<{ intact: boolean }>("/v1/audit-events/verification", org.id).then((v) => setIntact(v.intact)).catch(() => {});
  }, [org.id]);
  return (
    <section aria-label="Audit log">
      <h2>Audit log</h2>
      {intact !== null && (
        <p data-testid="audit-integrity">
          {intact ? "Integrity check passed: no event has been altered or removed." : "INTEGRITY CHECK FAILED: report this."}
        </p>
      )}
      <ol className="plain">
        {events.map((e) => (
          <li key={e.id}>
            <When value={e.event_time} /> — {e.action} ({e.outcome}){e.reason ? `: ${e.reason}` : ""}
          </li>
        ))}
      </ol>
    </section>
  );
}

export default function OrganizationSettings() {
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  if (!org) return null;
  return <Settings org={org} />;
}

function Settings({ org }: { org: Organization }) {
  const engagements = useEngagements(org);
  const any = ["set_retention", "manage_legal_holds", "read_deletion_requests", "request_deletion", "list_members", "read_audit"]
    .some((p) => can(org, p));
  return (
    <div className="page">
      <h1>Organization</h1>
      {!any && <Notice kind="info">Your role has no administration tasks here.</Notice>}
      {can(org, "set_retention") && <Retention org={org} />}
      {can(org, "manage_legal_holds") && <Holds org={org} engagements={engagements} />}
      {(can(org, "read_deletion_requests") || can(org, "request_deletion")) && (
        <Deletions org={org} engagements={engagements} />
      )}
      {can(org, "list_members") && <Members org={org} />}
      {can(org, "read_audit") && <Audit org={org} />}
    </div>
  );
}
