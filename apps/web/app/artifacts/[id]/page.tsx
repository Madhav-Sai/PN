"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { type FormEvent, useCallback, useEffect, useId, useState } from "react";

import { ApiError, api } from "../../lib/api";
import { can, useSession } from "../../lib/session";
import type { Artifact, Preview, RedactionResult } from "../../lib/types";
import { Notice, When, size, withOrg } from "../../lib/ui";

const UNSUPPORTED: Record<string, string> = {
  binary_media_type: "it is not text",
  undecodable_text: "its text is not valid UTF-8",
  nul_bytes: "it contains NUL bytes",
  too_large: "it is larger than the redaction limit",
  redaction_conflict: "the redactor could not mask it safely",
};

type PreviewState =
  | { kind: "loading" }
  | { kind: "ready"; preview: Preview }
  | { kind: "missing" }
  | { kind: "unsupported"; reason: string }
  | { kind: "derived" }
  | { kind: "failed"; message: string };

/**
 * Redacted by default: content appears only as the server's redacted preview. The
 * original is never rendered; with download permission it can be fetched as a file
 * through a single-use link, after an explicit acknowledgement.
 */
export default function ArtifactPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const ids = useId();
  const [artifact, setArtifact] = useState<Artifact | null>(null);
  const [view, setView] = useState<PreviewState>({ kind: "loading" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [acknowledged, setAcknowledged] = useState(false);
  const [downloadNote, setDownloadNote] = useState<string | null>(null);

  const loadPreview = useCallback(
    async (orgId: string, source: string) => {
      if (source === "derived") return setView({ kind: "derived" });
      try {
        setView({ kind: "ready", preview: await api<Preview>(`/v1/artifacts/${id}/preview`, orgId) });
      } catch (failure) {
        if (failure instanceof ApiError && failure.code === "redaction_required") setView({ kind: "missing" });
        else setView({ kind: "failed", message: failure instanceof ApiError ? failure.message : "Preview unavailable" });
      }
    },
    [id],
  );

  useEffect(() => {
    if (!org) return;
    (async () => {
      try {
        const loaded = await api<Artifact>(`/v1/artifacts/${id}`, org.id);
        setArtifact(loaded);
        await loadPreview(org.id, loaded.source);
      } catch (failure) {
        setError(failure instanceof ApiError ? failure.message : "Could not load the artifact");
      }
    })();
  }, [id, org, loadPreview]);

  async function redact() {
    if (!org || !artifact) return;
    setBusy(true);
    try {
      const result = await api<RedactionResult>(`/v1/artifacts/${id}/redactions`, org.id, { method: "POST" });
      if (result.derived_id === null) {
        const reason = result.report.unsupported ?? "unknown";
        setView({ kind: "unsupported", reason: UNSUPPORTED[reason] ?? reason.replaceAll("_", " ") });
      } else {
        await loadPreview(org.id, artifact.source);
      }
    } catch (failure) {
      setView({ kind: "failed", message: failure instanceof ApiError ? failure.message : "Redaction failed" });
    } finally {
      setBusy(false);
    }
  }

  async function download() {
    if (!org || !acknowledged) return;
    setDownloadNote(null);
    try {
      const grant = await api<{ url: string }>(`/v1/artifacts/${id}/download-grants`, org.id, { method: "POST" });
      setAcknowledged(false);
      window.location.assign(grant.url);
    } catch (failure) {
      setDownloadNote(failure instanceof ApiError ? `Download refused: ${failure.message}` : "Download refused");
    }
  }

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!artifact) return <p>Loading…</p>;
  return (
    <div className="page">
      <p>
        <Link href={withOrg(`/engagements/${artifact.engagement_id}/evidence`, org.id)}>Evidence library</Link>
      </p>
      <h1>Source artifact</h1>
      <dl className="rules">
        <dt>Name</dt>
        <dd>{artifact.display_name ?? "(unnamed)"}</dd>
        <dt>SHA-256</dt>
        <dd>
          <code data-testid="sha256">{artifact.sha256}</code>
        </dd>
        <dt>Type and size</dt>
        <dd>
          {artifact.media_type}, {size(artifact.size_bytes)}
        </dd>
        <dt>Classification</dt>
        <dd data-testid="classification">{artifact.classification}</dd>
        <dt>State</dt>
        <dd>
          {artifact.state.replace("_", " ")}
          {artifact.state_reason ? `: ${artifact.state_reason}` : ""}
        </dd>
        <dt>Received</dt>
        <dd>
          <When value={artifact.received_at} />
        </dd>
      </dl>

      <h2>Redacted preview</h2>
      {view.kind === "loading" && <p>Loading preview…</p>}
      {view.kind === "ready" && (
        <>
          <p data-testid="redaction-summary">
            {view.preview.report.masked} value{view.preview.report.masked === 1 ? "" : "s"} masked,{" "}
            {view.preview.report.flagged} flagged for review.
          </p>
          {view.preview.withheld ? (
            <Notice kind="error">
              <span data-testid="withheld">
                The preview is withheld: this copy holds values flagged for review that cannot be located
                automatically, so none of its text is shown.
                {can(org, "download_artifact")
                  ? " Review the original below before the copy is shared."
                  : " A lead must review it."}
              </span>
            </Notice>
          ) : (
            <>
              {view.preview.ambiguous && (
                <Notice kind="error">
                  Long random values that may be secrets are replaced with [FLAGGED:review]. A lead must check
                  the copy before it is shared.
                </Notice>
              )}
              <pre data-testid="preview" className="preview">
                {view.preview.content}
              </pre>
              {view.preview.truncated && <p>Preview truncated.</p>}
            </>
          )}
        </>
      )}
      {view.kind === "missing" && (
        <>
          <p data-testid="no-preview">No redacted copy yet, so the content is hidden.</p>
          {can(org, "redact_artifact") ? (
            <button type="button" onClick={redact} disabled={busy}>
              {busy ? "Redacting…" : "Create redacted copy"}
            </button>
          ) : (
            <p className="hint">A lead must create the redacted copy before anyone can read it.</p>
          )}
        </>
      )}
      {view.kind === "unsupported" && (
        <Notice kind="info">This file cannot be redacted automatically because {view.reason}. Its content stays hidden.</Notice>
      )}
      {view.kind === "derived" && (
        <p>This is a generated copy. Open its original from the evidence library to read the redacted preview.</p>
      )}
      {view.kind === "failed" && <Notice kind="error">{view.message}</Notice>}

      {can(org, "download_artifact") && artifact.source !== "derived" && (
        <details className="original" data-testid="original">
          <summary>Original file (restricted)</summary>
          <Notice kind="error">
            The original is unredacted and may hold credentials and client data. It downloads as a file and is
            never shown here. The link works once, for you only, for five minutes, and the download is recorded.
            {artifact.classification === "restricted" && " This artifact is classified restricted."}
          </Notice>
          <label className="check" htmlFor={`${ids}-ack`}>
            <input
              id={`${ids}-ack`}
              type="checkbox"
              checked={acknowledged}
              onChange={(event) => setAcknowledged(event.target.checked)}
            />{" "}
            I need the unredacted original and will handle it under this engagement&apos;s classification.
          </label>
          <button type="button" onClick={download} disabled={!acknowledged}>
            Download original
          </button>
          {downloadNote && <Notice kind="error">{downloadNote}</Notice>}
        </details>
      )}
      {can(org, "revoke_artifact") && artifact.state !== "revoked" && artifact.state !== "rejected" && (
        <RevokeEvidence artifact={artifact} org={org.id} onDone={(next) => setArtifact(next)} />
      )}
      {artifact.state === "revoked" && (
        <Notice kind="info">
          This evidence was revoked. It is no longer shown, downloaded or used, and findings that cite it are flagged.
        </Notice>
      )}
    </div>
  );
}

// Tier 2: revoke evidence (a wrong upload, or the client withdrew consent). Final:
// nothing can view, download or cite it afterwards, and its inventory leaves view.
function RevokeEvidence({ artifact, org, onDone }: { artifact: Artifact; org: string; onDone: (a: Artifact) => void }) {
  const [reason, setReason] = useState("");
  const [sure, setSure] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api(`/v1/artifacts/${artifact.id}/revocation`, org, { method: "POST", body: { reason: reason.trim() } });
      onDone({ ...artifact, state: "revoked" as Artifact["state"] });
    } catch (failure) {
      setMessage(failure instanceof ApiError ? failure.message : "Could not revoke the evidence");
    }
  }
  return (
    <details>
      <summary>Revoke this evidence</summary>
      <form onSubmit={submit}>
        <p>
          Use this for a wrong upload or when the client withdraws consent. It is final: the file and its redacted copies
          are never shown, downloaded or cited again, and findings that cite it are flagged for review.
        </p>
        <label htmlFor="revoke-reason">Reason (kept in the audit log)</label>
        <input id="revoke-reason" required minLength={1} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        <label className="block">
          <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} /> I understand this cannot be undone
        </label>
        <button type="submit" disabled={!sure || !reason.trim()}>
          Revoke evidence
        </button>
        {message && <Notice kind="error">{message}</Notice>}
      </form>
    </details>
  );
}
