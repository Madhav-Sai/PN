"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import {
  type FormEvent,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";

import { ApiError, api, uploadArtifact } from "../../../lib/api";
import { can, useSession } from "../../../lib/session";
import type { Artifact, EvidenceItem } from "../../../lib/types";
import { Notice, When, size, withOrg } from "../../../lib/ui";

const PAGE = 100;
/** The server's allowed types (packages/domain/uploads.py); it re-checks the bytes. */
const MEDIA_TYPES = [
  ["text/plain", "Text"],
  ["text/csv", "CSV"],
  ["application/xml", "XML (for example Nmap output)"],
  ["application/json", "JSON"],
  ["application/zip", "ZIP archive"],
  ["image/png", "PNG image"],
  ["image/jpeg", "JPEG image"],
] as const;
const CLASSIFICATIONS = [
  "confidential",
  "restricted",
  "internal",
  "public",
] as const;
const REFUSALS: Record<string, string> = {
  unsupported_media_type: "This file type is not accepted.",
  content_does_not_match_type:
    "The file's content does not match the type you chose.",
  payload_too_large: "The file is larger than the upload limit.",
  empty_payload: "The file is empty.",
  invalid_utf8_text: "The text is not valid UTF-8.",
  xml_entity_declaration: "XML with entity declarations is refused.",
  invalid_json: "The JSON does not parse.",
  content_encoding_not_allowed: "Compressed uploads are refused.",
};

function refusal(failure: unknown, fallback: string): string {
  if (!(failure instanceof ApiError)) return fallback;
  if (failure.code && REFUSALS[failure.code]) return REFUSALS[failure.code];
  if (failure.status === 409) return `Refused: ${failure.message}`;
  return failure.message;
}

/** In words first: whether a redacted copy exists and whether anything needs a look. */
function RedactionCell({ item }: { item: EvidenceItem }) {
  const redaction = item.redaction;
  if (!redaction) {
    return <span data-redaction="none">No redacted copy: content hidden</span>;
  }
  if (redaction.ambiguous || redaction.flagged > 0) {
    return (
      <span data-redaction="flagged">
        Redacted copy; {redaction.flagged} value
        {redaction.flagged === 1 ? "" : "s"} flagged for review
      </span>
    );
  }
  return (
    <span data-redaction="ready">
      Redacted copy ({redaction.masked} masked)
    </span>
  );
}

function UploadForm({
  engagement,
  org,
  onAdded,
}: {
  engagement: string;
  org: string;
  onAdded: (item: Artifact) => void;
}) {
  const ids = useId();
  const [file, setFile] = useState<File | null>(null);
  const [mediaType, setMediaType] = useState("");
  const [classification, setClassification] = useState("confidential");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{
    kind: "error" | "info";
    text: string;
  } | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file || !mediaType) return;
    setBusy(true);
    setMessage(null);
    try {
      const added = await uploadArtifact<Artifact>(engagement, org, file, {
        mediaType,
        name: file.name,
        classification,
      });
      onAdded(added);
      setMessage({
        kind: "info",
        text: `Uploaded ${added.display_name ?? "file"}. Create a redacted copy to view it.`,
      });
      setFile(null);
      setMediaType("");
      (event.target as HTMLFormElement).reset();
    } catch (failure) {
      setMessage({ kind: "error", text: refusal(failure, "Upload failed") });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} aria-labelledby={`${ids}-h`}>
      <fieldset>
        <legend id={`${ids}-h`}>Upload evidence</legend>
        <div className="field">
          <label htmlFor={`${ids}-file`}>File</label>
          <input
            id={`${ids}-file`}
            type="file"
            onChange={(event) => {
              const chosen = event.target.files?.[0] ?? null;
              setFile(chosen);
              const known = MEDIA_TYPES.find(([type]) => type === chosen?.type);
              setMediaType(known ? known[0] : "");
            }}
          />
        </div>
        <div className="field">
          <label htmlFor={`${ids}-type`}>File type</label>
          <select
            id={`${ids}-type`}
            value={mediaType}
            onChange={(event) => setMediaType(event.target.value)}
          >
            <option value="">Choose…</option>
            {MEDIA_TYPES.map(([type, label]) => (
              <option key={type} value={type}>
                {label}
              </option>
            ))}
          </select>
          <span className="hint">
            The server checks the content against this type.
          </span>
        </div>
        <div className="field">
          <label htmlFor={`${ids}-class`}>Classification</label>
          <select
            id={`${ids}-class`}
            value={classification}
            onChange={(event) => setClassification(event.target.value)}
          >
            {CLASSIFICATIONS.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </div>
        <button type="submit" disabled={busy || !file || !mediaType}>
          {busy ? "Uploading…" : "Upload"}
        </button>
        {message && <Notice kind={message.kind}>{message.text}</Notice>}
      </fieldset>
    </form>
  );
}

function NoteForm({
  engagement,
  org,
  onAdded,
}: {
  engagement: string;
  org: string;
  onAdded: (item: Artifact) => void;
}) {
  const ids = useId();
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{
    kind: "error" | "info";
    text: string;
  } | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    setMessage(null);
    try {
      const added = await api<Artifact>(
        `/v1/engagements/${engagement}/notes`,
        org,
        {
          method: "POST",
          body: { title: title.trim() || null, text },
        },
      );
      onAdded(added);
      setMessage({ kind: "info", text: "Note saved as evidence." });
      setTitle("");
      setText("");
    } catch (failure) {
      setMessage({
        kind: "error",
        text: refusal(failure, "Could not save the note"),
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} aria-labelledby={`${ids}-h`}>
      <fieldset>
        <legend id={`${ids}-h`}>Analyst note</legend>
        <div className="field">
          <label htmlFor={`${ids}-title`}>Title (optional)</label>
          <input
            id={`${ids}-title`}
            value={title}
            maxLength={255}
            onChange={(event) => setTitle(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor={`${ids}-text`}>Note</label>
          <textarea
            id={`${ids}-text`}
            rows={5}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <span className="hint">
            Stored exactly as written. Do not paste secrets; they are redacted
            only in copies.
          </span>
        </div>
        <button type="submit" disabled={busy || !text.trim()}>
          {busy ? "Saving…" : "Save note"}
        </button>
        {message && <Notice kind={message.kind}>{message.text}</Notice>}
      </fieldset>
    </form>
  );
}

// P-09: say plainly why evidence was not imported, so an analyst can act on it.
function importOutcome(last: {
  adapter: string;
  outcome: string;
  detail: string | null;
}): string {
  const why = last.detail ? `: ${last.detail}` : "";
  switch (last.outcome) {
    case "unsupported":
      return `Not imported by ${last.adapter}, which does not support this file${why}. Try the adapter for the tool that made it.`;
    case "incomplete":
      return `Imported by ${last.adapter}, but the scan did not record a clean finish${why}.`;
    case "queued":
      return `Importing in the background with ${last.adapter}…`;
    case "interrupted":
      return (
        last.detail ?? "The background import did not finish. Import it again."
      );
    case "timeout":
    case "failed":
      return `Import by ${last.adapter} failed for now${why}. It can be retried.`;
    default:
      return `Last import by ${last.adapter}: ${last.outcome.replace("_", " ")}${why}.`;
  }
}

type Adapter = {
  name: string;
  media_types: string[];
  verified_against: string;
  notes: string;
  tested_versions: string[];
};
type ImportResult = {
  state: string;
  adapter: string;
  assets: number;
  observations: number;
  reason: string | null;
  complete: boolean;
};

const ADAPTER_LABELS: Record<string, string> = {
  nmap_xml: "Nmap XML",
  nessus_v2: "Nessus (.nessus)",
  greenbone_xml: "Greenbone / OpenVAS XML",
  burp_xml: "Burp Suite issues (XML)",
  scanrunner: "ScanRunner results (zip)",
  synthetic_network_v1: "Synthetic network JSON (testing)",
};

function importSummary(result: ImportResult): string {
  if (result.state === "accepted") {
    return `Imported: ${result.assets} assets and ${result.observations} observations${result.complete ? "" : " (the scan did not record a clean finish)"}.`;
  }
  if (result.state === "quarantined") {
    return `Not imported. ${result.reason ?? ""} It stays in quarantine, so you can try another importer.`;
  }
  return `Rejected: ${result.reason ?? "the file could not be read"}. Upload a correct export.`;
}

// Tier 1: turn an uploaded scan into inventory. Only importers that accept the file's
// type are offered; the server decides and records everything.
// Files above this size are imported in the background (the request returns at once).
const BACKGROUND_BYTES = 2 * 1024 * 1024;
const POLL_MS = 3000;
const POLLS = 600; // 30 minutes, the server's limit before it calls an import interrupted.
type LatestImport = {
  state: string;
  last_import: {
    adapter: string;
    outcome: string;
    detail: string | null;
  } | null;
};

function ImportControl({
  item,
  adapters,
  org,
  onDone,
}: {
  item: EvidenceItem;
  adapters: Adapter[];
  org: string;
  onDone: (state: string, message: string) => void;
}) {
  const choices = adapters.filter((a) =>
    a.media_types.includes(item.media_type),
  );
  const [adapter, setAdapter] = useState(choices[0]?.name ?? "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const field = useId();
  // Polling stops when the row or page goes away (review 2026-12-06).
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  if (choices.length === 0)
    return <span className="hint">No importer accepts this file type.</span>;
  async function run() {
    setBusy(true);
    setMessage(null);
    try {
      if (item.size_bytes > BACKGROUND_BYTES) {
        // Large files are parsed after the request returns; follow the outcome here.
        await api(`/v1/artifacts/${item.id}/imports/background`, org, {
          method: "POST",
          body: { adapter },
        });
        setMessage(
          "Importing in the background. You can leave this page; the result stays on this file.",
        );
        for (let attempt = 0; attempt < POLLS; attempt++) {
          await new Promise((resolve) => setTimeout(resolve, POLL_MS));
          if (!mounted.current) return;
          const latest = await api<LatestImport>(
            `/v1/artifacts/${item.id}/imports/latest`,
            org,
          );
          const last = latest.last_import;
          if (last && last.outcome !== "queued") {
            const text =
              last.outcome === "completed"
                ? `Imported by ${last.adapter}.`
                : importOutcome(last);
            setMessage(text);
            onDone(latest.state, text);
            return;
          }
        }
        setMessage(
          "Still not finished after 30 minutes. Reload the page later to see the result; if it shows as interrupted, import it again.",
        );
        return;
      }
      const result = await api<ImportResult>(
        `/v1/artifacts/${item.id}/imports`,
        org,
        {
          method: "POST",
          body: { adapter },
        },
      );
      setMessage(importSummary(result));
      onDone(result.state, importSummary(result));
    } catch (failure) {
      if (!mounted.current) return;
      setMessage(
        failure instanceof ApiError ? failure.message : "The import failed",
      );
    } finally {
      if (mounted.current) setBusy(false);
    }
  }
  return (
    <span className="import-control">
      <label htmlFor={field}>Importer</label>{" "}
      <select
        id={field}
        value={adapter}
        onChange={(e) => setAdapter(e.target.value)}
      >
        {choices.map((a) => (
          <option key={a.name} value={a.name}>
            {ADAPTER_LABELS[a.name] ?? a.name}
          </option>
        ))}
      </select>{" "}
      <button type="button" disabled={busy || !adapter} onClick={run}>
        {busy ? "Importing…" : "Import"}
      </button>
      {message && (
        <span role="status" data-testid="import-result">
          {" "}
          {message}
        </span>
      )}
    </span>
  );
}

export default function EvidencePage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [items, setItems] = useState<EvidenceItem[] | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [adapters, setAdapters] = useState<Adapter[]>([]);
  // The last import result per file, kept when the row stops offering an import.
  const [imported, setImported] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!org || !can(org, "import_artifact")) return;
    api<Adapter[]>("/v1/import-adapters", org.id)
      .then(setAdapters)
      .catch(() => setAdapters([]));
  }, [org]);

  const load = useCallback(
    async (offset: number) => {
      if (!org) return;
      try {
        const page = await api<EvidenceItem[]>(
          `/v1/engagements/${id}/artifacts?limit=${PAGE}&offset=${offset}`,
          org.id,
        );
        setItems((current) =>
          offset === 0 ? page : [...(current ?? []), ...page],
        );
        setMore(page.length === PAGE);
      } catch (failure) {
        setError(
          failure instanceof ApiError
            ? failure.message
            : "Could not load evidence",
        );
      }
    },
    [id, org],
  );

  useEffect(() => {
    load(0);
  }, [load]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!items) return <p>Loading…</p>;
  const added = (artifact: Artifact) =>
    setItems((current) => [
      { ...artifact, redaction: null },
      ...(current ?? []).filter((i) => i.id !== artifact.id),
    ]);
  return (
    <div className="page">
      <h1>Evidence</h1>
      <p className="hint">
        Content is shown only as a redacted copy. Originals stay restricted and
        are never displayed here.
      </p>
      {items.length === 0 ? (
        <p>No evidence yet.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Type and size</th>
                <th scope="col">Classification</th>
                <th scope="col">Received</th>
                <th scope="col">Redacted copy</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id} data-artifact={item.id}>
                  <td>
                    <Link href={withOrg(`/artifacts/${item.id}`, org.id)}>
                      {item.display_name ?? "(unnamed)"}
                    </Link>
                    {item.state !== "accepted" && (
                      <span className="hint">
                        {" "}
                        ({item.state.replace("_", " ")})
                      </span>
                    )}
                    {item.last_import &&
                      item.last_import.outcome !== "completed" && (
                        <span className="hint" data-testid="import-outcome">
                          {" "}
                          {importOutcome(item.last_import)}
                        </span>
                      )}
                    {item.state === "quarantined" &&
                      can(org, "import_artifact") &&
                      item.source !== "manual" && (
                        <div>
                          <ImportControl
                            item={item}
                            adapters={adapters}
                            org={org.id}
                            onDone={(state, message) => {
                              setImported((current) => ({
                                ...current,
                                [item.id]: message,
                              }));
                              setItems((current) =>
                                (current ?? []).map((i) =>
                                  i.id === item.id
                                    ? {
                                        ...i,
                                        state: state as EvidenceItem["state"],
                                      }
                                    : i,
                                ),
                              );
                            }}
                          />
                        </div>
                      )}
                    {imported[item.id] && item.state !== "quarantined" && (
                      <div role="status" data-testid="import-result">
                        {imported[item.id]}
                      </div>
                    )}
                  </td>
                  <td>
                    {item.media_type}, {size(item.size_bytes)}
                  </td>
                  <td data-classification={item.classification}>
                    {item.classification}
                  </td>
                  <td>
                    <When value={item.received_at} />
                  </td>
                  <td>
                    <RedactionCell item={item} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {more && (
        <button type="button" onClick={() => load(items.length)}>
          Show more
        </button>
      )}
      {can(org, "upload_artifact") && (
        <>
          <h2>Add evidence</h2>
          <UploadForm engagement={id} org={org.id} onAdded={added} />
          <NoteForm engagement={id} org={org.id} onAdded={added} />
        </>
      )}
    </div>
  );
}
