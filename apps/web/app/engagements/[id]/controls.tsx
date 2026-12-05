"use client";

/**
 * Tier 2: stop, resume and close an engagement. Each needs a reason, recorded in the
 * audit log. Resuming revokes every approved scope, so work needs a fresh approval;
 * closing is final. The server enforces both; this panel says so before acting.
 */

import { type FormEvent, useId, useState } from "react";

import { ApiError, api } from "../../lib/api";
import type { EngagementDetail } from "../../lib/types";
import { Notice } from "../../lib/ui";

type Action = "stop" | "resume" | "close";
const EXPLAIN: Record<Action, string> = {
  stop: "Stop all new work now. Nothing new can start until it is resumed.",
  resume:
    "Resume after a stop. Every approved scope is revoked, so a fresh scope approval is needed before any work.",
  close: "Close the engagement for good. It cannot be reopened; its data stays until retention removes it.",
};

export function EngagementControls({
  engagement,
  org,
  onDone,
}: {
  engagement: EngagementDetail;
  org: string;
  onDone: () => void;
}) {
  const [action, setAction] = useState<Action | null>(null);
  const [reason, setReason] = useState("");
  const [sure, setSure] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const id = useId();
  if (engagement.status === "closed") return <p className="hint">This engagement is closed.</p>;
  const stopped = engagement.status === "stopped" || engagement.stopped_at !== null;
  const offered: Action[] = stopped ? ["resume", "close"] : ["stop", "close"];

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!action) return;
    try {
      await api(`/v1/engagements/${engagement.id}/${action}`, org, { method: "POST", body: { reason: reason.trim() } });
      setMessage(
        action === "stop" ? "Stopped." : action === "resume" ? "Resumed. Approve a scope before any work." : "Closed.",
      );
      setAction(null);
      setReason("");
      setSure(false);
      onDone();
    } catch (failure) {
      setMessage(failure instanceof ApiError ? failure.message : "The request failed");
    }
  }

  return (
    <section aria-label="Engagement controls" data-testid="engagement-controls">
      <h2>Controls</h2>
      {offered.map((a) => (
        <button key={a} type="button" aria-pressed={action === a} onClick={() => { setAction(a); setSure(false); }}>
          {a === "stop" ? "Stop engagement" : a === "resume" ? "Resume engagement" : "Close engagement"}
        </button>
      ))}
      {action && (
        <form onSubmit={submit}>
          <p>{EXPLAIN[action]}</p>
          <label htmlFor={`${id}-r`}>Reason (kept in the audit log)</label>
          <input id={`${id}-r`} required maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
          {action === "close" && (
            <label className="block">
              <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} /> I understand closing
              is final
            </label>
          )}
          <button type="submit" disabled={!reason.trim() || (action === "close" && !sure)}>
            Confirm
          </button>
        </form>
      )}
      {message && <Notice kind="info">{message}</Notice>}
    </section>
  );
}
