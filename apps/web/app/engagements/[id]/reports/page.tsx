"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ApiError, api, downloadFile } from "../../../lib/api";
import { can, useSession } from "../../../lib/session";
import { Notice, When } from "../../../lib/ui";

type Snapshot = {
  id: string;
  revision: number;
  scope_revision: number;
  content_sha256: string;
  created_at: string;
};

const EXPORTS = [
  ["report.md", "Report (Markdown)"],
  ["remediation.csv", "Remediation tracker (CSV)"],
  ["coverage.csv", "Coverage matrix (CSV)"],
] as const;

const REFUSALS: Record<string, string> = {
  scope_never_approved: "No scope revision was ever approved, so there is nothing to report against.",
  concurrent_snapshot: "Another snapshot was taken at the same moment. Try again.",
};

export default function ReportsPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [snapshots, setSnapshots] = useState<Snapshot[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<{ kind: "error" | "info"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!org) return;
    try {
      setSnapshots(await api<Snapshot[]>(`/v1/engagements/${id}/report-snapshots`, org.id));
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "Could not load report snapshots");
    }
  }, [id, org]);

  useEffect(() => {
    void load();
  }, [load]);

  async function take() {
    if (!org) return;
    setBusy(true);
    setMessage(null);
    try {
      const made = await api<Snapshot>(`/v1/engagements/${id}/report-snapshots`, org.id, { method: "POST" });
      setMessage({ kind: "info", text: `Snapshot revision ${made.revision} taken.` });
      await load();
    } catch (failure) {
      const code = failure instanceof ApiError ? failure.code : undefined;
      setMessage({ kind: "error", text: (code && REFUSALS[code]) || "The snapshot was refused." });
    } finally {
      setBusy(false);
    }
  }

  async function download(snapshot: Snapshot, name: string) {
    if (!org) return;
    const [stem, extension] = name.split(".");
    try {
      await downloadFile(
        `/v1/report-snapshots/${snapshot.id}/exports/${name}`,
        org.id,
        `${stem}-r${snapshot.revision}.${extension}`,
      );
    } catch {
      setMessage({ kind: "error", text: "The download failed." });
    }
  }

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!snapshots) return <p>Loading…</p>;
  return (
    <div className="page">
      <h1>Reports</h1>
      <p className="hint">
        A snapshot fixes the confirmed findings, scope, coverage and limitations at one moment. It never changes;
        every export is generated from it, so the same snapshot always gives the same files.
      </p>
      {can(org, "create_report_snapshot") && (
        <button type="button" onClick={() => void take()} disabled={busy}>
          {busy ? "Taking snapshot…" : "Take snapshot now"}
        </button>
      )}
      {message && <Notice kind={message.kind}>{message.text}</Notice>}
      {snapshots.length === 0 ? (
        <p>No snapshots yet.</p>
      ) : (
        <ul className="approvals">
          {snapshots.map((snapshot) => (
            <li key={snapshot.id} className="approval" data-snapshot={snapshot.revision}>
              <h3>Snapshot revision {snapshot.revision}</h3>
              <p>
                Taken <When value={snapshot.created_at} />, against scope revision {snapshot.scope_revision}.
              </p>
              <p className="hint">
                SHA-256 <code>{snapshot.content_sha256}</code>
              </p>
              <div className="actions">
                {EXPORTS.map(([name, label]) => (
                  <button key={name} type="button" onClick={() => void download(snapshot, name)}>
                    {label}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
