// Tier 1: drafting a finding from the interface, against `next start` with a mocked API.
// Usage: node e2e/finding-new-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3993;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const HOST = "00000000-0000-4000-8000-0000000000a1";
const NOTE = "00000000-0000-4000-8000-0000000000f2";
const MADE = "00000000-0000-4000-8000-0000000000d1";
const CSRF = "c".repeat(43);
const LEAD = ["read_organization", "read_engagement_draft", "read_findings", "draft_finding", "read_inventory", "read_artifact"];

const failures = [];
const savedTemplates = [];
const check = (condition, message) => { if (!condition) failures.push(message); };
let created = null;

const server = spawn("npx", ["next", "start", "--hostname", "127.0.0.1", "--port", String(PORT)], {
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
  await context.addCookies([{ name: "__Host-pn-csrf", value: CSRF, domain: "127.0.0.1", path: "/", secure: true }]);
  const page = await context.newPage();
  await page.route("**/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const json = (body, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
    if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions: LEAD }]);
    if (path === `/v1/engagements/${ENG}/findings` && request.method() === "GET") return json([]);
    if (path === "/v1/finding-templates" && request.method() === "GET") {
      return json([{ id: "t1", title: "Weak SSH ciphers", category: "encryption",
        summary: "The SSH service offers CBC ciphers.", cwe: "CWE-326" }]);
    }
    if (path === "/v1/finding-templates") {
      const sent = request.postDataJSON();
      savedTemplates.push(sent);
      if (/\d+\.\d+\.\d+\.\d+/.test(sent.summary)) {
        return json({ detail: { detail: "template refused", code: "contains_address" } }, 422);
      }
      return json({ id: "t2", ...sent }, 201);
    }
    if (path === `/v1/engagements/${ENG}/findings`) {
      created = { body: request.postDataJSON(), headers: request.headers() };
      return json({ id: MADE }, 201);
    }
    if (path === `/v1/engagements/${ENG}/assets`) {
      check(url.searchParams.get("scope") === "in_scope", "assets not limited to in scope");
      return json({ items: [{ id: HOST, canonical_identifier: "192.0.2.10", asset_type: "ip", scope_status: "in_scope",
        stored_scope_status: "in_scope", scope_review: "not_required", first_seen: null, last_seen: null, service_count: 1 }],
        next_after: null });
    }
    if (path === `/v1/assets/${HOST}`) {
      return json({ services: [{ id: "s1", protocol: "tcp", port: 443, observations: [
        { id: "o1", artifact_id: "f1", state: "open", locator: "/nmaprun/host[1]/ports/port[2]", parser: "nmap_xml" }] }] });
    }
    if (path === `/v1/engagements/${ENG}/artifacts`) {
      return json([{ id: NOTE, display_name: "TLS check note", state: "accepted", media_type: "text/plain" }]);
    }
    return json({ detail: "not found" }, 404);
  });

  await page.goto(`${BASE}/engagements/${ENG}/findings?org=${ORG}`);
  await page.getByRole("link", { name: "New finding" }).click();
  await page.getByRole("heading", { name: "New finding" }).waitFor();
  check((await page.getByTestId("draft-state").innerText()).includes("needing evidence"), "evidence state not shown");
  // Templates fill the wording only, and saving one refuses client addresses.
  await page.getByLabel("Start from a template (optional)").selectOption("t1");
  check((await page.getByLabel("Title").inputValue()) === "Weak SSH ciphers", "template title not applied");
  check((await page.getByLabel("CWE (optional, e.g. CWE-327)").inputValue()) === "CWE-326", "template CWE not applied");
  await page.getByLabel("What was found, and why it matters").fill("Host 192.0.2.10 offers CBC ciphers.");
  await page.getByRole("button", { name: "Save this wording as a template" }).click();
  await page.getByTestId("template-note").getByText("cannot contain IP addresses").waitFor();
  await page.getByLabel("What was found, and why it matters").fill("The SSH service offers CBC and SHA-1 MACs.");
  await page.getByRole("button", { name: "Save this wording as a template" }).click();
  await page.getByTestId("template-note").getByText('Saved "Weak SSH ciphers" as a template.').waitFor();
  check(savedTemplates.length === 2 && savedTemplates[1].cwe === "CWE-326", "template body wrong");
  await page.getByLabel("Title").fill("Legacy TLS accepted on the gateway");
  await page.getByLabel("Category").selectOption("encryption");
  await page.getByLabel("What was found, and why it matters").fill("TLS 1.0 and 1.1 are accepted.");
  await page.getByLabel("CWE (optional, e.g. CWE-327)").fill("cwe-327");
  await page.getByLabel("Asset", { exact: true }).selectOption(HOST);
  await page.getByRole("button", { name: "Add asset" }).click();
  await page.locator('[data-instance="192.0.2.10"]').getByLabel("Service").selectOption("s1");
  await page.getByLabel(/Cite scan result 443\/tcp: open/).check();
  await page.getByLabel("File or note").selectOption(NOTE);
  await page.getByLabel("Where in it (line, section or page)").fill("lines 3-5");
  await page.getByRole("button", { name: "Add evidence" }).click();
  await page.getByLabel("Relation of TLS check note — lines 3-5").selectOption("context");
  check((await page.getByTestId("draft-state").innerText()).includes("candidate"), "candidate state not shown");
  for (const problem of await audit(page, "new finding")) failures.push(problem);
  await page.getByRole("button", { name: "Save draft finding" }).click();
  await page.waitForURL(`**/findings/${MADE}**`);

  const body = created?.body ?? {};
  check(created?.headers["idempotency-key"]?.startsWith("finding-"), "no idempotency key");
  check(body.title === "Legacy TLS accepted on the gateway" && body.category === "encryption", "fields not sent");
  check(body.cwe === "CWE-327", `CWE not normalized: ${body.cwe}`);
  check(JSON.stringify(body.instances) === JSON.stringify([{ asset_id: HOST, service_id: "s1" }]), "instance wrong");
  check(body.evidence?.length === 2, "evidence not sent");
  check(body.evidence?.[0].observation_id === "o1" && body.evidence?.[0].locator === "/nmaprun/host[1]/ports/port[2]"
    && body.evidence?.[0].relation === "supports", "observation not cited with its own locator");
  check(body.evidence?.[1].artifact_id === NOTE && body.evidence?.[1].locator === "lines 3-5"
    && body.evidence?.[1].relation === "context", "note evidence wrong");
  check(!("status" in body), "a draft must not send a status");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: a finding is drafted from in-scope assets with cited evidence and never asks to be confirmed");
