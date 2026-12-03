"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { type FormEvent, useCallback, useEffect, useId, useState } from "react";

import { ApiError, api } from "../../lib/api";
import { METRICS, type MetricValues, buildVector, describe, parseVector } from "../../lib/cvss";
import { can, useSession } from "../../lib/session";
import type { Finding, Revision } from "../../lib/types";
import { Notice, Status, When, withOrg } from "../../lib/ui";

const CLOSED = new Set(["duplicate", "rejected"]);
const DECIDED = new Set(["confirmed", "rejected", "duplicate"]);
const RELATIONS: Record<string, string> = {
  supports: "Supports",
  contradicts: "Contradicts",
  context: "Context",
};
const REFUSALS: Record<string, string> = {
  stale_revision: "Someone changed this finding after you loaded it. The current version is shown; check it and try again.",
  already_decided: "This finding has already been decided.",
  author_cannot_review: "You drafted this finding, so someone else must review it.",
  confirmation_requirements_unmet:
    "It cannot be confirmed yet: confirmation needs supporting evidence, and an advisory match needs more than a version.",
  reason_required: "Give a reason of at least 10 characters.",
  rationale_required: "Give a rationale of at least 10 characters.",
  unscorable_vector: "That is not a complete CVSS 3.1 base vector.",
  finding_closed: "A rejected or duplicate finding is not scored.",
  finding_unavailable: "This finding is not available.",
};

function refusal(failure: unknown): string {
  if (!(failure instanceof ApiError)) return "The request failed; nothing is assumed changed.";
  if (failure.code && REFUSALS[failure.code]) return REFUSALS[failure.code];
  if (failure.status === 403) return "Your role cannot do this.";
  return failure.message;
}

/** The score, the metric values in words, and why it was scored that way. */
function Severity({ finding }: { finding: Finding }) {
  const metrics = parseVector(finding.cvss_vector);
  if (!finding.cvss_vector || !metrics) {
    return (
      <p data-testid="unscored">
        Not scored. A score is set only when there is enough context; it is never guessed.
      </p>
    );
  }
  return (
    <>
      <p data-testid="score">
        <strong>
          {String(finding.cvss_score)} ({finding.cvss_severity})
        </strong>{" "}
        CVSS 3.1 base score, computed by the server
        {finding.cvss_calculator ? ` (calculator ${finding.cvss_calculator})` : ""}.
      </p>
      <dl className="rules" data-testid="metrics">
        {METRICS.map((metric) => (
          <div key={metric.key} className="metric">
            <dt>{metric.name}</dt>
            <dd>{describe(metric.key, metrics[metric.key])}</dd>
          </div>
        ))}
      </dl>
      <p>
        <strong>Rationale:</strong>{" "}
        <span data-testid="rationale">
          {finding.cvss_rationale ?? "None recorded (scored before a rationale was required)."}
        </span>
      </p>
      <p className="hint">
        Vector <code>{finding.cvss_vector}</code>
      </p>
    </>
  );
}

type Flash = { kind: "error" | "info"; text: string; source: "score" | "review" };
type Saved = (flash: Flash) => Promise<void>;

function ScoreForm({ finding, org, onSaved }: { finding: Finding; org: string; onSaved: Saved }) {
  const ids = useId();
  const [values, setValues] = useState<MetricValues>(() => parseVector(finding.cvss_vector) ?? {});
  const [rationale, setRationale] = useState("");
  const [busy, setBusy] = useState(false);
  const vector = buildVector(values);
  const explained = rationale.trim().length >= 10;

  async function send(next: string | null) {
    setBusy(true);
    let flash: Flash;
    try {
      await api(`/v1/findings/${finding.id}/cvss`, org, {
        method: "POST",
        body: { vector: next, rationale: rationale.trim(), revision: finding.revision },
      });
      setRationale("");
      flash = { kind: "info", text: next ? "Score saved." : "Score cleared.", source: "score" };
    } catch (failure) {
      flash = { kind: "error", text: refusal(failure), source: "score" };
    }
    setBusy(false);
    await onSaved(flash);
  }

  return (
    <form
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        if (vector && explained) void send(vector);
      }}
    >
      <fieldset>
        <legend>Set the CVSS 3.1 base metrics</legend>
        <p className="hint">Choose every metric. The server computes the score from them.</p>
        <div className="metric-grid">
          {METRICS.map((metric) => (
            <div className="field" key={metric.key}>
              <label htmlFor={`${ids}-${metric.key}`}>{metric.name}</label>
              <select
                id={`${ids}-${metric.key}`}
                value={values[metric.key] ?? ""}
                onChange={(event) => setValues({ ...values, [metric.key]: event.target.value })}
              >
                <option value="">Choose…</option>
                {Object.entries(metric.values).map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
          ))}
        </div>
        <div className="field">
          <label htmlFor={`${ids}-why`}>Rationale (why these values; kept with the score)</label>
          <textarea
            id={`${ids}-why`}
            rows={3}
            maxLength={2000}
            value={rationale}
            onChange={(event) => setRationale(event.target.value)}
          />
        </div>
        <div className="actions">
          <button type="submit" disabled={busy || !vector || !explained}>
            Save score
          </button>
          {finding.cvss_vector && (
            <button type="button" disabled={busy || !explained} onClick={() => void send(null)}>
              Clear score
            </button>
          )}
        </div>
      </fieldset>
    </form>
  );
}

function ReviewForm({ finding, org, onSaved }: { finding: Finding; org: string; onSaved: Saved }) {
  const ids = useId();
  const [decision, setDecision] = useState<"confirm" | "reject" | "needs_evidence">("confirm");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    let flash: Flash;
    try {
      await api(`/v1/findings/${finding.id}/review`, org, {
        method: "POST",
        body: { decision, reason: reason.trim(), revision: finding.revision },
      });
      setReason("");
      flash = { kind: "info", text: "Decision recorded.", source: "review" };
    } catch (failure) {
      flash = { kind: "error", text: refusal(failure), source: "review" };
    }
    setBusy(false);
    await onSaved(flash);
  }

  return (
    <form onSubmit={submit}>
      <fieldset>
        <legend>Reviewer decision</legend>
        <div className="field">
          <label htmlFor={`${ids}-decision`}>Decision</label>
          <select
            id={`${ids}-decision`}
            value={decision}
            onChange={(event) => setDecision(event.target.value as typeof decision)}
          >
            <option value="confirm">Confirm</option>
            <option value="needs_evidence">Needs evidence</option>
            <option value="reject">Reject</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${ids}-reason`}>Reason</label>
          <textarea
            id={`${ids}-reason`}
            rows={3}
            maxLength={2000}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </div>
        <button type="submit" disabled={busy || reason.trim().length < 10}>
          Record decision
        </button>
      </fieldset>
    </form>
  );
}

/** What changed in a revision, beyond its status: a review reason or a score change. */
function change(entry: Revision, previous: Revision | undefined): string {
  const now = entry.snapshot.finding;
  const before = previous?.snapshot.finding;
  const parts: string[] = [];
  if (now.review_reason && now.review_reason !== before?.review_reason) parts.push(now.review_reason);
  if (previous && now.cvss_vector !== before?.cvss_vector) {
    parts.push(
      now.cvss_vector
        ? `scored ${String(now.cvss_score)}: ${now.cvss_rationale ?? "no rationale"}`
        : `score cleared${now.cvss_rationale ? `: ${now.cvss_rationale}` : ""}`,
    );
  }
  return parts.join("; ");
}

export default function FindingPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [finding, setFinding] = useState<Finding | null>(null);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<Flash | null>(null);

  const load = useCallback(async () => {
    if (!org) return;
    try {
      const [current, history] = await Promise.all([
        api<Finding>(`/v1/findings/${id}`, org.id),
        api<Revision[]>(`/v1/findings/${id}/revisions`, org.id),
      ]);
      setFinding(current);
      setRevisions(history);
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "Could not load the finding");
    }
  }, [id, org]);

  useEffect(() => {
    void load();
  }, [load]);
  // Every change reloads the finding, so what is shown is the server's state.
  const saved = useCallback(
    async (next: Flash) => {
      setFlash(next);
      await load();
    },
    [load],
  );

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!finding) return <p>Loading…</p>;

  const conflicts = finding.conflicts;
  const counts = { supports: 0, contradicts: 0, context: 0 } as Record<string, number>;
  for (const item of finding.evidence) counts[item.relation] = (counts[item.relation] ?? 0) + 1;
  return (
    <div className="page">
      <p>
        <Link href={withOrg(`/engagements/${finding.engagement_id}/findings`, org.id)}>Findings</Link>
      </p>
      <h1>{finding.title}</h1>
      <p data-testid="status-line">
        <Status value={finding.status} /> · revision {finding.revision} · {finding.origin} · uncertainty{" "}
        {finding.uncertainty} · {finding.category.replaceAll("_", " ")}
        {finding.cwe ? ` · ${finding.cwe}` : ""}
      </p>
      <p>{finding.summary}</p>
      {finding.review_reason && (
        <p>
          <strong>Last review:</strong> {finding.review_reason} (<When value={finding.reviewed_at} />)
        </p>
      )}

      {conflicts?.has_conflicts && (
        <div role="alert" className="notice notice-error" data-testid="conflicts">
          <strong>Conflicting evidence.</strong>
          <ul>
            {conflicts.contradicting > 0 && (
              <li>
                {conflicts.contradicting} evidence item{conflicts.contradicting === 1 ? "" : "s"} contradict
                {conflicts.contradicting === 1 ? "s" : ""} this finding.
              </li>
            )}
            {conflicts.service_label_conflicts.map((conflict) => (
              <li key={conflict.service_id}>
                Service <code>{conflict.service_id}</code> is identified differently:{" "}
                {conflict.labels.map((label) => label.name ?? "unnamed").join(" vs ")}.
              </li>
            ))}
            {conflicts.advisory_bases.length > 1 && (
              <li>Advisory matches rest on different bases: {conflicts.advisory_bases.join(", ")}.</li>
            )}
          </ul>
        </div>
      )}

      <h2>Affected</h2>
      <ul>
        {finding.instances.map((instance) => (
          <li key={instance.id}>
            asset <code>{instance.asset_id}</code>
            {instance.service_id ? (
              <>
                {" "}
                service <code>{instance.service_id}</code>
              </>
            ) : null}{" "}
            ({instance.instance_status})
          </li>
        ))}
      </ul>

      <h2>Evidence</h2>
      <p data-testid="evidence-counts">
        {counts.supports} supporting · {counts.contradicts} contradicting · {counts.context} context
      </p>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Relation</th>
              <th scope="col">Locator</th>
              <th scope="col">Source</th>
            </tr>
          </thead>
          <tbody>
            {finding.evidence.map((item) => (
              <tr key={item.id} data-relation={item.relation}>
                <td>{RELATIONS[item.relation] ?? item.relation}</td>
                <td>
                  <code>{item.locator}</code>
                  {item.note ? ` — ${item.note}` : ""}
                </td>
                <td>
                  <Link href={withOrg(`/artifacts/${item.artifact_id}`, org.id)}>Inspect source artifact</Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>Severity</h2>
      <section data-testid="severity">
        <Severity finding={finding} />
        <p className="hint">CVSS describes technical severity only, not business priority.</p>
        {flash?.source === "score" && <Notice kind={flash.kind}>{flash.text}</Notice>}
        {can(org, "draft_finding") && !CLOSED.has(finding.status) && (
          <ScoreForm key={finding.id} finding={finding} org={org.id} onSaved={saved} />
        )}
      </section>

      <h2>Status history</h2>
      <ol data-testid="history">
        {revisions.map((entry, index) => {
          const note = change(entry, revisions[index - 1]);
          return (
            <li key={entry.revision}>
              r{entry.revision}: <Status value={entry.status} /> <When value={entry.changed_at} />
              {note ? ` — ${note}` : ""}
            </li>
          );
        })}
      </ol>

      {flash?.source === "review" && <Notice kind={flash.kind}>{flash.text}</Notice>}
      {can(org, "review_findings") &&
        (DECIDED.has(finding.status) ? (
          <p>This finding is decided ({finding.status}).</p>
        ) : (
          <ReviewForm key={finding.id} finding={finding} org={org.id} onSaved={saved} />
        ))}
    </div>
  );
}
