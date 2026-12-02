"use client";

import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError, api, useOrg } from "../../lib/api";
import { Notice } from "../../lib/ui";

type Artifact = {
  id: string;
  sha256: string;
  size_bytes: number;
  media_type: string;
  source: string;
  display_name: string | null;
  state: string;
  received_at: string;
  classification: string;
};
type Preview = { content: string; truncated: boolean; ambiguous: boolean };

/** Source inspection shows metadata and the redacted preview only; never raw bytes inline. */
export default function ArtifactPage() {
  const { id } = useParams<{ id: string }>();
  const org = useOrg(useSearchParams());
  const [artifact, setArtifact] = useState<Artifact | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!org) return;
    (async () => {
      try {
        setArtifact(await api<Artifact>(`/v1/artifacts/${id}`, org));
      } catch (failure) {
        setError(failure instanceof ApiError ? failure.message : "Could not load the artifact");
        return;
      }
      try {
        setPreview(await api<Preview>(`/v1/artifacts/${id}/preview`, org));
      } catch (failure) {
        setNote(
          failure instanceof ApiError && failure.code === "redaction_required"
            ? "No redacted copy yet. Create a redaction before previewing."
            : "Preview unavailable.",
        );
      }
    })();
  }, [id, org]);

  async function download() {
    if (!org) return;
    try {
      const grant = await api<{ url: string }>(`/v1/artifacts/${id}/download-grants`, org, {
        method: "POST",
      });
      window.location.assign(grant.url);
    } catch (failure) {
      setNote(failure instanceof ApiError ? `Download refused: ${failure.message}` : "Download refused");
    }
  }

  if (!org) return <Notice kind="error">Choose an organization (missing ?org=).</Notice>;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!artifact) return <p>Loading…</p>;
  return (
    <div className="page">
      <h1>Source artifact</h1>
      <dl>
        <dt>Name</dt>
        <dd>{artifact.display_name ?? "(unnamed)"}</dd>
        <dt>SHA-256</dt>
        <dd>
          <code data-testid="sha256">{artifact.sha256}</code>
        </dd>
        <dt>Type and size</dt>
        <dd>
          {artifact.media_type}, {artifact.size_bytes} bytes, {artifact.classification}
        </dd>
        <dt>State</dt>
        <dd>{artifact.state}</dd>
        <dt>Received</dt>
        <dd>{artifact.received_at}</dd>
      </dl>
      <h2>Redacted preview</h2>
      {preview ? (
        <>
          {preview.ambiguous && (
            <Notice kind="error">Some values were flagged for review and are hidden.</Notice>
          )}
          <pre data-testid="preview">{preview.content}</pre>
          {preview.truncated && <p>Preview truncated.</p>}
        </>
      ) : (
        <p>{note ?? "Loading preview…"}</p>
      )}
      <button type="button" onClick={download}>
        Download original (single-use link)
      </button>
    </div>
  );
}
