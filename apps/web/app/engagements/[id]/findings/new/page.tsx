"use client";

import { useParams, useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";

import { ApiError, api } from "../../../../lib/api";
import { can, useSession } from "../../../../lib/session";
import type { AssetSummary, EvidenceItem } from "../../../../lib/types";
import { Notice, withOrg } from "../../../../lib/ui";

// Tier 1: an analyst drafts a finding. A draft is always a candidate for review; it
// can never confirm itself, and the server checks every cited reference.
type Observation = {
  id: string;
  artifact_id: string;
  state: string | null;
  locator: string;
  parser: string;
};
type Service = {
  id: string;
  protocol: string;
  port: number;
  observations: Observation[];
};
type Template = {
  id: string;
  title: string;
  category: string;
  summary: string;
  cwe: string | null;
};
const TEMPLATE_REFUSALS: Record<string, string> = {
  contains_secret:
    "Not saved: the wording contains something that looks like a secret.",
  contains_address:
    "Not saved: templates are reused across clients, so they cannot contain IP addresses.",
  contains_identifier:
    "Not saved: templates are reused across clients, so they cannot contain host names, email addresses or accounts.",
};
type Instance = { asset: AssetSummary; services: Service[]; serviceId: string };
type Cited = {
  key: string;
  label: string;
  artifact_id: string;
  observation_id?: string;
  locator: string;
  relation: string;
};

const CATEGORIES = [
  "encryption",
  "authentication",
  "access_control",
  "configuration",
  "patching",
  "exposure",
  "segmentation",
  "logging",
  "web_application",
  "other",
];

export default function NewFindingPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const session = useSession();
  const org = session.state === "ready" ? session.current : null;
  const [assets, setAssets] = useState<AssetSummary[]>([]);
  const [files, setFiles] = useState<EvidenceItem[]>([]);
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("configuration");
  const [summary, setSummary] = useState("");
  const [cwe, setCwe] = useState("");
  const [uncertainty, setUncertainty] = useState("unknown");
  const [instances, setInstances] = useState<Instance[]>([]);
  const [pick, setPick] = useState("");
  const [cited, setCited] = useState<Cited[]>([]);
  const [file, setFile] = useState("");
  const [locator, setLocator] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [templateNote, setTemplateNote] = useState<string | null>(null);

  useEffect(() => {
    if (!org) return;
    api<{ items: AssetSummary[] }>(
      `/v1/engagements/${id}/assets?scope=in_scope&limit=200`,
      org.id,
    )
      .then((page) => setAssets(page.items))
      .catch(() => setAssets([]));
    api<EvidenceItem[]>(`/v1/engagements/${id}/artifacts?limit=200`, org.id)
      .then((items) =>
        setFiles(
          items.filter((i) => i.state !== "rejected" && i.state !== "revoked"),
        ),
      )
      .catch(() => setFiles([]));
    api<Template[]>("/v1/finding-templates", org.id)
      .then(setTemplates)
      .catch(() => setTemplates([]));
  }, [id, org]);

  if (!org) return null;
  if (!can(org, "draft_finding"))
    return <Notice kind="error">You cannot draft findings.</Notice>;

  function applyTemplate(templateId: string) {
    const chosen = templates.find((t) => t.id === templateId);
    if (!chosen) return;
    setTitle(chosen.title);
    setCategory(chosen.category);
    setSummary(chosen.summary);
    setCwe(chosen.cwe ?? "");
    setTemplateNote(
      `Filled from "${chosen.title}". Adjust it for this engagement before saving.`,
    );
  }

  async function saveTemplate() {
    if (!org) return;
    setTemplateNote(null);
    try {
      const made = await api<Template>("/v1/finding-templates", org.id, {
        method: "POST",
        body: {
          title,
          category,
          summary,
          cwe: cwe.trim() ? cwe.trim().toUpperCase() : null,
        },
      });
      setTemplates((all) =>
        [...all, made].sort((a, b) => a.title.localeCompare(b.title)),
      );
      setTemplateNote(`Saved "${made.title}" as a template.`);
    } catch (failure) {
      const code = failure instanceof ApiError ? failure.code : null;
      setTemplateNote(
        (code && TEMPLATE_REFUSALS[code]) ??
          (failure instanceof ApiError
            ? failure.message
            : "Could not save the template"),
      );
    }
  }

  async function addInstance() {
    const asset = assets.find((a) => a.id === pick);
    if (!asset || !org || instances.some((i) => i.asset.id === asset.id))
      return;
    const detail = await api<{ services: Service[] }>(
      `/v1/assets/${asset.id}`,
      org.id,
    );
    setInstances([
      ...instances,
      { asset, services: detail.services, serviceId: "" },
    ]);
    setPick("");
  }

  function toggle(entry: Cited) {
    setCited((current) =>
      current.some((c) => c.key === entry.key)
        ? current.filter((c) => c.key !== entry.key)
        : [...current, entry],
    );
  }

  function addFile() {
    const item = files.find((f) => f.id === file);
    if (!item || !locator.trim()) return;
    toggle({
      key: `file:${item.id}:${locator.trim()}`,
      label: `${item.display_name ?? "file"} — ${locator.trim()}`,
      artifact_id: item.id,
      locator: locator.trim(),
      relation: "supports",
    });
    setFile("");
    setLocator("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!org) return;
    setBusy(true);
    setError(null);
    try {
      const made = await api<{ id: string }>(
        `/v1/engagements/${id}/findings`,
        org.id,
        {
          method: "POST",
          idempotencyKey: `finding-${crypto.randomUUID()}`,
          body: {
            title: title.trim(),
            category,
            summary: summary.trim(),
            ...(cwe.trim() ? { cwe: cwe.trim().toUpperCase() } : {}),
            uncertainty,
            instances: instances.map((i) => ({
              asset_id: i.asset.id,
              ...(i.serviceId ? { service_id: i.serviceId } : {}),
            })),
            evidence: cited.map(
              ({ artifact_id, observation_id, locator, relation }) => ({
                artifact_id,
                ...(observation_id ? { observation_id } : {}),
                locator,
                relation,
              }),
            ),
          },
        },
      );
      router.push(withOrg(`/findings/${made.id}`, org.id));
    } catch (failure) {
      setError(
        failure instanceof ApiError
          ? failure.message
          : "The finding could not be saved",
      );
      setBusy(false);
    }
  }

  const supporting = cited.filter((c) => c.relation === "supports").length;
  return (
    <div className="page">
      <h1>New finding</h1>
      <p className="hint">
        A new finding is a draft for review. With supporting evidence it becomes
        a candidate; without, it needs evidence. Only a reviewer can confirm it.
      </p>
      {templates.length > 0 && (
        <div className="template-picker">
          <label htmlFor="template">Start from a template (optional)</label>
          <select
            id="template"
            defaultValue=""
            onChange={(e) => applyTemplate(e.target.value)}
          >
            <option value="">Choose…</option>
            {templates.map((t) => (
              <option key={t.id} value={t.id}>
                {t.title}
              </option>
            ))}
          </select>
        </div>
      )}
      <form onSubmit={submit}>
        <label htmlFor="title">Title</label>
        <input
          id="title"
          required
          maxLength={200}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <label htmlFor="category">Category</label>
        <select
          id="category"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
        >
          {CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {c.replace("_", " ")}
            </option>
          ))}
        </select>
        <label htmlFor="summary">What was found, and why it matters</label>
        <textarea
          id="summary"
          required
          maxLength={4000}
          rows={5}
          value={summary}
          onChange={(e) => setSummary(e.target.value)}
        />
        <label htmlFor="cwe">CWE (optional, e.g. CWE-327)</label>
        <input
          id="cwe"
          pattern="[Cc][Ww][Ee]-[0-9]{1,5}"
          value={cwe}
          onChange={(e) => setCwe(e.target.value)}
        />
        <p>
          <button
            type="button"
            className="secondary"
            disabled={!title.trim() || !summary.trim()}
            onClick={saveTemplate}
          >
            Save this wording as a template
          </button>{" "}
          <span className="hint">
            Templates are shared across clients: leave out client names and
            systems.
          </span>
        </p>
        {templateNote && (
          <p role="status" data-testid="template-note">
            {templateNote}
          </p>
        )}
        <label htmlFor="uncertainty">How sure are you</label>
        <select
          id="uncertainty"
          value={uncertainty}
          onChange={(e) => setUncertainty(e.target.value)}
        >
          <option value="unknown">Not stated</option>
          <option value="low">Low uncertainty</option>
          <option value="medium">Medium uncertainty</option>
          <option value="high">High uncertainty</option>
        </select>

        <fieldset>
          <legend>Affected (in-scope assets only)</legend>
          <label htmlFor="pick-asset">Asset</label>
          <select
            id="pick-asset"
            value={pick}
            onChange={(e) => setPick(e.target.value)}
          >
            <option value="">Choose…</option>
            {assets.map((a) => (
              <option key={a.id} value={a.id}>
                {a.canonical_identifier}
              </option>
            ))}
          </select>{" "}
          <button type="button" disabled={!pick} onClick={addInstance}>
            Add asset
          </button>
          {instances.map((instance, index) => (
            <div
              key={instance.asset.id}
              className="instance"
              data-instance={instance.asset.canonical_identifier}
            >
              <strong>{instance.asset.canonical_identifier}</strong>{" "}
              <label>
                Service{" "}
                <select
                  value={instance.serviceId}
                  onChange={(e) =>
                    setInstances(
                      instances.map((i, n) =>
                        n === index ? { ...i, serviceId: e.target.value } : i,
                      ),
                    )
                  }
                >
                  <option value="">Whole host</option>
                  {instance.services.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.port}/{s.protocol}
                    </option>
                  ))}
                </select>
              </label>{" "}
              <button
                type="button"
                onClick={() =>
                  setInstances(instances.filter((_, n) => n !== index))
                }
              >
                Remove
              </button>
              {instance.services
                .filter(
                  (s) => !instance.serviceId || s.id === instance.serviceId,
                )
                .flatMap((s) =>
                  s.observations.map((o) => {
                    const key = `obs:${o.id}`;
                    return (
                      <label key={key} className="block">
                        <input
                          type="checkbox"
                          checked={cited.some((c) => c.key === key)}
                          onChange={() =>
                            toggle({
                              key,
                              label: `${instance.asset.canonical_identifier} ${s.port}/${s.protocol} scan result`,
                              artifact_id: o.artifact_id,
                              observation_id: o.id,
                              locator: o.locator,
                              relation: "supports",
                            })
                          }
                        />{" "}
                        Cite scan result {s.port}/{s.protocol}:{" "}
                        {o.state ?? "state unknown"} ({o.parser})
                      </label>
                    );
                  }),
                )}
            </div>
          ))}
        </fieldset>

        <fieldset>
          <legend>Other evidence (a file or note, with where to look)</legend>
          <label htmlFor="pick-file">File or note</label>
          <select
            id="pick-file"
            value={file}
            onChange={(e) => setFile(e.target.value)}
          >
            <option value="">Choose…</option>
            {files.map((f) => (
              <option key={f.id} value={f.id}>
                {f.display_name ?? "(unnamed)"}
              </option>
            ))}
          </select>
          <label htmlFor="pick-locator">
            Where in it (line, section or page)
          </label>
          <input
            id="pick-locator"
            maxLength={256}
            value={locator}
            onChange={(e) => setLocator(e.target.value)}
          />
          <button
            type="button"
            disabled={!file || !locator.trim()}
            onClick={addFile}
          >
            Add evidence
          </button>
        </fieldset>

        {cited.length > 0 && (
          <fieldset>
            <legend>Cited evidence</legend>
            <ul className="plain">
              {cited.map((c) => (
                <li key={c.key} data-cited={c.key}>
                  {c.label}{" "}
                  <select
                    aria-label={`Relation of ${c.label}`}
                    value={c.relation}
                    onChange={(e) =>
                      setCited(
                        cited.map((x) =>
                          x.key === c.key
                            ? { ...x, relation: e.target.value }
                            : x,
                        ),
                      )
                    }
                  >
                    <option value="supports">supports the finding</option>
                    <option value="contradicts">contradicts it</option>
                    <option value="context">context only</option>
                  </select>{" "}
                  <button type="button" onClick={() => toggle(c)}>
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          </fieldset>
        )}
        <p className="hint" data-testid="draft-state">
          {supporting
            ? "Saved as a candidate for review."
            : "No supporting evidence yet: saved as needing evidence."}
        </p>
        {error && <Notice kind="error">{error}</Notice>}
        <button type="submit" disabled={busy || instances.length === 0}>
          Save draft finding
        </button>
      </form>
    </div>
  );
}
