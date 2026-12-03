"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, api } from "../../lib/api";
import { fetchEvents } from "../../lib/events";
import { can, useSession } from "../../lib/session";
import type { RunDetail, RunEvent, RunTask } from "../../lib/types";
import { Notice, Status, When, withOrg } from "../../lib/ui";

const MAX_EVENTS = 200;
const ENDED = new Set(["completed", "stopped", "failed", "cancelled"]);

/** Why new work is refused, in words. Codes come from the server, unchanged. */
function blockedText(code: string, run: RunDetail): string {
  switch (code) {
    case "run_paused":
      return "The run is paused: nothing new starts until it is resumed.";
    case "run_created":
      return "The run has not started yet.";
    case "global_stop":
      return "The operator's global stop is on: no work runs anywhere.";
    case "engagement_stopped":
      return "The engagement is stopped. It must be resumed and a fresh scope approved before any work.";
    case "engagement_unavailable":
      return "The engagement is not available.";
    case "scope_unapproved":
      return "No approved scope is in force.";
    case "scope_revoked":
      return "The approved scope was revoked.";
    case "scope_not_yet_valid":
      return "The approved scope's window has not started yet.";
    case "scope_expired":
      return "The approved scope's window has ended.";
    case "scope_changed":
      return `The scope in force is not revision ${run.scope_revision}, the one this run started under.`;
    default:
      return code.startsWith("run_") ? `The run has ended (${code.slice(4)}): it does no new work.` : code;
  }
}

function refusalText(code: string): string {
  switch (code) {
    case "stale_run_version":
      return "Someone changed this run after you loaded it. The current state is shown below; check it and try again.";
    case "scope_denied":
      return "Refused: no approved scope is in force for this engagement (see the reasons below).";
    case "scope_changed":
      return "Refused: the scope changed since this run started. Start a new run under the current scope.";
    case "scope_unbound":
      return "Refused: this run never started under an approved scope.";
    case "invalid_run_transition":
    case "run_not_running":
    case "run_not_paused":
      return "Refused: the run is no longer in a state that allows this.";
    case "role_not_permitted":
      return "Refused: your role cannot control runs.";
    default:
      return `Refused: ${code}`;
  }
}

type Connection = { state: "live" | "lost" | "signed_out"; checked: Date | null };

export default function RunPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [run, setRun] = useState<RunDetail | null>(null);
  const [tasks, setTasks] = useState<RunTask[] | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [connection, setConnection] = useState<Connection>({ state: "live", checked: null });
  const [reason, setReason] = useState("");
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [confirmStop, setConfirmStop] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "error" | "info"; text: string } | null>(null);
  const cursor = useRef<string | null>(null);

  const refresh = useCallback(async () => {
    if (!org) return;
    const [detail, list] = await Promise.all([
      api<RunDetail>(`/v1/runs/${id}`, org.id),
      api<RunTask[]>(`/v1/runs/${id}/tasks`, org.id),
    ]);
    setRun(detail);
    setTasks(list);
  }, [id, org]);

  useEffect(() => {
    if (!org) return;
    refresh().catch((failure) =>
      setError(failure instanceof ApiError && failure.status === 404 ? "This run is not available." : "Could not load the run."),
    );
  }, [org, refresh]);

  // Poll the event stream from the last event seen and re-read the run on every poll.
  // Stops, scope expiry and revocation change what may run without any run event, so
  // the state is "live" only when the server's verdict itself was just re-read.
  useEffect(() => {
    if (!org) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = 2000;
    const poll = async () => {
      try {
        const page = await fetchEvents(id, org.id, cursor.current);
        if (!active) return;
        delay = page.retryMs;
        if (page.events.length > 0) {
          cursor.current = page.events[page.events.length - 1].id;
          setEvents((seen) => [...page.events.slice().reverse(), ...seen].slice(0, MAX_EVENTS));
        }
        await refresh();
        if (!active) return;
        setConnection({ state: "live", checked: new Date() });
      } catch (failure) {
        if (!active) return;
        if (failure instanceof ApiError && failure.status === 401) {
          setConnection((current) => ({ state: "signed_out", checked: current.checked }));
          return; // Polling stops; signing in again reloads the page.
        }
        setConnection((current) => ({ state: "lost", checked: current.checked }));
        delay = Math.min(delay * 2, 15000);
      }
      if (active) timer = setTimeout(poll, delay);
    };
    poll();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, [id, org, refresh]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!run || !tasks) return <p>Loading…</p>;
  const controls = can(org, "control_engagement");
  const ended = ENDED.has(run.state);

  async function control(action: "pause" | "resume" | "cancel") {
    if (!org || !run) return;
    setBusy(true);
    setMessage(null);
    try {
      const next = await api<RunDetail>(`/v1/runs/${run.id}/${action}`, org.id, {
        method: "POST",
        body: { reason: reason.trim(), expected_version: run.version },
      });
      setRun(next);
      setReason("");
      setConfirmCancel(false);
      setMessage({ kind: "info", text: `Run ${next.state}.` });
      await refresh();
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        const data = failure.data as { detail?: string; run?: RunDetail } | null;
        if (data?.run) setRun(data.run);
        setMessage({ kind: "error", text: refusalText(data?.detail ?? failure.message) });
      } else if (failure instanceof ApiError && failure.status === 401) {
        setMessage({ kind: "error", text: "Your session has ended. Sign in again; nothing was changed." });
      } else {
        setMessage({ kind: "error", text: "The request failed. Nothing is assumed changed; the state below is the server's." });
      }
      await refresh().catch(() => undefined);
    } finally {
      setBusy(false);
    }
  }

  async function stopEngagement() {
    if (!org || !run) return;
    setBusy(true);
    setMessage(null);
    try {
      await api(`/v1/engagements/${run.engagement_id}/stop`, org.id, {
        method: "POST",
        body: { reason: reason.trim() },
      });
      setReason("");
      setConfirmStop(false);
      setMessage({ kind: "info", text: "Engagement stopped. Every run in it is refused new work." });
      await refresh();
    } catch (failure) {
      setMessage({
        kind: "error",
        text: failure instanceof ApiError ? `Not stopped: ${failure.message}` : "Not stopped: the request failed.",
      });
    } finally {
      setBusy(false);
    }
  }

  const needsReason = reason.trim().length === 0;
  return (
    <div className="page">
      <p>
        <Link href={withOrg(`/engagements/${run.engagement_id}/runs`, org.id)}>All runs</Link>
      </p>
      <h1>Run: {run.purpose}</h1>
      <p>
        State <Status value={run.state} /> · version {run.version} · scope revision {run.scope_revision ?? "none"} ·
        started <When value={run.created_at} />
      </p>
      {run.state_reason && <p>Last change: {run.state_reason}</p>}
      <p className="hint" data-testid="connection" aria-live="polite">
        {connection.state === "live" && connection.checked && <>Live: checked <When value={connection.checked.toISOString()} /></>}
        {connection.state === "lost" && (
          <>Connection lost. Showing the last state the server sent; retrying.</>
        )}
        {connection.state === "signed_out" && (
          <>
            Your session has ended; updates stopped. <a href="/v1/auth/login">Sign in again</a>.
          </>
        )}
      </p>

      <section aria-labelledby="blocked">
        <h2 id="blocked">Can it do new work?</h2>
        {run.blocked.length === 0 ? (
          <p data-testid="blocked-none">Yes: nothing blocks this run now.</p>
        ) : (
          <ul data-testid="blocked">
            {run.blocked.map((code) => (
              <li key={code} data-code={code}>
                {blockedText(code, run)}
              </li>
            ))}
          </ul>
        )}
      </section>

      {message && <Notice kind={message.kind}>{message.text}</Notice>}

      {controls && (
        <section aria-labelledby="controls">
          <h2 id="controls">Controls</h2>
          <div className="field">
            <label htmlFor="reason">Reason (recorded in the audit log)</label>
            <textarea id="reason" rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
          </div>
          <div className="actions">
            {run.state === "running" && (
              <button type="button" disabled={busy || needsReason} onClick={() => control("pause")}>
                Pause run
              </button>
            )}
            {run.state === "paused" && (
              <button type="button" disabled={busy || needsReason} onClick={() => control("resume")}>
                Resume run
              </button>
            )}
          </div>
          {!ended && (
            <div className="activation">
              <label className="check">
                <input type="checkbox" checked={confirmCancel} onChange={(e) => setConfirmCancel(e.target.checked)} /> Cancel
                this run and every unfinished task. This cannot be undone.
              </label>
              <button type="button" disabled={busy || needsReason || !confirmCancel} onClick={() => control("cancel")}>
                Cancel run
              </button>
            </div>
          )}
          <div className="activation">
            <label className="check">
              <input type="checkbox" checked={confirmStop} onChange={(e) => setConfirmStop(e.target.checked)} /> Emergency
              stop the whole engagement. Resuming it later requires a fresh scope approval.
            </label>
            <button type="button" disabled={busy || needsReason || !confirmStop} onClick={stopEngagement}>
              Stop engagement
            </button>
          </div>
          {needsReason && <p className="hint">Enter a reason to enable the controls.</p>}
        </section>
      )}

      <section aria-labelledby="tasks">
        <h2 id="tasks">Tasks</h2>
        <p>
          {Object.entries(run.tasks)
            .map(([state, count]) => `${count} ${state.replace("_", " ")}`)
            .join(", ") || "No tasks."}
        </p>
        {tasks.length > 0 && (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">Task</th>
                  <th scope="col">State</th>
                  <th scope="col">Reason</th>
                  <th scope="col">Updated</th>
                </tr>
              </thead>
              <tbody>
                {tasks.map((task) => (
                  <tr key={task.id} data-task={task.id}>
                    <td>{task.task_type.replaceAll("_", " ")}</td>
                    <td>
                      <Status value={task.state} />
                    </td>
                    <td>{task.state_reason ?? "—"}</td>
                    <td>
                      <When value={task.updated_at} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="activity">
        <h2 id="activity">Activity</h2>
        <p className="hint">State changes as the server records them, newest first. No progress is estimated.</p>
        {events.length === 0 ? (
          <p>No activity received yet.</p>
        ) : (
          <ol className="activity" data-testid="activity" aria-live="polite" aria-relevant="additions">
            {events.map((event) => (
              <li key={event.id} data-event={event.id}>
                <When value={event.at} /> {event.object_type} {event.from_state ?? "—"} → {event.to_state}
                {event.reason ? `: ${event.reason}` : ""}
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
