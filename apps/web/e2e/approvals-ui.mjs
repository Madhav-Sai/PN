// End-to-end check of the approval inbox against `next start`, with a stateful API
// fake in the browser. Usage: node e2e/approvals-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3995;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const CSRF = "c".repeat(43);
const REVIEWER = ["read_organization", "decide_approval", "read_findings"];
const HASH = "ab12".repeat(16);

const scope = { revision: 3, status: "approved", targets: ["192.0.2.0/28"], exclusions: ["192.0.2.9"],
  allowed_activities: ["evidence_import"], authorization_reference: "SOW-2026-17",
  starts_at: "2026-12-01T00:00:00Z", expires_at: "2027-01-01T00:00:00Z" };
const approval = (id, overrides) => ({ id, engagement_id: "e1", scope_revision_id: "s3", action: "export_report",
  input_hash: HASH, input_summary: `Export synthetic report snapshot ${id}`, requested_by: "u-lead",
  requested_at: "2026-12-02T08:00:00Z", expires_at: "2026-12-09T08:00:00Z", status: "pending", decided_by: null,
  decided_at: null, reason: null, consumed_at: null, engagement_name: "Gateway review", expired: false, scope, ...overrides });
const state = {
  a1: approval("a1", {}),
  a2: approval("a2", {}), // Expires on the server while the page is open.
  a3: approval("a3", { expired: true }),
  a4: approval("a4", { status: "rejected", reason: "Destination not in the contract", decided_at: "2026-12-02T09:00:00Z" }),
  own: approval("own", {}),
};

const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };
const decisions = [];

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
  let permissions = REVIEWER;

  async function newPage(options = {}) {
    const context = await browser.newContext(options);
    await context.addCookies([{ name: "__Host-pn-csrf", value: CSRF, domain: "127.0.0.1", path: "/", secure: true }]);
    const page = await context.newPage();
    await page.route("**/v1/**", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const path = url.pathname;
      const json = (body, status = 200) =>
        route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
      if (path === "/v1/me") return json({ id: "u-rev", display_name: "Rae Reviewer" });
      if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "reviewer", permissions }]);
      if (path === "/v1/approvals") {
        const limit = Number(url.searchParams.get("limit"));
        const offset = Number(url.searchParams.get("offset") ?? 0);
        check(limit > 0 && limit <= 200, `inbox requested without a page size: ${url.search}`);
        return json(Object.values(state).slice(offset, offset + limit));
      }
      const decision = path.match(/^\/v1\/approvals\/([^/]+)\/decision$/);
      if (decision) {
        const id = decision[1];
        decisions.push({ id, body: request.postDataJSON(), csrf: request.headers()["x-csrf-token"] });
        if (id === "own") return json({ detail: "a requester cannot decide their own approval" }, 403);
        if (id === "a2") {
          state.a2 = { ...state.a2, expired: true };
          return json({ detail: "approval has expired" }, 409);
        }
        const body = request.postDataJSON();
        state[id] = { ...state[id], status: body.decision === "grant" ? "granted" : "rejected", reason: body.reason,
          decided_at: "2026-12-02T10:00:00Z" };
        return json(state[id]);
      }
      const one = path.match(/^\/v1\/approvals\/([^/]+)$/);
      if (one) return json(state[one[1]]);
      return json({ detail: "not found" }, 404);
    });
    return page;
  }

  let page = await newPage();
  await page.goto(`${BASE}/approvals?org=${ORG}`);
  await page.getByRole("heading", { name: "Waiting for a decision (3)" }).waitFor();
  check(await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Approvals" }).isVisible(),
    "reviewer lacks the Approvals link");
  for (const problem of await audit(page, "approvals")) failures.push(problem);
  const a1 = page.locator('[data-approval="a1"]');
  const text = await a1.innerText();
  for (const needed of ["Gateway review", "3 (approved)", "192.0.2.0/28", "192.0.2.9", "SOW-2026-17", HASH,
    "Export synthetic report snapshot a1", "Expires", "evidence import"]) {
    check(text.includes(needed), `card lacks ${needed}`);
  }
  check((await page.locator('[data-approval="a3"]').innerText()).includes("Expired: it can no longer be decided"),
    "expired not stated");
  check((await page.locator('[data-approval="a3"] button').count()) === 0, "expired approval has buttons");
  check((await page.locator('[data-approval="a4"]').innerText()).includes("Reviewer reason: Destination not in the contract"),
    "decision reason not shown");
  check((await page.getByRole("button", { name: /all/i }).count()) === 0, "a bulk decision exists");

  // A decision needs a reason and is sent with CSRF.
  const grant = a1.getByRole("button", { name: "Grant this request" });
  check(await grant.isDisabled(), "grant enabled without a reason");
  await a1.getByLabel(/Reason for your decision/).fill("Matches the signed SOW");
  await grant.click();
  await page.getByRole("heading", { name: "Waiting for a decision (2)" }).waitFor();
  check(decisions[0]?.body.decision === "grant" && decisions[0]?.body.reason === "Matches the signed SOW", "grant body");
  check(decisions[0]?.csrf === CSRF, "grant lacks CSRF");
  check((await page.locator('[data-approval="a1"]').innerText()).includes("Reviewer reason: Matches the signed SOW"),
    "granted card lacks the reason");

  // Expired on the server meanwhile: the refusal is shown with the server's state.
  const a2 = page.locator('[data-approval="a2"]');
  await a2.getByLabel(/Reason for your decision/).fill("ok");
  await a2.getByRole("button", { name: "Reject this request" }).click();
  await page.getByText("Expired: it can no longer be decided").nth(1).waitFor();
  check((await a2.locator("button").count()) === 0, "expired card still offers a decision");

  // The requester's own approval is refused by the server and said so.
  const own = page.locator('[data-approval="own"]');
  await own.getByLabel(/Reason for your decision/).fill("self");
  await own.getByRole("button", { name: "Grant this request" }).click();
  await own.getByText("a requester cannot decide their own approval").waitFor();

  // A superseded scope is called out; a request that expires while the page is open
  // loses its decision controls without a reload.
  state.revoked = approval("revoked", { scope: { ...scope, status: "revoked" } });
  state.soon = approval("soon", { expires_at: new Date(Date.now() + 6000).toISOString() });
  await page.goto(`${BASE}/approvals?org=${ORG}`);
  const soon = page.locator('[data-approval="soon"]');
  await soon.getByRole("button", { name: "Grant this request" }).waitFor();
  check((await page.locator('[data-approval="revoked"]').innerText()).includes("Scope revision 3 is revoked, no longer approved"),
    "revoked scope not called out");
  await soon.getByText("Expired: it can no longer be decided").waitFor({ timeout: 15000 });
  check((await soon.locator("button").count()) === 0, "expired-while-open card still offers a decision");
  delete state.revoked;
  delete state.soon;

  // A role without the permission gets an explanation, not the inbox.
  permissions = ["read_organization"];
  await page.goto(`${BASE}/approvals?org=${ORG}`);
  await page.getByText("cannot open this page").waitFor();
  permissions = REVIEWER;
  await page.context().close();

  page = await newPage({ viewport: { width: 375, height: 740 } });
  await page.goto(`${BASE}/approvals?org=${ORG}`);
  await page.getByRole("heading", { name: "Approvals", exact: true }).waitFor();
  check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "inbox scrolls sideways");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: approval inbox shows exact scope, input, expiry and reasons, one decision at a time");
