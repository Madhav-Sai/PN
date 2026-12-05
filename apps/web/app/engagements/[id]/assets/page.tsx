"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../../../lib/api";
import { can, useSession } from "../../../lib/session";
import { type AssetSummary, SCOPE_LABELS } from "../../../lib/types";
import { Notice, When, withOrg } from "../../../lib/ui";

// Tier 1: the inventory the imports built. Scope status is the server's; this page
// only shows and filters it.

const FILTERS = [
  ["", "All"],
  ["in_scope", "In scope"],
  ["out_of_scope", "Out of scope"],
  ["excluded", "Excluded"],
] as const;

export default function AssetsPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [scope, setScope] = useState("");
  const [pendingOnly, setPendingOnly] = useState(false);
  const [items, setItems] = useState<AssetSummary[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (after: string | null) => {
      if (!org) return;
      const query = new URLSearchParams({ limit: "100" });
      if (scope) query.set("scope", scope);
      if (pendingOnly) query.set("review", "pending");
      if (after) query.set("after", after);
      try {
        const page = await api<{ items: AssetSummary[]; next_after: string | null }>(
          `/v1/engagements/${id}/assets?${query}`,
          org.id,
        );
        setItems((current) => (after ? [...(current ?? []), ...page.items] : page.items));
        setNext(page.next_after);
        setError(null);
      } catch (failure) {
        setError(failure instanceof ApiError ? failure.message : "Could not load assets");
      }
    },
    [id, org, scope, pendingOnly],
  );

  useEffect(() => {
    load(null);
  }, [load]);

  if (!org) return null;
  if (!can(org, "read_inventory")) return <Notice kind="error">You cannot view this engagement's inventory.</Notice>;
  return (
    <div className="page">
      <h1>Assets</h1>
      <p className="hint">
        Hosts and services found in imported evidence. Anything outside the approved scope is held for review and
        never becomes in scope here; change the scope instead.
      </p>
      <div className="filters" role="group" aria-label="Filter assets">
        <label>
          Scope{" "}
          <select value={scope} onChange={(e) => setScope(e.target.value)}>
            {FILTERS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>{" "}
        <label>
          <input type="checkbox" checked={pendingOnly} onChange={(e) => setPendingOnly(e.target.checked)} /> Only
          those awaiting review
        </label>
      </div>
      {error && <Notice kind="error">{error}</Notice>}
      {!items ? (
        <p>Loading…</p>
      ) : items.length === 0 ? (
        <p>No assets yet. Import a scan on the Evidence page.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Asset</th>
                <th scope="col">Type</th>
                <th scope="col">Scope</th>
                <th scope="col">Services</th>
                <th scope="col">Last seen</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id} data-asset={item.id} data-scope={item.scope_status}>
                  <td>
                    <Link href={withOrg(`/assets/${item.id}`, org.id)}>{item.canonical_identifier}</Link>
                  </td>
                  <td>{item.asset_type === "ip" ? "IP address" : item.asset_type}</td>
                  <td>
                    {SCOPE_LABELS[item.scope_status] ?? item.scope_status}
                    {item.scope_review === "pending" && <strong> — review needed</strong>}
                  </td>
                  <td>{item.service_count}</td>
                  <td>
                    <When value={item.last_seen} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {next && (
        <button type="button" onClick={() => load(next)}>
          Show more
        </button>
      )}
    </div>
  );
}
