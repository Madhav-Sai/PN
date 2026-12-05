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
  ["report.pdf", "Report (PDF)"],
  ["report.docx", "Report (Word)"],
  ["report.md", "Report (Markdown)"],
  ["remediation.csv", "Remediation tracker (CSV)"],
  ["coverage.csv", "Coverage matrix (CSV)"],
] as const;

type NarrativeSummary = { id: string; invalid_paragraphs: number; model: string; created_at: string };
type Paragraph = { text: string; claims: { finding_id: string; evidence_link_ids: string[] }[]; problems: string[] };
type Narrative = NarrativeSummary & { content: { sections: { heading: string; paragraphs: Paragraph[] }[] } };

type Qa = { passed: boolean; blockers: Issue[]; warnings: Issue[] };
type Issue = { check: string; where: string; detail: string };

/** Release checks: blockers stop a release; matched text is never shown. */
function QaCheck({ snapshot, org, narrative, label }: { snapshot: Snapshot; org: string; narrative?: string; label: string }) {
  const [qa, setQa] = useState<Qa | null>(null);
  const [failed, setFailed] = useState(false);
  const query = narrative ? `?narrative=${narrative}` : "";
  return (
    <div className="qa">
      <button
        type="button"
        onClick={() =>
          void api<Qa>(`/v1/report-snapshots/${snapshot.id}/qa${query}`, org)
            .then((result) => {
              setQa(result);
              setFailed(false);
            })
            .catch(() => setFailed(true))
        }
      >
        {label}
      </button>
      {failed && <Notice kind="error">The checks could not run.</Notice>}
      {qa && (
        <div data-testid="qa" data-passed={qa.passed}>
          <Notice kind={qa.passed ? "info" : "error"}>
            {qa.passed
              ? "No blockers: this can go to a reviewer for release."
              : `${qa.blockers.length} blocker(s): this cannot be released until they are fixed.`}
          </Notice>
          {[...qa.blockers.map((i) => ["Blocker", i] as const), ...qa.warnings.map((i) => ["Warning", i] as const)].length > 0 && (
            <ul>
              {qa.blockers.map((issue, n) => (
                <li key={`b${n}`} data-issue={issue.check}>
                  <strong>Blocker:</strong> {issue.check.replaceAll("_", " ")} in {issue.where} ({issue.detail.replaceAll("_", " ")})
                </li>
              ))}
              {qa.warnings.map((issue, n) => (
                <li key={`w${n}`} data-issue={issue.check}>
                  Warning: {issue.check.replaceAll("_", " ")} in {issue.where} ({issue.detail})
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

/** An AI draft, with every invalid claim marked; never a report by itself. */
function Drafts({ snapshot, org, canDraft }: { snapshot: Snapshot; org: string; canDraft: boolean }) {
  const [list, setList] = useState<NarrativeSummary[] | null>(null);
  const [open, setOpen] = useState<Narrative | null>(null);
  const [note, setNote] = useState<{ kind: "error" | "info"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const route = `/v1/report-snapshots/${snapshot.id}/narratives`;

  const load = useCallback(async () => {
    setList(await api<NarrativeSummary[]>(route, org));
  }, [route, org]);

  async function draft() {
    setBusy(true);
    setNote(null);
    try {
      const made = await api<NarrativeSummary>(route, org, { method: "POST" });
      setNote({ kind: "info", text: `Draft ready: ${made.invalid_paragraphs} paragraph(s) with invalid claims.` });
      await load();
    } catch (failure) {
      const code = failure instanceof ApiError ? failure.code : undefined;
      setNote({
        kind: "error",
        text:
          code === "model_unavailable"
            ? "No local model is available, so no draft was made. The report exports do not need one."
            : code === "no_confirmed_findings"
              ? "This snapshot has no confirmed findings to describe."
              : "The model's answer was unusable, so no draft was kept.",
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="drafts">
      <div className="actions">
        {list === null && (
          <button type="button" onClick={() => void load()}>
            Show narrative drafts
          </button>
        )}
        {canDraft && (
          <button type="button" onClick={() => void draft()} disabled={busy}>
            {busy ? "Drafting…" : "Draft narrative with the local model"}
          </button>
        )}
      </div>
      {note && <Notice kind={note.kind}>{note.text}</Notice>}
      {list && list.length === 0 && <p>No drafts.</p>}
      {list && list.length > 0 && (
        <ul>
          {list.map((item) => (
            <li key={item.id} data-narrative={item.id}>
              Draft by {item.model}, <When value={item.created_at} />:{" "}
              {item.invalid_paragraphs === 0 ? "all claims check out" : `${item.invalid_paragraphs} with invalid claims`}{" "}
              <button
                type="button"
                onClick={() => void api<Narrative>(`/v1/report-narratives/${item.id}`, org).then(setOpen)}
              >
                Read
              </button>
            </li>
          ))}
        </ul>
      )}
      {open && (
        <article className="narrative" data-testid="narrative">
          <Notice kind="error">
            AI draft, not reviewed. Paragraphs marked invalid cite findings or facts the snapshot does not support.
          </Notice>
          <QaCheck snapshot={snapshot} org={org} narrative={open.id} label="Check this draft for release" />
          {open.content.sections.map((section, s) => (
            <section key={s}>
              <h4>{section.heading}</h4>
              {section.paragraphs.map((paragraph, p) => (
                <div key={p} className={paragraph.problems.length ? "claim-invalid" : "claim-ok"} data-invalid={paragraph.problems.length > 0}>
                  <p>{paragraph.text}</p>
                  <p className="hint">
                    Cites: {paragraph.claims.map((c) => c.finding_id).join(", ") || "nothing"}
                  </p>
                  {paragraph.problems.length > 0 && (
                    <ul className="problems">
                      {paragraph.problems.map((problem) => (
                        <li key={problem}>{problem.replaceAll("_", " ")}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </section>
          ))}
        </article>
      )}
    </div>
  );
}

type Release = {
  id: string;
  snapshot_id: string;
  amends_release_id: string | null;
  reason: string;
  approved_by: string;
  approved_at: string;
};

type Preview = {
  template: string;
  template_verified_against: string | null;
  exportable: boolean;
  findings: { finding_id: string; payload: Record<string, unknown>; problems: string[] }[];
};

/** A dry run of what an export of this release would send. Sends nothing. */
function ExportPreview({ release, org }: { release: Release; org: string }) {
  const [preview, setPreview] = useState<Preview | null>(null);
  return (
    <div>
      <button type="button" onClick={() => void api<Preview>(`/v1/report-releases/${release.id}/export-preview`, org).then(setPreview)}>
        Preview export
      </button>
      {preview && (
        <div data-testid="export-preview">
          {preview.template_verified_against === null && (
            <Notice kind="error">
              The field template ({preview.template}) has not been checked against a real reporting tool yet.
            </Notice>
          )}
          <p>
            {preview.findings.length} finding(s);{" "}
            {preview.exportable ? "all fields map." : "some fields have problems and nothing would be sent."}
          </p>
          <ul>
            {preview.findings.map((f) => (
              <li key={f.finding_id}>
                {String(f.payload.title ?? f.finding_id)}: {f.problems.length ? f.problems.join("; ") : "ready"}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

const RELEASE_REFUSALS: Record<string, string> = {
  qa_blocked: "The release checks found blockers. Fix them in a new snapshot first.",
  already_released: "This engagement already has a released report; release a newer snapshot as an amendment.",
  already_amended: "That release was already amended.",
  amendment_not_newer: "An amendment must release a newer snapshot.",
};

/** A reviewer's release of one snapshot, or an amendment of the latest release. */
function ReleaseForm({ snapshot, org, latest, onDone }: {
  snapshot: Snapshot; org: string; latest: Release | null; onDone: () => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ kind: "error" | "info"; text: string } | null>(null);
  async function release() {
    setBusy(true);
    setNote(null);
    try {
      await api(`/v1/report-snapshots/${snapshot.id}/releases`, org, {
        method: "POST",
        body: { reason: reason.trim(), ...(latest ? { amends_release_id: latest.id } : {}) },
      });
      setReason("");
      setNote({ kind: "info", text: latest ? "Released as an amendment." : "Released." });
      await onDone();
    } catch (failure) {
      const code = failure instanceof ApiError ? failure.code : undefined;
      setNote({ kind: "error", text: (code && RELEASE_REFUSALS[code]) || "The release was refused." });
    } finally {
      setBusy(false);
    }
  }
  const label = latest ? "Release as an amendment of the current report" : "Release this snapshot as the report";
  return (
    <div className="release">
      <label className="field">
        Reason for release (recorded)
        <textarea rows={2} value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} />
      </label>
      <button type="button" onClick={() => void release()} disabled={busy || reason.trim().length < 10}>
        {label}
      </button>
      {note && <Notice kind={note.kind}>{note.text}</Notice>}
    </div>
  );
}

const REFUSALS: Record<string, string> = {
  scope_never_approved: "No scope revision was ever approved, so there is nothing to report against.",
  concurrent_snapshot: "Another snapshot was taken at the same moment. Try again.",
};

export default function ReportsPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [snapshots, setSnapshots] = useState<Snapshot[] | null>(null);
  const [releases, setReleases] = useState<Release[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<{ kind: "error" | "info"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!org) return;
    try {
      const [list, released] = await Promise.all([
        api<Snapshot[]>(`/v1/engagements/${id}/report-snapshots`, org.id),
        api<Release[]>(`/v1/engagements/${id}/releases`, org.id),
      ]);
      setSnapshots(list);
      setReleases(released);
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
        `${stem}-r${snapshot.revision}-${releases.some((r) => r.snapshot_id === snapshot.id) ? "released" : "draft"}.${extension}`,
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
      <h2>Released report</h2>
      {releases.length === 0 ? (
        <p data-testid="no-release">Nothing has been released. A reviewer releases a snapshot that passes the checks.</p>
      ) : (
        <ol data-testid="releases">
          {releases.map((item) => {
            const revision = snapshots.find((s) => s.id === item.snapshot_id)?.revision;
            return (
              <li key={item.id} data-release={item.id}>
                {item.amends_release_id ? "Amendment" : "Released"}: snapshot revision {revision ?? "?"},{" "}
                <When value={item.approved_at} />. Reason: {item.reason}
                <ExportPreview release={item} org={org.id} />
              </li>
            );
          })}
        </ol>
      )}
      <h2>Snapshots</h2>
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
              <QaCheck snapshot={snapshot} org={org.id} label="Check for release" />
              {can(org, "release_report") && (
                <ReleaseForm
                  snapshot={snapshot}
                  org={org.id}
                  latest={releases.length ? releases[releases.length - 1] : null}
                  onDone={load}
                />
              )}
              <Drafts snapshot={snapshot} org={org.id} canDraft={can(org, "create_report_snapshot")} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
