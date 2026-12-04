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
const imported = await call(lead, "POST", `/v1/artifacts/${uploaded.body?.id}/imports`, { adapter: "nmap_xml" }, org);
check(imported.status === 200 && imported.body?.state === "accepted" && imported.body?.assets === 4,
  `import through the parser container: ${imported.status} ${JSON.stringify(imported.body)}`);

// The web pages render with real data.
lead.on("response", (r) => { if (r.status() >= 400) console.error("HTTP", r.status(), r.url()); });
await lead.goto(`${BASE}/engagements/${engagement.body.id}/evidence?org=${org}`);
await lead.getByRole("heading", { name: "Evidence", exact: true }).waitFor().catch(async () => {
  failures.push("evidence page did not render: " + (await lead.locator("main").innerText()).slice(0, 200));
});
check((await lead.locator("tr[data-artifact]").count()) === 2, "evidence rows missing in the page");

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
