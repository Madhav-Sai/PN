"use client";

/**
 * Tier 2 panels for the finding page: business context, manual validation, editing,
 * adding evidence and marking duplicates. Each posts to the API, shows the server's
 * answer, and reloads the finding so what is shown is always the server's state.
 */

import Link from "next/link";
import { type FormEvent, useEffect, useId, useState } from "react";

import { ApiError, api } from "../../lib/api";
import type { Finding } from "../../lib/types";
import { Notice, When, withOrg } from "../../lib/ui";

type Done = () => Promise<void>;
type Props = { finding: Finding; org: string; onDone: Done };
type Choice = { id: string; display_name: string | null; state: string };

const MESSAGES: Record<string, string> = {
  reason_required: "Give a reason of at least 10 characters.",
  stale_revision: "The finding changed meanwhile; it has been reloaded. Try again.",
  independent_evidence_required:
    "Cite a note or file you collected yourself, added after the finding was drafted, not the scan the claim came from.",
  limitations_required: "Describe the limits of your check in at least 10 characters.",
  evidence_revoked: "That evidence was revoked and cannot be used.",
  already_decided: "This finding is closed.",
  locator_mismatch: "That location is not where the scan result is recorded.",
};

function say(failure: unknown): string {
  if (failure instanceof ApiError) return MESSAGES[failure.code ?? ""] ?? failure.message;
  return "The request failed";
}

function useFiles(engagement: string, org: string): Choice[] {
  const [files, setFiles] = useState<Choice[]>([]);
  useEffect(() => {
    api<Choice[]>(`/v1/engagements/${engagement}/artifacts?limit=200`, org)
      .then((items) => setFiles(items.filter((i) => i.state !== "rejected" && i.state !== "revoked")))
      .catch(() => setFiles([]));
  }, [engagement, org]);
  return files;
}

export function BusinessForm({ finding, org, onDone }: Props) {
  const current = finding.business;
  const [criticality, setCriticality] = useState(current?.criticality ?? "unknown");
  const [exposure, setExposure] = useState(current?.exposure ?? "unknown");
  const [rationale, setRationale] = useState(current?.rationale ?? "");
  const [message, setMessage] = useState<string | null>(null);
  const id = useId();
  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api(`/v1/findings/${finding.id}/business-context`, org, {
        method: "POST",
        body: { criticality, exposure, rationale: rationale.trim() },
      });
      setMessage("Business context saved. CVSS is unchanged.");
      await onDone();
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  return (
    <form onSubmit={submit} aria-label="Business context">
      <h3>Business context</h3>
      <label htmlFor={`${id}-c`}>How critical is the affected system</label>
      <select id={`${id}-c`} value={criticality} onChange={(e) => setCriticality(e.target.value)}>
        <option value="unknown">Unknown</option>
        <option value="low">Low</option>
        <option value="medium">Medium</option>
        <option value="high">High</option>
        <option value="critical">Critical</option>
      </select>
      <label htmlFor={`${id}-e`}>How exposed is it</label>
      <select id={`${id}-e`} value={exposure} onChange={(e) => setExposure(e.target.value)}>
        <option value="unknown">Unknown</option>
        <option value="isolated">Isolated</option>
        <option value="internal">Internal network</option>
        <option value="internet">Reachable from the internet</option>
      </select>
      <label htmlFor={`${id}-r`}>Why (who said so, what you saw)</label>
      <textarea id={`${id}-r`} required minLength={10} maxLength={2000} value={rationale}
        onChange={(e) => setRationale(e.target.value)} />
      <button type="submit">Save business context</button>
      {message && <span role="status"> {message}</span>}
    </form>
  );
}

const METHODS: [string, string][] = [
  ["manual_reproduction", "Reproduced it by hand"],
  ["configuration_review", "Reviewed the configuration"],
  ["authenticated_check", "Authenticated check"],
  ["vendor_confirmation", "Confirmed with the vendor"],
  ["client_confirmation", "Confirmed with the client"],
];

export function Validations({ finding, org, onDone }: Props) {
  const own = finding.evidence.filter((e) => !e.observation_id && e.relation === "supports");
  const [link, setLink] = useState(own[0]?.id ?? "");
  const [method, setMethod] = useState(METHODS[0][0]);
  const [limits, setLimits] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const id = useId();
  const list = finding.validations ?? [];
  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api(`/v1/findings/${finding.id}/validations`, org, {
        method: "POST",
        body: { evidence_link_id: link, method, limitations: limits.trim() },
      });
      setMessage("Validation recorded.");
      setLimits("");
      await onDone();
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  return (
    <section aria-label="Manual validation">
      <h3>Manual validation</h3>
      {finding.origin === "model" && list.length === 0 && (
        <Notice kind="info">
          This finding was suggested by AI. A reviewer cannot confirm it until someone checks it by hand and records
          how below.
        </Notice>
      )}
      {list.length > 0 && (
        <ul data-testid="validations">
          {list.map((v) => (
            <li key={String(v.id)}>
              {METHODS.find(([m]) => m === v.method)?.[1] ?? String(v.method)} on <When value={String(v.created_at)} />.
              Limits: {String(v.limitations)}
            </li>
          ))}
        </ul>
      )}
      {own.length === 0 ? (
        <p className="hint">To record a validation, first add a note or file you collected yourself as supporting evidence.</p>
      ) : (
        <form onSubmit={submit}>
          <label htmlFor={`${id}-l`}>Evidence you collected</label>
          <select id={`${id}-l`} value={link} onChange={(e) => setLink(e.target.value)}>
            {own.map((e) => (
              <option key={e.id} value={e.id}>
                {e.locator}
                {e.note ? ` — ${e.note}` : ""}
              </option>
            ))}
          </select>
          <label htmlFor={`${id}-m`}>How you checked</label>
          <select id={`${id}-m`} value={method} onChange={(e) => setMethod(e.target.value)}>
            {METHODS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <label htmlFor={`${id}-x`}>What your check did not cover</label>
          <textarea id={`${id}-x`} required minLength={10} maxLength={2000} value={limits}
            onChange={(e) => setLimits(e.target.value)} />
          <button type="submit">Record validation</button>
        </form>
      )}
      {message && <Notice kind="info">{message}</Notice>}
    </section>
  );
}

export function EditForm({ finding, org, onDone }: Props) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState(finding.title);
  const [summary, setSummary] = useState(finding.summary);
  const [cwe, setCwe] = useState(finding.cwe ?? "");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const id = useId();
  async function submit(event: FormEvent) {
    event.preventDefault();
    const changes: Record<string, string> = {};
    if (title.trim() !== finding.title) changes.title = title.trim();
    if (summary.trim() !== finding.summary) changes.summary = summary.trim();
    if (cwe.trim() && cwe.trim().toUpperCase() !== (finding.cwe ?? "")) changes.cwe = cwe.trim().toUpperCase();
    if (Object.keys(changes).length === 0) {
      setMessage("Nothing changed.");
      return;
    }
    try {
      await api(`/v1/findings/${finding.id}/edit`, org, {
        method: "POST",
        body: { ...changes, reason: reason.trim(), revision: finding.revision },
      });
      setMessage(finding.status === "confirmed" ? "Saved. The finding goes back to review." : "Saved.");
      setOpen(false);
      setReason("");
      await onDone();
    } catch (failure) {
      setMessage(say(failure));
      if (failure instanceof ApiError && failure.code === "stale_revision") await onDone();
    }
  }
  return (
    <section aria-label="Edit finding">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Cancel editing" : "Edit finding"}
      </button>
      {open && (
        <form onSubmit={submit}>
          <label htmlFor={`${id}-t`}>Title</label>
          <input id={`${id}-t`} required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
          <label htmlFor={`${id}-s`}>Summary</label>
          <textarea id={`${id}-s`} required maxLength={4000} rows={5} value={summary}
            onChange={(e) => setSummary(e.target.value)} />
          <label htmlFor={`${id}-c`}>CWE</label>
          <input id={`${id}-c`} pattern="[Cc][Ww][Ee]-[0-9]{1,5}" value={cwe} onChange={(e) => setCwe(e.target.value)} />
          <label htmlFor={`${id}-r`}>Why this change (kept in the history)</label>
          <input id={`${id}-r`} required minLength={10} maxLength={500} value={reason}
            onChange={(e) => setReason(e.target.value)} />
          {finding.status === "confirmed" && <p className="hint">A confirmed finding goes back to review when edited.</p>}
          <button type="submit">Save changes</button>
        </form>
      )}
      {message && <Notice kind="info">{message}</Notice>}
    </section>
  );
}

export function AddEvidence({ finding, org, onDone }: Props) {
  const files = useFiles(finding.engagement_id, org);
  const [artifact, setArtifact] = useState("");
  const [locator, setLocator] = useState("");
  const [relation, setRelation] = useState("supports");
  const [note, setNote] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const id = useId();
  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api(`/v1/findings/${finding.id}/evidence`, org, {
        method: "POST",
        body: { artifact_id: artifact, locator: locator.trim(), relation, revision: finding.revision,
          ...(note.trim() ? { note: note.trim() } : {}) },
      });
      setMessage(finding.status === "confirmed" ? "Evidence added. The finding goes back to review." : "Evidence added.");
      setArtifact("");
      setLocator("");
      setNote("");
      await onDone();
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  return (
    <form onSubmit={submit} aria-label="Add evidence">
      <h3>Add evidence</h3>
      <label htmlFor={`${id}-a`}>File or note</label>
      <select id={`${id}-a`} required value={artifact} onChange={(e) => setArtifact(e.target.value)}>
        <option value="">Choose…</option>
        {files.map((f) => (
          <option key={f.id} value={f.id}>
            {f.display_name ?? "(unnamed)"}
          </option>
        ))}
      </select>
      <label htmlFor={`${id}-l`}>Where in it (line, section or page)</label>
      <input id={`${id}-l`} required maxLength={256} value={locator} onChange={(e) => setLocator(e.target.value)} />
      <label htmlFor={`${id}-r`}>It</label>
      <select id={`${id}-r`} value={relation} onChange={(e) => setRelation(e.target.value)}>
        <option value="supports">supports the finding</option>
        <option value="contradicts">contradicts it</option>
        <option value="context">is context only</option>
      </select>
      <label htmlFor={`${id}-n`}>Note (optional)</label>
      <input id={`${id}-n`} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
      <button type="submit">Add evidence</button>
      {message && <span role="status"> {message}</span>}
    </form>
  );
}

export function Duplicates({ finding, org, onDone }: Props) {
  const [suggestions, setSuggestions] = useState<{ finding_id: string; score: number; reasons: string[] }[] | null>(null);
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const id = useId();
  useEffect(() => {
    api<{ finding_id: string; score: number; reasons: string[] }[]>(`/v1/findings/${finding.id}/duplicate-suggestions`, org)
      .then(setSuggestions)
      .catch(() => setSuggestions([]));
  }, [finding.id, org]);
  if (!suggestions || suggestions.length === 0) return null;
  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api(`/v1/findings/${finding.id}/merge`, org, {
        method: "POST",
        body: { target_id: target, reason: reason.trim(), revision: finding.revision },
      });
      setMessage("Marked as a duplicate. Its history is kept.");
      await onDone();
    } catch (failure) {
      setMessage(say(failure));
    }
  }
  return (
    <section aria-label="Possible duplicates">
      <h3>Possible duplicates</h3>
      <ul>
        {suggestions.map((s) => (
          <li key={s.finding_id}>
            <Link href={withOrg(`/findings/${s.finding_id}`, org)}>another finding</Link> — {s.reasons.join(", ")}
          </li>
        ))}
      </ul>
      <form onSubmit={submit}>
        <label htmlFor={`${id}-t`}>This finding duplicates</label>
        <select id={`${id}-t`} required value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="">Choose…</option>
          {suggestions.map((s, n) => (
            <option key={s.finding_id} value={s.finding_id}>
              Suggestion {n + 1}
            </option>
          ))}
        </select>
        <label htmlFor={`${id}-r`}>Why</label>
        <input id={`${id}-r`} required minLength={10} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        <button type="submit">Mark as duplicate</button>
      </form>
      {message && <Notice kind="info">{message}</Notice>}
    </section>
  );
}
