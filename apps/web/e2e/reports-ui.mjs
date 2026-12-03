// End-to-end check of report snapshots and exports against `next start`, API mocked.
// Usage: node e2e/reports-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const PORT = 3990;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const NOSCOPE = "00000000-0000-4000-8000-0000000000e2";
const CSRF = "c".repeat(43);
const LEAD = ["read_organization", "read_engagement_draft", "create_report_snapshot", "read_reports"];
const REVIEWER = ["read_organization", "read_reports"];
const snap = (revision) => ({ id: `s${revision}`, engagement_id: ENG, revision, schema_version: "pn.report-snapshot.v1",
  scope_revision: 2, content_sha256: String(revision).repeat(64), created_by: "u1", created_at: "2026-12-03T09:00:00Z" });
const state = { snapshots: [snap(1)] };
const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };
const server = spawn("npx", ["next", "start", "--hostname", "127.0.0.1", "--port", String(PORT)], {
  stdio: "ignore", env: { ...process.env, NEXT_TELEMETRY_DISABLED: "1" }, detached: true });
const stopServer = () => { try { process.kill(-server.pid, "SIGTERM"); } catch {} };
process.on("exit", stopServer);
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(BASE)).ok) break; } catch {} await sleep(500); }
  const browser = await chromium.launch();
  let permissions = LEAD;
  const exportsAsked = [];
  const context = await browser.newContext({ acceptDownloads: true });
  await context.addCookies([{ name: "__Host-pn-csrf", value: CSRF, domain: "127.0.0.1", path: "/", secure: true }]);
  const page = await context.newPage();
  await page.route("**/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
    if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions }]);
    if (path === `/v1/engagements/${NOSCOPE}/report-snapshots` && request.method() === "POST") {
      return json({ detail: { detail: "snapshot refused", code: "scope_never_approved" } }, 409);
    }
    if (path.endsWith("/report-snapshots") && request.method() === "POST") {
      check(request.headers()["x-csrf-token"] === CSRF, "snapshot without CSRF");
      const made = snap(state.snapshots.length + 1);
      state.snapshots.unshift(made);
      return json(made, 201);
    }
    if (path.endsWith("/report-snapshots")) return json(path.includes(NOSCOPE) ? [] : state.snapshots);
    const exported = path.match(/^\/v1\/report-snapshots\/([^/]+)\/exports\/(.+)$/);
    if (exported) {
      exportsAsked.push({ name: exported[2], org: request.headers()["x-organization-id"] });
      return route.fulfill({ status: 200, contentType: "text/csv", body: "finding_id\r\n",
        headers: { "Content-Disposition": "attachment" } });
    }
    return json({ detail: "not found" }, 404);
  });

  await page.goto(`${BASE}/engagements/${ENG}/reports?org=${ORG}`);
  await page.getByRole("heading", { name: "Snapshot revision 1" }).waitFor();
  check(await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Reports" }).isVisible(), "nav");
  await page.getByRole("button", { name: "Take snapshot now" }).click();
  await page.getByText("Snapshot revision 2 taken.").waitFor();
  check((await page.locator("[data-snapshot]").first().getAttribute("data-snapshot")) === "2", "newest not first");
  const saved = page.waitForEvent("download");
  await page.locator('[data-snapshot="1"]').getByRole("button", { name: "Remediation tracker (CSV)" }).click();
  const file = await saved;
  check(file.suggestedFilename() === "remediation-r1.csv", `filename ${file.suggestedFilename()}`);
  check(exportsAsked[0]?.name === "remediation.csv" && exportsAsked[0]?.org === ORG, "export lacks tenant header");

  await page.goto(`${BASE}/engagements/${NOSCOPE}/reports?org=${ORG}`);
  await page.getByText("No snapshots yet.").waitFor();
  await page.getByRole("button", { name: "Take snapshot now" }).click();
  await page.getByText("No scope revision was ever approved").waitFor();

  permissions = REVIEWER;
  await page.goto(`${BASE}/engagements/${ENG}/reports?org=${ORG}`);
  await page.getByRole("heading", { name: "Snapshot revision 1" }).waitFor();
  check((await page.getByRole("button", { name: "Take snapshot now" }).count()) === 0, "reviewer can take snapshots");
  await browser.close();
} finally { stopServer(); }
if (failures.length) { console.error("FAIL:\n  " + failures.join("\n  ")); process.exit(1); }
console.log("PASS: reports page takes snapshots and downloads exports generated from them");
