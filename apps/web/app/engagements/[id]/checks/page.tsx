"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { type FormEvent, useCallback, useEffect, useId, useState } from "react";

import { ApiError, api } from "../../../lib/api";
import { type Organization, can, useSession } from "../../../lib/session";
import type { EvidenceItem } from "../../../lib/types";
import { Notice, withOrg } from "../../../lib/ui";

// Tier 1: methodology checks. The server decides what is allowed (evidence for an
// assessed outcome, a reason for blocked, inconclusive and not applicable); this page
// asks for those things up front and shows the server's answer when it refuses.
type Check = {
  id: string;
  check_id: string;
  asset_id: string | null;
  service_id: string | null;
  asset: string | null;
  status: string;
  rationale: string | null;
  version: number;
  na_approved_by: string | null;
  title: string;
  category: string;
  objective: string;
  limitations: string;
};
type Observation = { id: string; artifact_id: string; state: string | null; locator: string; parser: string };
type Service = { id: string; protocol: string; port: number; observations: Observation[] };

const OUTCOMES: [string, string][] = [
  ["pending", "Not assessed"],
  ["pass", "Pass"],
  ["fail", "Fail"],
  ["partial", "Partial"],
  ["inconclusive", "Inconclusive"],
  ["blocked", "Blocked"],
  ["not_applicable", "Not applicable"],
];
const LABEL = Object.fromEntries(OUTCOMES);
const NEEDS_REASON = new Set(["blocked", "inconclusive", "not_applicable"]);
const NEEDS_EVIDENCE = new Set(["pass", "fail", "partial", "inconclusive"]);
const REFUSALS: Record<string, string> = {
  rationale_required: "Give a reason of at least 10 characters for this outcome.",
  evidence_required: "Attach evidence first: this outcome must rest on cited evidence.",
  stale_version: "Someone else changed this check. It has been reloaded; try again.",
};

function refusal(failure: unknown): string {
  if (failure instanceof ApiError) return REFUSALS[failure.code ?? ""] ?? failure.message;
  return "The request failed";
}

function EvidenceForm({ check, org, onAdded }: { check: Check; org: Organization; onAdded: () => void }) {
  const [services, setServices] = useState<Service[] | null>(null);
  const [files, setFiles] = useState<EvidenceItem[]>([]);
  const [choice, setChoice] = useState("");
  const [locator, setLocator] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const locatorId = useId();

  useEffect(() => {
    if (check.asset_id) {
      api<{ services: Service[] }>(`/v1/assets/${check.asset_id}`, org.id)
        .then((asset) =>
          setServices(check.service_id ? asset.services.filter((s) => s.id === check.service_id) : asset.services),
        )
        .catch(() => setServices([]));
    } else {
      setServices([]);
    }
  }, [check.asset_id, check.service_id, org.id]);

  const engagement = useParams<{ id: string }>().id;
  useEffect(() => {
    api<EvidenceItem[]>(`/v1/engagements/${engagement}/artifacts?limit=200`, org.id)
      .then((items) => setFiles(items.filter((i) => i.state !== "rejected" && i.state !== "revoked")))
      .catch(() => setFiles([]));
  }, [engagement, org.id]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const [kind, value] = choice.split(":");
    let body: Record<string, string>;
    if (kind === "obs") {
      const observation = services?.flatMap((s) => s.observations).find((o) => o.id === value);
      if (!observation) return;
      body = { artifact_id: observation.artifact_id, observation_id: observation.id, locator: observation.locator };
    } else {
      body = { artifact_id: value, locator: locator.trim() };
    }
    try {
      await api(`/v1/checks/${check.id}/evidence`, org.id, { method: "POST", body });
      setMessage("Evidence attached.");
      setChoice("");
      setLocator("");
      onAdded();
    } catch (failure) {
      setMessage(refusal(failure));
    }
  }

  const observations = services?.flatMap((s) => s.observations.map((o) => ({ service: s, o }))) ?? [];
  return (
    <form onSubmit={submit} aria-label={`Attach evidence to ${check.check_id}`}>
      <fieldset>
        <legend>Attach evidence</legend>
        {observations.map(({ service, o }) => (
          <label key={o.id} className="block">
            <input type="radio" name={`ev-${check.id}`} value={`obs:${o.id}`} checked={choice === `obs:${o.id}`}
              onChange={(e) => setChoice(e.target.value)} />{" "}
            Scan result {service.port}/{service.protocol}: {o.state ?? "state unknown"} ({o.parser})
          </label>
        ))}
        {files.map((f) => (
          <label key={f.id} className="block">
            <input type="radio" name={`ev-${check.id}`} value={`file:${f.id}`} checked={choice === `file:${f.id}`}
              onChange={(e) => setChoice(e.target.value)} />{" "}
            File or note: {f.display_name ?? "(unnamed)"}
          </label>
        ))}
        {choice.startsWith("file:") && (
          <>
            <label htmlFor={locatorId}>Where in it (line, section or page)</label>
            <input id={locatorId} required maxLength={256} value={locator} onChange={(e) => setLocator(e.target.value)} />
          </>
        )}
      </fieldset>
      <button type="submit" disabled={!choice}>
        Attach
      </button>
      {message && <span role="status"> {message}</span>}
    </form>
  );
}

function CheckRow({ check, org, reload }: { check: Check; org: Organization; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState(check.status);
  const [reason, setReason] = useState(check.rationale ?? "");
  const [message, setMessage] = useState<string | null>(null);
  const field = useId();
  const editable = can(org, "manage_checks");

  async function save(event: FormEvent) {
    event.preventDefault();
    try {
      await api(`/v1/checks/${check.id}/status`, org.id, {
        method: "POST",
        body: { status, version: check.version, ...(reason.trim() ? { rationale: reason.trim() } : {}) },
      });
      setMessage("Saved.");
      reload();
    } catch (failure) {
      setMessage(refusal(failure));
      if (failure instanceof ApiError && failure.code === "stale_version") reload();
    }
  }

  async function approve() {
    try {
      await api(`/v1/checks/${check.id}/na-approval`, org.id, { method: "POST", body: { version: check.version } });
      setMessage("Not applicable approved.");
      reload();
    } catch (failure) {
      setMessage(refusal(failure));
    }
  }

  return (
    <li className="check" data-check={check.id} data-status={check.status}>
      <div>
        <strong>{check.title || check.check_id}</strong> <span className="hint">({check.check_id})</span>
        {check.asset_id && (
          <>
            {" "}
            on <Link href={withOrg(`/assets/${check.asset_id}`, org.id)}>{check.asset ?? "asset"}</Link>
          </>
        )}
        {!check.asset_id && " (engagement-wide)"}: <span data-testid="outcome">{LABEL[check.status] ?? check.status}</span>
        {check.status === "not_applicable" && !check.na_approved_by && " — awaiting reviewer approval"}
        {check.rationale && <span className="hint"> — {check.rationale}</span>}
      </div>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Close" : editable ? "Record result" : "Details"}
      </button>
      {check.status === "not_applicable" && !check.na_approved_by && can(org, "approve_not_applicable") && (
        <button type="button" onClick={approve}>
          Approve not applicable
        </button>
      )}
      {open && (
        <div className="check-detail">
          {check.objective && <p>Objective: {check.objective}</p>}
          {check.limitations && <p className="hint">What it cannot show: {check.limitations}</p>}
          {editable && (
            <>
              <form onSubmit={save} aria-label={`Result for ${check.check_id}`}>
                <label htmlFor={`${field}-status`}>Outcome</label>
                <select id={`${field}-status`} value={status} onChange={(e) => setStatus(e.target.value)}>
                  {OUTCOMES.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
                <label htmlFor={`${field}-reason`}>
                  Reason{NEEDS_REASON.has(status) ? " (required)" : " (optional)"}
                </label>
                <textarea id={`${field}-reason`} maxLength={2000} required={NEEDS_REASON.has(status)}
                  minLength={NEEDS_REASON.has(status) ? 10 : undefined} value={reason}
                  onChange={(e) => setReason(e.target.value)} />
                {NEEDS_EVIDENCE.has(status) && (
                  <p className="hint">This outcome needs evidence attached below before it can be saved.</p>
                )}
                <button type="submit">Save result</button>
              </form>
              <EvidenceForm check={check} org={org} onAdded={reload} />
            </>
          )}
          {message && <Notice kind="info">{message}</Notice>}
        </div>
      )}
    </li>
  );
}

export default function ChecksPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [filter, setFilter] = useState("");
  const [checks, setChecks] = useState<Check[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!org) return;
    try {
      const query = filter ? `?status=${filter}&limit=500` : "?limit=500";
      setChecks(await api<Check[]>(`/v1/engagements/${id}/checks${query}`, org.id));
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "Could not load checks");
    }
  }, [id, org, filter]);

  useEffect(() => {
    load();
  }, [load]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;

  async function sync() {
    if (!org) return;
    try {
      const result = await api<{ created: number }>(`/v1/engagements/${id}/checks/sync`, org.id, { method: "POST" });
      setNotice(
        result.created ? `${result.created} new check(s) planned from the methodology.` : "All applicable checks are already planned.",
      );
      await load();
    } catch (failure) {
      setNotice(refusal(failure));
    }
  }

  return (
    <div className="page">
      <h1>Checks</h1>
      <p className="hint">
        Planned from the methodology for in-scope assets only. Only pass and fail count as assessed; nothing is ever
        marked as passed automatically.
      </p>
      {can(org, "manage_checks") && (
        <button type="button" onClick={sync}>
          Plan checks from the methodology
        </button>
      )}
      {notice && <Notice kind="info">{notice}</Notice>}
      <p>
        <label>
          Show{" "}
          <select value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">All outcomes</option>
            {OUTCOMES.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>{" "}
        <Link href={withOrg(`/engagements/${id}/coverage`, org.id)}>Coverage summary</Link>
      </p>
      {!checks ? (
        <p>Loading…</p>
      ) : checks.length === 0 ? (
        <p>No checks yet. Import evidence, then plan checks from the methodology.</p>
      ) : (
        <ul className="plain checks">
          {checks.map((check) => (
            <CheckRow key={`${check.id}:${check.version}`} check={check} org={org} reload={load} />
          ))}
        </ul>
      )}
    </div>
  );
}
