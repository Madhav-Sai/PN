"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../../lib/api";
import { useSession } from "../../lib/session";
import { Notice, When } from "../../lib/ui";

type Status = {
  mode: "model" | "rule_only";
  mode_reason: string;
  cloud: { enabled: false; reason: string };
  local: {
    provider: string;
    model: string;
    endpoint: string;
    state: "ok" | "model_missing" | "unreachable" | "error";
    detail: string;
    latency_ms: number;
    checked_at: string;
  } | null;
  budget: { month: string; limit_inr: string; committed_inr: string; reserved_inr: string; available_inr: string };
  usage: {
    provider: string;
    model: string;
    local: boolean;
    mode: string;
    outcome: string;
    requests: number;
    input_tokens: number;
    output_tokens: number;
    cost_inr: string;
    cost_basis: "none" | "estimate" | "actual";
  }[];
};

const HEALTH: Record<string, string> = {
  ok: "Available",
  model_missing: "Model not installed",
  unreachable: "Unreachable",
  error: "Error",
};

/** Amounts arrive as decimal strings; they are shown as given, never recomputed. */
function inr(value: string): string {
  return `₹${value}`;
}

export default function ModelsPage() {
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!org) return;
    setBusy(true);
    try {
      setStatus(await api<Status>("/v1/ai/status", org.id));
      setError(null);
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "Could not load the model status");
    } finally {
      setBusy(false);
    }
  }, [org]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!status) return <p>Loading…</p>;
  const { budget, local } = status;
  return (
    <div className="page">
      <h1>Models and budget</h1>
      <p className="hint">
        Read-only. The local model and budget limits are operator configuration on the server.
      </p>

      <div data-testid="mode" data-mode={status.mode} className={`notice ${status.mode === "model" ? "notice-info" : "notice-error"}`}>
        <strong>{status.mode === "model" ? "Model-assisted" : "Rule-only"}:</strong> {status.mode_reason}
        {status.mode === "rule_only" && " Work continues without a model; nothing switches to the cloud."}
      </div>

      <h2>Cloud providers</h2>
      <p data-testid="cloud">
        <strong>Disabled.</strong> {status.cloud.reason}
      </p>

      <h2>Local model</h2>
      {local ? (
        <dl className="rules" data-testid="local" data-state={local.state}>
          <dt>Health</dt>
          <dd>
            <strong>{HEALTH[local.state] ?? local.state}</strong>: {local.detail} ({local.latency_ms} ms, checked{" "}
            <When value={local.checked_at} />)
          </dd>
          <dt>Provider</dt>
          <dd>{local.provider}</dd>
          <dt>Model</dt>
          <dd>
            <code>{local.model}</code>
          </dd>
          <dt>Endpoint</dt>
          <dd>
            <code>{local.endpoint}</code> (private network only)
          </dd>
        </dl>
      ) : (
        <p data-testid="local-missing">
          Not configured. An operator sets <code>OLLAMA_BASE_URL</code> (a private endpoint) and{" "}
          <code>OLLAMA_MODEL</code> on the server.
        </p>
      )}
      <button type="button" onClick={() => void load()} disabled={busy}>
        {busy ? "Checking…" : "Check again"}
      </button>

      <h2>Budget for {budget.month}</h2>
      <dl className="rules" data-testid="budget">
        <dt>Monthly limit</dt>
        <dd>{inr(budget.limit_inr)}</dd>
        <dt>Spent</dt>
        <dd>{inr(budget.committed_inr)}</dd>
        <dt>Reserved now</dt>
        <dd>{inr(budget.reserved_inr)}</dd>
        <dt>Available</dt>
        <dd>
          <strong>{inr(budget.available_inr)}</strong>
        </dd>
      </dl>
      {Number(budget.limit_inr) === 0 && (
        <p data-testid="no-budget">No model budget is set, so any paid model use is refused. Local models cost nothing.</p>
      )}

      <h2>Usage this month</h2>
      {status.usage.length === 0 ? (
        <p>No model use this month.</p>
      ) : (
        <div className="table-scroll">
          <table data-testid="usage">
            <thead>
              <tr>
                <th scope="col">Provider and model</th>
                <th scope="col">Where</th>
                <th scope="col">Mode</th>
                <th scope="col">Outcome</th>
                <th scope="col">Requests</th>
                <th scope="col">Tokens in / out</th>
                <th scope="col">Cost</th>
              </tr>
            </thead>
            <tbody>
              {status.usage.map((row) => (
                <tr key={`${row.provider}/${row.model}/${row.mode}/${row.outcome}/${row.local}/${row.cost_basis}`}>
                  <td>
                    {row.provider} <code>{row.model}</code>
                  </td>
                  <td>{row.local ? "local" : "remote"}</td>
                  <td>{row.mode === "rule_only" ? "rule-only" : "model"}</td>
                  <td>{row.outcome.replaceAll("_", " ")}</td>
                  <td>{row.requests}</td>
                  <td>
                    {row.input_tokens} / {row.output_tokens}
                  </td>
                  <td>{inr(row.cost_inr)}{row.cost_basis === "estimate" ? " (estimated)" : row.cost_basis === "actual" ? " (actual)" : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
