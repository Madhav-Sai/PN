"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../../lib/api";
import { can, useSession } from "../../lib/session";
import { Notice, When, withOrg } from "../../lib/ui";
import { type AssetSummary, SCOPE_LABELS } from "../../lib/types";

type Observation = {
  id: string;
  artifact_id: string;
  source_observation_id: string;
  parser: string;
  parser_version: string;
  state: string | null;
  observed_at: string | null;
  locator: string;
};
type Service = {
  id: string;
  protocol: string;
  port: number;
  current_observation_id: string | null;
  labels: { name: string | null; product: string | null; version: string | null }[];
  observations: Observation[];
  usable_evidence: boolean;
};
type Detail = AssetSummary & {
  services: Service[];
  aliases: { alias_type: string; alias: string; confidence: string }[];
  relationships: { other_asset_id: string; relationship_type: string; evidence: string; confidence: string }[];
};

function label(service: Service): string {
  const names = service.labels
    .map((l) => [l.name, l.product, l.version].filter(Boolean).join(" "))
    .filter(Boolean);
  return names.length ? names.join(" / ") : "unidentified";
}

export default function AssetPage() {
  const { id } = useParams<{ id: string }>();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [asset, setAsset] = useState<(Detail & { engagement_id?: string }) | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!org) return;
    try {
      setAsset(await api<Detail>(`/v1/assets/${id}`, org.id));
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "Could not load the asset");
    }
  }, [id, org]);

  useEffect(() => {
    load();
  }, [load]);

  if (!org) return null;
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!asset) return <p>Loading…</p>;

  async function acknowledge() {
    if (!org) return;
    setBusy(true);
    try {
      await api(`/v1/assets/${id}/scope-review`, org.id, { method: "POST", body: { decision: "acknowledged" } });
      setNotice("Review recorded. The asset stays outside the scope.");
      await load();
    } catch (failure) {
      setNotice(failure instanceof ApiError ? failure.message : "Could not record the review");
    } finally {
      setBusy(false);
    }
  }

  const conflicts = asset.services.filter((s) => s.labels.length > 1);
  return (
    <div className="page">
      <h1>{asset.canonical_identifier}</h1>
      <dl className="rules">
        <dt>Scope</dt>
        <dd data-testid="asset-scope">
          {SCOPE_LABELS[asset.scope_status] ?? asset.scope_status}
          {asset.scope_review === "pending" && " — review needed"}
          {asset.scope_review === "acknowledged" && " — reviewed"}
        </dd>
        <dt>First and last seen</dt>
        <dd>
          <When value={asset.first_seen} /> to <When value={asset.last_seen} />
        </dd>
      </dl>
      {asset.scope_review === "pending" && can(org, "review_scope") && (
        <section aria-label="Scope review">
          <p>
            This asset appeared in evidence but is outside the approved scope. Acknowledging it records that a person
            saw it; it does not bring it into scope and no work will run against it.
          </p>
          <button type="button" disabled={busy} onClick={acknowledge}>
            Acknowledge out-of-scope asset
          </button>
        </section>
      )}
      {notice && <Notice kind="info">{notice}</Notice>}

      <h2>Services</h2>
      {conflicts.length > 0 && (
        <Notice kind="info">
          {conflicts.length} service(s) were identified differently by different scans; check the evidence.
        </Notice>
      )}
      {asset.services.length === 0 ? (
        <p>No services recorded.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Port</th>
                <th scope="col">Identified as</th>
                <th scope="col">Evidence</th>
              </tr>
            </thead>
            <tbody>
              {asset.services.map((service) => (
                <tr key={service.id} data-service={`${service.protocol}/${service.port}`}>
                  <td>
                    {service.port}/{service.protocol}
                  </td>
                  <td>{label(service)}</td>
                  <td>
                    {!service.usable_evidence ? (
                      <span data-testid="no-usable-evidence">No usable evidence (its source was revoked)</span>
                    ) : (
                      <ul className="plain">
                        {service.observations.map((o) => (
                          <li key={o.id}>
                            {o.state ?? "state unknown"}, by {o.parser}, observed <When value={o.observed_at} />{" "}
                            (as stated in the file) —{" "}
                            <Link href={withOrg(`/artifacts/${o.artifact_id}`, org.id)}>source file</Link>
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {asset.aliases.length > 0 && (
        <>
          <h2>Also known as</h2>
          <ul>
            {asset.aliases.map((a) => (
              <li key={`${a.alias_type}:${a.alias}`}>
                {a.alias} ({a.alias_type}, {a.confidence} confidence)
              </li>
            ))}
          </ul>
        </>
      )}
      {asset.relationships.length > 0 && (
        <>
          <h2>Possibly the same machine as</h2>
          <p className="hint">Linked by shared evidence; never merged automatically.</p>
          <ul>
            {asset.relationships.map((r) => (
              <li key={`${r.other_asset_id}:${r.relationship_type}`}>
                <Link href={withOrg(`/assets/${r.other_asset_id}`, org.id)}>another asset</Link> —{" "}
                {r.relationship_type.replace("shared_", "same ")} {r.evidence} ({r.confidence} confidence)
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
