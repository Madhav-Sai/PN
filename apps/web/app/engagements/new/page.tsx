"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { ApiError, UUID, api } from "../../lib/api";
import { useSession } from "../../lib/session";
import type { Engagement } from "../../lib/types";
import { Notice, withOrg } from "../../lib/ui";

const ACTIVITIES = [
  ["evidence_import", "Import evidence the team collected"],
  ["fixture_import", "Import synthetic fixtures"],
  ["local_analysis", "Analyse imported evidence locally"],
  ["draft_report", "Draft the report"],
] as const;

function lines(value: string): string[] {
  return value
    .split(/[\n,]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function localInput(date: Date): string {
  const shifted = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return shifted.toISOString().slice(0, 16);
}

export default function NewEngagement() {
  const session = useSession();
  const router = useRouter();
  const org = session.state === "ready" ? session.current : null;
  // One key per wizard visit: a double submit or retry returns the same record.
  const [key] = useState(() => crypto.randomUUID());
  const [engagement, setEngagement] = useState<Engagement | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // ?engagement= drafts a new scope revision for an existing engagement (step 2 only).
  const existing = useSearchParams().get("engagement");
  useEffect(() => {
    if (!org || !existing || !UUID.test(existing)) return;
    api<Engagement>(`/v1/engagements/${existing}`, org.id)
      .then(setEngagement)
      .catch((failure) => setError(failure instanceof ApiError ? failure.message : "Could not load the engagement"));
  }, [org, existing]);
  const now = new Date();
  const [form, setForm] = useState({
    name: "",
    targets: "",
    exclusions: "",
    authorization_reference: "",
    client_authorizer: "",
    authorization_signed_at: localInput(now),
    emergency_contact: "",
    starts_at: localInput(now),
    expires_at: localInput(new Date(now.getTime() + 14 * 86_400_000)),
    activities: ["evidence_import", "local_analysis"] as string[],
    classification: "confidential",
    ai_processing: "local_only",
    retention_days: 90,
  });

  if (!org) return null;
  const set = (field: keyof typeof form) => (event: { target: { value: string } }) =>
    setForm({ ...form, [field]: event.target.value });

  async function run(step: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await step();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "Request failed");
    } finally {
      setBusy(false);
    }
  }

  function createDraft(event: FormEvent) {
    event.preventDefault();
    if (!org) return;
    void run(async () => {
      setEngagement(
        await api<Engagement>("/v1/engagements", org.id, {
          method: "POST",
          body: { name: form.name },
          idempotencyKey: `engagement-${key}`,
        }),
      );
    });
  }

  function saveScope(event: FormEvent) {
    event.preventDefault();
    if (!org || !engagement) return;
    void run(async () => {
      await api(`/v1/engagements/${engagement.id}/scope-revisions`, org.id, {
        method: "POST",
        body: {
          authorization_reference: form.authorization_reference,
          client_authorizer: form.client_authorizer,
          authorization_signed_at: new Date(form.authorization_signed_at).toISOString(),
          emergency_contact: form.emergency_contact,
          starts_at: new Date(form.starts_at).toISOString(),
          expires_at: new Date(form.expires_at).toISOString(),
          targets: lines(form.targets),
          exclusions: lines(form.exclusions),
          allowed_activities: form.activities,
          classification: form.classification,
          ai_processing: form.ai_processing,
          retention_days: Number(form.retention_days),
        },
        idempotencyKey: `scope-${key}`,
      });
      // Saving never activates: approval happens on the engagement page, on purpose.
      router.push(withOrg(`/engagements/${engagement.id}`, org.id));
    });
  }

  return (
    <div className="page">
      <h1>{existing ? "New scope revision" : "New engagement"}</h1>
      <ol className="steps" aria-label="Steps">
        <li aria-current={engagement ? undefined : "step"}>Name the engagement</li>
        <li aria-current={engagement ? "step" : undefined}>Draft the rules of engagement</li>
        <li>Review and approve separately</li>
      </ol>
      {error && <Notice kind="error">{error}</Notice>}
      {!engagement ? (
        <form onSubmit={createDraft}>
          <div className="field">
            <label htmlFor="name">Engagement name</label>
            <input id="name" required maxLength={255} value={form.name} onChange={set("name")} />
          </div>
          <button type="submit" disabled={busy}>
            Create draft
          </button>
        </form>
      ) : (
        <form onSubmit={saveScope}>
          <Notice kind="info">
            Draft &ldquo;{engagement.name}&rdquo; created. Saving this scope keeps it a draft: nothing is authorized until a
            lead approves it on the next page.
          </Notice>
          <fieldset>
            <legend>Targets</legend>
            <div className="field">
              <label htmlFor="targets">In scope (one per line: IP, CIDR, hostname or URL)</label>
              <textarea id="targets" required rows={4} value={form.targets} onChange={set("targets")} />
            </div>
            <div className="field">
              <label htmlFor="exclusions">Exclusions (one per line)</label>
              <textarea id="exclusions" rows={3} value={form.exclusions} onChange={set("exclusions")} />
            </div>
          </fieldset>
          <fieldset>
            <legend>Authorization</legend>
            <div className="field">
              <label htmlFor="authorization_reference">Authorization reference (contract or letter ID)</label>
              <input id="authorization_reference" required maxLength={500} value={form.authorization_reference} onChange={set("authorization_reference")} />
            </div>
            <div className="field">
              <label htmlFor="client_authorizer">Signed by (client name and role)</label>
              <input id="client_authorizer" required maxLength={500} value={form.client_authorizer} onChange={set("client_authorizer")} />
            </div>
            <div className="field">
              <label htmlFor="authorization_signed_at">Signed on (your local time)</label>
              <input id="authorization_signed_at" type="datetime-local" required value={form.authorization_signed_at} onChange={set("authorization_signed_at")} />
            </div>
            <div className="field">
              <label htmlFor="emergency_contact">Emergency contact</label>
              <input id="emergency_contact" required maxLength={500} value={form.emergency_contact} onChange={set("emergency_contact")} />
            </div>
            <div className="field">
              <label htmlFor="starts_at">Window starts (your local time)</label>
              <input id="starts_at" type="datetime-local" required value={form.starts_at} onChange={set("starts_at")} />
            </div>
            <div className="field">
              <label htmlFor="expires_at">Window ends (your local time)</label>
              <input id="expires_at" type="datetime-local" required value={form.expires_at} onChange={set("expires_at")} />
            </div>
          </fieldset>
          <fieldset>
            <legend>Allowed activities</legend>
            {ACTIVITIES.map(([value, label]) => (
              <label key={value} className="check">
                <input
                  type="checkbox"
                  checked={form.activities.includes(value)}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      activities: event.target.checked
                        ? [...form.activities, value]
                        : form.activities.filter((item) => item !== value),
                    })
                  }
                />{" "}
                {label}
              </label>
            ))}
            <p className="hint">Evidence review only: the product never scans or touches target networks.</p>
          </fieldset>
          <fieldset>
            <legend>Data policy</legend>
            <div className="field">
              <label htmlFor="classification">Classification</label>
              <select id="classification" value={form.classification} onChange={set("classification")}>
                <option value="internal">Internal</option>
                <option value="confidential">Confidential</option>
                <option value="restricted">Restricted</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="ai_processing">AI processing the client allows</label>
              <select id="ai_processing" value={form.ai_processing} onChange={set("ai_processing")}>
                <option value="local_only">Local model on our own hardware only</option>
                <option value="none">None: no AI on this client&apos;s data</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="retention_days">Retention (days)</label>
              <input id="retention_days" type="number" min={1} max={3650} required value={form.retention_days} onChange={set("retention_days")} />
            </div>
          </fieldset>
          <button type="submit" disabled={busy || form.activities.length === 0}>
            Save scope draft
          </button>
        </form>
      )}
    </div>
  );
}
