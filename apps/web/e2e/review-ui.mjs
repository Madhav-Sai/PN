// End-to-end check of the review screens against `next start`, with the API mocked
// at the browser's network layer. Usage: node e2e/review-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

// Playwright is provided by the environment (or CI) rather than this package's lockfile.
const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3999;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const FINDING = "00000000-0000-4000-8000-0000000000f1";
const ARTIFACT = "00000000-0000-4000-8000-0000000000a1";
const CSRF = "c".repeat(43);

const finding = {
  id: FINDING, engagement_id: ENG, title: "Legacy TLS accepted on the gateway",
  category: "encryption", summary: "Configuration shows legacy TLS.", cwe: "CWE-327",
  origin: "analyst", status: "candidate", uncertainty: "high", reviewed_by: null,
  review_reason: null, reviewed_at: null, revision: 3, created_at: "2026-12-01T10:00:00Z",
  duplicate_of: null, cvss_vector: "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N",
  cvss_score: "5.9", cvss_severity: "medium",
  instances: [{ id: "i1", asset_id: "asset-1", service_id: "service-1", instance_status: "unknown" }],
  evidence: [
    { id: "e1", artifact_id: ARTIFACT, observation_id: "o1", locator: "/observations/0", relation: "supports", note: null,
      provenance: "scanner_supplied", observed_at: "2026-11-30T08:00:00Z" },
    { id: "e2", artifact_id: ARTIFACT, observation_id: "o2", locator: "/observations/3", relation: "contradicts", note: null,
      provenance: "analyst_supplied", observed_at: null },
  ],
  conflicts: { supporting: 1, contradicting: 1, has_conflicts: true,
    service_label_conflicts: [{ service_id: "service-1", labels: [{ name: "https" }, { name: "http" }] }],
    advisory_bases: [] },
};
const revisions = [
  { revision: 1, status: "candidate", changed_by: "lead", changed_at: "2026-12-01T10:00:00Z", snapshot: { finding: {} } },
  { revision: 2, status: "confirmed", changed_by: "reviewer", changed_at: "2026-12-01T11:00:00Z", snapshot: { finding: { review_reason: "Configuration export reviewed" } } },
  { revision: 3, status: "candidate", changed_by: "lead", changed_at: "2026-12-01T12:00:00Z", snapshot: { finding: {} } },
];
const artifact = {
  id: ARTIFACT, engagement_id: ENG, state_reason: null, created_by: "u1", sha256: "ab".repeat(32), size_bytes: 512, media_type: "text/plain",
  source: "manual", display_name: "analyst-note.txt", state: "accepted",
  received_at: "2026-12-01T09:00:00Z", classification: "confidential",
};
const coverage = {
  checks: { total: 12, applicable: 11, assessed: 2, completion: "18.1%", by_status: {} },
  by_category: { segmentation: { total: 1, applicable: 0, assessed: 0, completion: "N/A", by_status: { blocked: 0, pending: 0 } } },
  in_scope_assets: 2, assessed_assets: 1, asset_completion: "50.0%", catalog: "pn-network-review 1.0.0",
  na_awaiting_approval: 0, excluded: { out_of_scope_assets: 0, other_catalog_versions: 0 }, limits: [],
  limits_truncated: false,
};

const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };

const server = spawn("npx", ["next", "start", "--hostname", "127.0.0.1", "--port", String(PORT)], {
  // Own process group, so stopping it also stops the next-server child it starts.
  stdio: "ignore", env: { ...process.env, NEXT_TELEMETRY_DISABLED: "1" }, detached: true,
});
const stopServer = () => { try { process.kill(-server.pid, "SIGTERM"); } catch {} };
process.on("exit", stopServer);
try {
  for (let i = 0; i < 60; i++) {
    try { if ((await fetch(BASE)).ok) break; } catch {}
    await sleep(500);
  }
  const browser = await chromium.launch();
  const context = await browser.newContext();
  await context.addCookies([
    { name: "__Host-pn-csrf", value: CSRF, domain: "127.0.0.1", path: "/", secure: true },
  ]);
  const page = await context.newPage();
  const reviews = [];
  await page.route("**/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    // Identity and the organization list are read before any organization is chosen.
    if (url.pathname === "/v1/me") return json({ id: "u1", display_name: "Riya Reviewer" });
    if (url.pathname === "/v1/organizations") {
      return json([{ id: ORG, name: "Synthetic Org", role: "reviewer",
        permissions: ["read_organization", "read_findings", "review_findings", "read_artifact", "read_checks"] }]);
    }
    check(request.headers()["x-organization-id"] === ORG, `missing tenant header on ${url.pathname}`);
    if (url.pathname === `/v1/findings/${FINDING}` ) return json(finding);
    if (url.pathname === `/v1/findings/${FINDING}/revisions`) return json(revisions);
    if (url.pathname === `/v1/findings/${FINDING}/review`) {
      reviews.push({ body: request.postDataJSON(), csrf: request.headers()["x-csrf-token"] });
      return json({ ...finding, status: "confirmed", revision: 4 });
    }
    if (url.pathname === `/v1/engagements/${ENG}/findings`) return json([finding]);
    if (url.pathname === `/v1/engagements/${ENG}/coverage`) return json(coverage);
    if (url.pathname === `/v1/artifacts/${ARTIFACT}`) return json(artifact);
    if (url.pathname === `/v1/artifacts/${ARTIFACT}/preview`) {
      return json({ derived_id: "d1", content: "token: [REDACTED:github_token]\nObserved on 192.0.2.10",
        truncated: false, ambiguous: true,
        report: { ambiguous: true, unsupported: null, masked: 1, flagged: 1, hits: [] } });
    }
    return json({ detail: "not found" }, 404);
  });

  await page.goto(`${BASE}/engagements/${ENG}/findings?org=${ORG}`);
  await page.getByRole("link", { name: finding.title }).click();
  await page.getByRole("heading", { name: finding.title }).waitFor();
  check(await page.getByRole("alert").filter({ hasText: "Conflicting evidence" }).isVisible(), "conflicts not shown");
  check((await page.locator("tr[data-relation]").count()) === 2, "evidence rows missing");
  check((await page.locator("tr[data-relation=contradicts]").count()) === 1, "contradiction row missing");
  check((await page.getByTestId("business-priority").innerText()).includes("Unknown: criticality or exposure not recorded"),
    "missing business context is not shown as unknown");
  const sources = await page.getByTestId("provenance").allInnerTexts();
  check(sources[0]?.startsWith("Parsed import, observed") && sources[0]?.includes("as stated in the file") && sources[1] === "Analyst",
    `evidence sources not shown: ${JSON.stringify(sources)}`);
  const history = await page.getByTestId("history").innerText();
  check(/r1: candidate[\s\S]*r2: confirmed[\s\S]*Configuration export reviewed[\s\S]*r3: candidate/.test(history), `status history wrong: ${history}`);
  for (const problem of await audit(page, "finding")) failures.push(problem);
  check((await page.getByText("5.9 (medium)").count()) === 1, "CVSS not shown");

  await page.getByLabel("Decision").selectOption("confirm");
  await page.getByLabel("Reason").fill("Configuration export reviewed again");
  await page.getByRole("button", { name: "Record decision" }).click();
  await page.getByText("Decision recorded.").waitFor();
  check(reviews.length === 1 && reviews[0].body.revision === 3 && reviews[0].body.decision === "confirm", "review body wrong");
  check(reviews[0]?.csrf === CSRF, "CSRF header not sent");

  await page.getByRole("link", { name: "Inspect source artifact" }).first().click();
  await page.getByRole("heading", { name: "Source artifact" }).waitFor();
  check((await page.getByTestId("sha256").innerText()) === artifact.sha256, "artifact hash not shown");
  const preview = await page.getByTestId("preview").innerText();
  check(preview.includes("[REDACTED:github_token]"), "redacted preview not shown");
  check(await page.getByText("Long random values that may be secrets are replaced", { exact: false }).isVisible(), "ambiguity warning missing");

  await page.goto(`${BASE}/engagements/${ENG}/coverage?org=${ORG}`);
  check((await page.getByTestId("completion").innerText()) === "18.1%", "coverage not shown");
  await page.goto(`${BASE}/findings/${FINDING}`);
  await page.getByText("Choose an organization above").waitFor({ timeout: 5000 }).catch(() => {});
  check(await page.getByText("Choose an organization above").isVisible(), "missing org not handled");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: review screens show evidence, conflicts, source artifact and status history");
