// Smoke test of the running local staging stack (scripts/staging-local.sh up): real
// HTTPS, real Dex sign-in, real API and database. Not part of check-web-ui.sh.
// Usage: node e2e/staging-smoke.mjs
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
// PN_SMOKE_TARGET=home checks a home-server deployment (scripts/deploy-home.sh) at
// https://$PN_DOMAIN, resolved to this machine, with its own accounts.
const HOME = process.env.PN_SMOKE_TARGET === "home";
const DOMAIN = process.env.PN_DOMAIN || "ai.pentestnotes.tech";
const BASE = HOME ? `https://${DOMAIN}` : "https://sentinel.localhost:8443";
const state = new URL(`../../../local-data/${HOME ? "home" : "staging"}/`, import.meta.url);
const EMAIL = (role) => (HOME ? `${role}@${DOMAIN}` : `${role}@pn.localhost`);
const LEAD_NAME = HOME ? "Lead" : "Lena Lead";
const password = (name) => readFileSync(new URL(`${name}-password`, state), "utf8").trim();
const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };

const browser = await chromium.launch(
  HOME
    ? { args: [`--host-resolver-rules=MAP ${DOMAIN} 127.0.0.1`, "--no-proxy-server"] }
    : {},
);
async function signIn(email, secret) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await context.newPage();
  await page.goto(`${BASE}/v1/auth/login`);
  await page.locator('input[name="login"]').fill(email);
  await page.locator('input[name="password"]').fill(secret);
  await page.locator('button[type="submit"]').click();
  await page.waitForURL(`${BASE}/**`, { timeout: 15000 });
  const me = await page.evaluate(async () => (await fetch("/v1/me")).status);
  if (me !== 200) throw new Error(`sign-in for ${email} failed: /v1/me returned ${me}`);
  return page;
}
// Calls the API from the signed-in page, with its session cookie and CSRF token.
async function call(page, method, path, body, org) {
  return page.evaluate(async ({ method, path, body, org }) => {
    const csrf = document.cookie.match(/__Host-pn-csrf=([^;]+)/)?.[1];
    const headers = { Accept: "application/json" };
    if (org) headers["X-Organization-ID"] = org;
    if (method !== "GET") {
      headers["Content-Type"] = "application/json";
      headers["X-CSRF-Token"] = csrf;
      headers["Idempotency-Key"] = `smoke-${crypto.randomUUID()}`;
    }
    const response = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    return { status: response.status, body: await response.json().catch(() => null) };
  }, { method, path, body, org });
}

const lead = await signIn(EMAIL("lead"), password("lead"));
const me = await call(lead, "GET", "/v1/me");
check(me.status === 200 && me.body.display_name === LEAD_NAME, `sign-in failed: ${JSON.stringify(me)}`);
const orgs = await call(lead, "GET", "/v1/organizations");
const org = orgs.body?.[0]?.id;
check(orgs.body?.[0]?.role === "lead", "lead membership missing");

// A real engagement with an approved scope, evidence and a redacted copy.
const engagement = await call(lead, "POST", "/v1/engagements", { name: "Staging smoke" }, org);
check(engagement.status === 201, `engagement: ${engagement.status}`);
const now = Date.now();
const scope = await call(lead, "POST", `/v1/engagements/${engagement.body.id}/scope-revisions`, {
  authorization_reference: "SOW-STAGING-1", emergency_contact: "Staging lead", client_authorizer: "Synthetic client CISO", authorization_signed_at: "2026-11-01T00:00:00Z",
  starts_at: new Date(now - 3600e3).toISOString(), expires_at: new Date(now + 86400e3).toISOString(),
  targets: ["192.0.2.0/28"], allowed_activities: ["evidence_import", "local_analysis"], retention_days: 30,
}, org);
check(scope.status === 201, `scope: ${scope.status} ${JSON.stringify(scope.body)}`);
const approved = await call(lead, "POST", `/v1/scope-revisions/${scope.body.id}/approval`, null, org);
check(approved.status === 200, `approval: ${approved.status}`);
const note = await call(lead, "POST", `/v1/engagements/${engagement.body.id}/notes`,
  { text: "Observed TLS 1.0 on 192.0.2.10:443" }, org);
check(note.status === 201, `note: ${note.status}`);
const redacted = await call(lead, "POST", `/v1/artifacts/${note.body.id}/redactions`, null, org);
check(redacted.status === 200, `redaction: ${redacted.status}`);
const preview = await call(lead, "GET", `/v1/artifacts/${note.body.id}/preview`, null, org);
check(preview.body?.content?.includes("TLS 1.0"), "preview missing");

// Evidence import through the isolated parser container: the API and the parser run
// as different users sharing the spool, which no single-user test exercises.
const scan = readFileSync(new URL("../../../fixtures/nmap/v1/imports/nmap-scan.xml", import.meta.url), "utf8");
const uploaded = await lead.evaluate(async ({ id, org, scan }) => {
  const csrf = document.cookie.match(/__Host-pn-csrf=([^;]+)/)?.[1];
  const response = await fetch(`/v1/engagements/${id}/artifacts`, {
    method: "POST", body: scan,
    headers: { "Content-Type": "application/xml", "X-Organization-ID": org,
      "X-CSRF-Token": csrf, "Idempotency-Key": `smoke-${crypto.randomUUID()}`,
      "X-Artifact-Name": "nmap-scan.xml" },
  });
  return { status: response.status, body: await response.json().catch(() => null) };
}, { id: engagement.body.id, org, scan });
check(uploaded.status === 201, `upload: ${uploaded.status}`);
// The web pages render with real data.
lead.on("response", (r) => { if (r.status() >= 400) console.error("HTTP", r.status(), r.url()); });
const E = engagement.body.id;
await lead.goto(`${BASE}/engagements/${E}/evidence?org=${org}`);
await lead.getByRole("heading", { name: "Evidence", exact: true }).waitFor().catch(async () => {
  failures.push("evidence page did not render: " + (await lead.locator("main").innerText()).slice(0, 200));
});
check((await lead.locator("tr[data-artifact]").count()) === 2, "evidence rows missing in the page");

// Tier 1 screens against the real API: import through the button (and the parser
// container), browse the inventory, plan checks and draft a finding.
const row = lead.locator(`tr[data-artifact="${uploaded.body?.id}"]`);
await row.getByLabel("Importer").selectOption("nmap_xml");
await row.getByRole("button", { name: "Import" }).click();
await row.getByTestId("import-result").waitFor({ timeout: 60000 });
const importedText = await row.getByTestId("import-result").innerText();
check(importedText.includes("Imported: 4 assets"), `import from the page: ${importedText}`);

await lead.goto(`${BASE}/engagements/${E}/assets?org=${org}`);
await lead.getByRole("heading", { name: "Assets" }).waitFor();
await lead.locator("tr[data-asset]").first().waitFor().catch(() => {});
const assetRows = await lead.locator("tr[data-asset]").count();
check(assetRows === 4, `assets page lists ${assetRows} assets: ` + (await lead.locator("main").innerText()).slice(0, 200));
await lead.getByRole("link", { name: "192.0.2.10" }).click();
await lead.locator('tr[data-service="tcp/443"]').waitFor();

await lead.goto(`${BASE}/engagements/${E}/checks?org=${org}`);
await lead.getByRole("button", { name: "Plan checks from the methodology" }).click();
await lead.getByText(/new check\(s\) planned/).waitFor();
check((await lead.locator("li[data-check]").count()) > 0, "no checks listed after planning");
check(!(await lead.locator("li.check").first().innerText()).includes("(NET-") ||
  (await lead.locator("li.check").first().innerText()).length > 20, "check titles missing");

await lead.goto(`${BASE}/engagements/${E}/findings/new?org=${org}`);
await lead.getByLabel("Title").fill("Legacy TLS accepted on the gateway");
await lead.getByLabel("Category").selectOption("encryption");
await lead.getByLabel("What was found, and why it matters").fill("The gateway accepts legacy TLS per the scan.");
await lead.getByLabel("Asset", { exact: true }).selectOption({ label: "192.0.2.10" });
await lead.getByRole("button", { name: "Add asset" }).click();
await lead.locator('[data-instance="192.0.2.10"]').getByLabel("Service").selectOption({ label: "443/tcp" });
await lead.getByLabel(/Cite scan result 443\/tcp/).first().check();
await lead.getByRole("button", { name: "Save draft finding" }).click();
await lead.waitForURL(/\/findings\/[0-9a-f-]{36}/, { timeout: 15000 }).catch(async () => {
  failures.push("finding not created from the page: " + (await lead.locator("main").innerText()).slice(0, 300));
});
const findings = await call(lead, "GET", `/v1/engagements/${E}/findings`, null, org);
check(findings.body?.length === 1 && findings.body[0].status === "candidate",
  `drafted finding: ${JSON.stringify(findings.body?.map((f) => f.status))}`);

// Reports as PDF and Word from a real snapshot, through the real API image.
const snap = await call(lead, "POST", `/v1/engagements/${E}/report-snapshots`, null, org);
check(snap.status === 201, `snapshot: ${snap.status}`);
for (const [name, magic] of [["report.pdf", "%PDF-"], ["report.docx", "PK"]]) {
  const got = await lead.evaluate(async ({ id, name, org }) => {
    const response = await fetch(`/v1/report-snapshots/${id}/exports/${name}`, { headers: { "X-Organization-ID": org } });
    const bytes = new Uint8Array(await response.arrayBuffer());
    return { status: response.status, head: String.fromCharCode(...bytes.slice(0, 5)), size: bytes.length };
  }, { id: snap.body?.id, name, org });
  check(got.status === 200 && got.head.startsWith(magic) && got.size > 1000, `${name}: ${JSON.stringify(got)}`);
}

// A reviewer signs in separately and sees the approvals and evidence, not lead powers.
const reviewer = await signIn(EMAIL("reviewer"), password("reviewer"));
const asReviewer = await call(reviewer, "POST", "/v1/engagements", { name: "Not allowed" }, org);
check(asReviewer.status === 403, `reviewer could create an engagement: ${asReviewer.status}`);
const seen = await call(reviewer, "GET", `/v1/artifacts/${note.body.id}/preview`, null, org);
check(seen.status === 200, `reviewer preview: ${seen.status}`);
await browser.close();

if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: staging stack signs in through Dex over HTTPS and runs a real engagement end to end");
