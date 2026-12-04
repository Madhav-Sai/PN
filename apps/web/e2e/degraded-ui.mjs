// H-13: degraded states and keyboard use, against `next start` with a mocked API.
// The database is down, then the evidence store is full: every failure must reach the
// user as an accessible alert in plain words, never a blank page or a raw error, and
// the whole flow must work with the keyboard alone.
// Usage: node e2e/degraded-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3989;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const CSRF = "c".repeat(43);
const LEAD = ["read_organization", "read_engagement_draft", "upload_artifact", "read_artifact",
  "import_artifact", "redact_artifact", "download_artifact", "read_findings", "read_checks", "read_runs"];

const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };
// "down" | "full" | "ok": what the fake API does to evidence calls.
let mode = "down";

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
    if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
    if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions: LEAD }]);
    if (mode === "down") {
      // The API's answer when PostgreSQL is unreachable (H-01).
      return json({ detail: "database unavailable", code: "database_unavailable" }, 503);
    }
    if (path === `/v1/engagements/${ENG}/artifacts` && request.method() === "GET") return json([]);
    if (path === `/v1/engagements/${ENG}/artifacts` && request.method() === "POST") {
      // The API's answer when the evidence store is full (H-07).
      return json({ detail: "evidence storage is full", code: "storage_full" }, 507);
    }
    return json({ detail: "not found" }, 404);
  });

  // 1. Database down: a plain, accessible alert instead of an empty page.
  await page.goto(`${BASE}/engagements/${ENG}/evidence?org=${ORG}`);
  const alert = page.getByRole("alert");
  await alert.first().waitFor();
  const said = (await alert.allInnerTexts()).join(" ");
  check(said.includes("The database is not reachable right now"), `database alert: ${said}`);
  check(!said.includes("503") && !said.includes("database_unavailable"), "raw error shown");
  for (const problem of await audit(page, "degraded: database down")) failures.push(problem);

  // 2. Recovery, then a full evidence store, with the keyboard only.
  mode = "full";
  await page.reload();
  await page.getByRole("heading", { name: "Evidence", exact: true }).waitFor();
  // The first Tab reaches the skip link, which is visible when focused and works.
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  check(await skip.evaluate((el) => el === document.activeElement), "first Tab is not the skip link");
  check(await skip.isVisible(), "focused skip link is not visible");
  await page.keyboard.press("Enter");
  check(await page.evaluate(() => location.hash === "#content"), "skip link did not move to the content");
  // Choose a file, then reach the Upload button by Tab alone and press it.
  await page.getByLabel("File", { exact: true }).setInputFiles({
    name: "scan.xml", mimeType: "application/xml", buffer: Buffer.from("<nmaprun/>") });
  const upload = page.getByRole("button", { name: "Upload" });
  let reached = false;
  for (let i = 0; i < 40 && !reached; i++) {
    await page.keyboard.press("Tab");
    reached = await upload.evaluate((el) => el === document.activeElement);
  }
  check(reached, "the Upload button cannot be reached with Tab");
  const outline = await upload.evaluate((el) => getComputedStyle(el).outlineStyle);
  check(outline !== "none", "the focused button shows no focus outline");
  await page.keyboard.press("Enter");
  await page.getByText("Evidence storage is full").waitFor();
  const full = (await page.getByRole("alert").allInnerTexts()).join(" ");
  check(full.includes("Nothing was stored"), `storage alert: ${full}`);
  for (const problem of await audit(page, "degraded: storage full")) failures.push(problem);
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: database-down and storage-full states are plain accessible alerts, and the upload flow works by keyboard alone");
