// Tier 1: the checks workflow against `next start` with a mocked API that enforces
// the server's rules (evidence before an assessed outcome, reasons, versions).
// Usage: node e2e/checks-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3992;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const HOST = "00000000-0000-4000-8000-0000000000a1";
const CSRF = "c".repeat(43);
const LEAD = ["read_organization", "read_engagement_draft", "read_checks", "manage_checks", "read_inventory", "read_artifact"];
const REVIEWER = ["read_organization", "read_checks", "approve_not_applicable"];

const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };
let permissions = LEAD;
let synced = false;
const evidence = new Set();
const checks = [
  { id: "c1", check_id: "NET-TLS-001", asset_id: HOST, service_id: "s1", asset: "192.0.2.10", status: "pending",
    rationale: null, version: 1, na_approved_by: null, title: "Legacy TLS versions", category: "encryption",
    objective: "Find legacy TLS", limitations: "Configuration only" },
  { id: "c2", check_id: "NET-SEG-001", asset_id: null, service_id: null, asset: null, status: "pending",
    rationale: null, version: 1, na_approved_by: null, title: "Network segmentation", category: "segmentation",
    objective: "Review segmentation", limitations: "Design documents only" },
];
const posts = [];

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
    const path = new URL(request.url()).pathname;
    const json = (body, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    const refuse = (code, status = 422) => json({ detail: { detail: "refused", code } }, status);
    if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
    if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions }]);
    const body = request.method() === "POST" ? request.postDataJSON() ?? {} : {};
    if (request.method() === "POST") posts.push({ path, body });
    if (path === `/v1/engagements/${ENG}/checks/sync`) { synced = true; return json({ created: 2, catalog: "x", catalog_sha256: "y" }); }
    if (path === `/v1/engagements/${ENG}/checks`) return json(synced ? checks : []);
    if (path === `/v1/assets/${HOST}`) {
      return json({ services: [{ id: "s1", protocol: "tcp", port: 443, observations: [
        { id: "o1", artifact_id: "f1", state: "open", locator: "/nmaprun/host[1]", parser: "nmap_xml" }] }] });
    }
    if (path === `/v1/engagements/${ENG}/artifacts`) return json([]);
    const match = path.match(/^\/v1\/checks\/(c\d)\/(status|evidence|na-approval)$/);
    if (match) {
      const item = checks.find((c) => c.id === match[1]);
      if (match[2] === "evidence") { evidence.add(item.id); return json({ id: "ev1" }, 201); }
      if (body.version !== item.version) return refuse("stale_version", 409);
      if (match[2] === "na-approval") { item.na_approved_by = "u2"; item.version += 1; return json(item); }
      if (["blocked", "inconclusive", "not_applicable"].includes(body.status)
        && (!body.rationale || body.rationale.length < 10)) return refuse("rationale_required");
      if (["pass", "fail", "partial", "inconclusive"].includes(body.status) && !evidence.has(item.id)) {
        return refuse("evidence_required");
      }
      Object.assign(item, { status: body.status, rationale: body.rationale ?? null, version: item.version + 1 });
      return json(item);
    }
    return json({ detail: "not found" }, 404);
  });

  await page.goto(`${BASE}/engagements/${ENG}/checks?org=${ORG}`);
  await page.getByText("No checks yet").waitFor();
  await page.getByRole("button", { name: "Plan checks from the methodology" }).click();
  await page.getByText("2 new check(s) planned from the methodology.").waitFor();
  const tls = page.locator('li[data-check="c1"]');
  check((await tls.innerText()).includes("Legacy TLS versions") && (await tls.innerText()).includes("192.0.2.10"),
    "check title and asset not shown");
  for (const problem of await audit(page, "checks list")) failures.push(problem);

  // A pass without evidence is refused with a plain reason; then evidence, then pass.
  await tls.getByRole("button", { name: "Record result" }).click();
  await tls.getByLabel("Outcome").selectOption("pass");
  await tls.getByRole("button", { name: "Save result" }).click();
  await tls.getByText("Attach evidence first: this outcome must rest on cited evidence.").waitFor();
  await tls.getByLabel(/Scan result 443\/tcp: open/).check();
  await tls.getByRole("button", { name: "Attach" }).click();
  await tls.getByText("Evidence attached.").waitFor();
  check(posts.some((p) => p.path === "/v1/checks/c1/evidence" && p.body.observation_id === "o1"
    && p.body.locator === "/nmaprun/host[1]"), "observation evidence not sent with its own locator");
  // The row stays open after attaching; save the pass now that evidence exists.
  await tls.getByLabel("Outcome").selectOption("pass");
  await tls.getByRole("button", { name: "Save result" }).click();
  await page.waitForFunction(() => document.querySelector('li[data-check="c1"]')?.dataset.status === "pass");

  // Not applicable needs a reason, then a reviewer approves it.
  const seg = page.locator('li[data-check="c2"]');
  await seg.getByRole("button", { name: "Record result" }).click();
  await seg.getByLabel("Outcome").selectOption("not_applicable");
  await seg.getByLabel("Reason (required)").fill("Single flat test network, nothing to segment");
  await seg.getByRole("button", { name: "Save result" }).click();
  await page.waitForFunction(() => document.querySelector('li[data-check="c2"]')?.dataset.status === "not_applicable");
  check((await page.locator('li[data-check="c2"]').innerText()).includes("awaiting reviewer approval"), "approval wait not shown");

  permissions = REVIEWER;
  await page.reload();
  const pending = page.locator('li[data-check="c2"]');
  await pending.getByRole("button", { name: "Approve not applicable" }).click();
  await page.waitForFunction(() => !document.querySelector('li[data-check="c2"]')?.innerText.includes("awaiting"));
  check(!(await page.getByRole("button", { name: "Plan checks from the methodology" }).isVisible()), "reviewer offered planning");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: checks are planned, need evidence or reasons before an outcome, and not-applicable waits for a reviewer");
