// End-to-end check of the dashboard, the engagement wizard and scope activation,
// against `next start` with a stateful API fake in the browser.
// Usage: node e2e/engagement-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3997;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const CSRF = "c".repeat(43);
const ACTIVE = "00000000-0000-4000-8000-0000000000e1";
const DRAFT = "00000000-0000-4000-8000-0000000000e2";
const NEW = "00000000-0000-4000-8000-0000000000e3";
const STOPPED = "00000000-0000-4000-8000-0000000000e4";
const LEAD_PERMISSIONS = ["read_organization", "create_engagement_draft", "read_engagement_draft",
  "create_scope_draft", "read_scope_draft", "decide_scope", "read_findings", "read_checks"];

const rules = (reference) => ({
  authorization_reference: reference, emergency_contact: "Synthetic lead", client_authorizer: "Synthetic client CISO", authorization_signed_at: "2026-11-01T00:00:00Z",
  starts_at: "2026-12-01T00:00:00Z", expires_at: "2027-01-01T00:00:00Z",
  targets: ["192.0.2.0/28"], exclusions: [], allowed_activities: ["evidence_import", "local_analysis"],
  classification: "confidential", retention_days: 90,
});
const revision = (engagement, number, status, reference) => ({
  id: `rev-${engagement.slice(-2)}-${number}`, engagement_id: engagement, revision: number,
  rules: rules(reference), rules_hash: "ab".repeat(32), status, created_at: "2026-12-01T09:00:00Z",
  approved_by: status === "approved" ? "u1" : null, approved_at: status === "approved" ? "2026-12-01T10:00:00Z" : null,
  revoked_by: null, revoked_at: null,
});
const engagement = (id, name) => ({ id, name, assessment_type: "network", status: "draft", version: 1,
  created_at: "2026-12-01T08:00:00Z", stopped_at: null, stop_reason: null });

const state = {
  engagements: { [ACTIVE]: engagement(ACTIVE, "Gateway review"), [DRAFT]: engagement(DRAFT, "Branch office"),
    [STOPPED]: { ...engagement(STOPPED, "Paused site"), status: "stopped" } },
  revisions: { [ACTIVE]: [revision(ACTIVE, 1, "approved", "SOW-1")], [DRAFT]: [revision(DRAFT, 1, "draft", "SOW-2")],
    [STOPPED]: [revision(STOPPED, 1, "approved", "SOW-3")] },
};
// The server's verdict, as authorized_scope() gives it: a stopped engagement's approved
// revision stays "approved" in the history but is not in force.
function verdict(id) {
  const approved = (state.revisions[id] ?? []).find((r) => r.status === "approved");
  if (state.engagements[id].status === "stopped") return { in_force: null, not_in_force_reason: "engagement_stopped" };
  if (!approved) return { in_force: null, not_in_force_reason: "scope_unapproved" };
  return { in_force: { revision: approved.revision, starts_at: approved.rules.starts_at,
    expires_at: approved.rules.expires_at }, not_in_force_reason: null };
}
const posts = [];

function listItem(id) {
  const history = state.revisions[id] ?? [];
  const latest = history[history.length - 1] ?? null;
  const { in_force } = verdict(id);
  return { ...state.engagements[id], scope: {
    latest_revision: latest?.revision ?? null, latest_status: latest?.status ?? null,
    in_force_revision: in_force?.revision ?? null, in_force_until: in_force?.expires_at ?? null } };
}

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
  let permissions = LEAD_PERMISSIONS;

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
      if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
      if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions }]);
      if (request.method() === "POST") {
        posts.push({ path, body: request.postDataJSON?.() ?? null, headers: request.headers() });
      }
      if (path === "/v1/inbox") {
        return json({ total: 3, items: [
          { kind: "scope_draft", count: 1, engagement_id: DRAFT, engagement_name: "Branch office" },
          { kind: "deletion", count: 2, engagement_id: null, engagement_name: null },
        ] });
      }
      if (path === "/v1/dashboard") {
        return json({
          findings_by_status: { confirmed: 3, candidate: 2 },
          confirmed_by_severity: { high: 2, critical: 1 },
          engagements: [
            { engagement_id: ACTIVE, name: "Active", status: "active", applicable_checks: 4,
              assessed_checks: 1, open_findings: 2, confirmed_findings: 3 },
          ],
        });
      }
      if (path === "/v1/engagements" && request.method() === "GET") {
        return json(Object.keys(state.engagements).map(listItem));
      }
      if (path === "/v1/engagements" && request.method() === "POST") {
        state.engagements[NEW] = engagement(NEW, request.postDataJSON().name);
        state.revisions[NEW] = [];
        return json(state.engagements[NEW], 201);
      }
      const scope = path.match(/^\/v1\/engagements\/([^/]+)\/scope-revisions$/);
      if (scope && request.method() === "POST") {
        const history = state.revisions[scope[1]];
        const created = { ...revision(scope[1], history.length + 1, "draft", "x"), rules: request.postDataJSON() };
        history.push(created);
        return json(created, 201);
      }
      if (scope) return json([...state.revisions[scope[1]]].reverse());
      const one = path.match(/^\/v1\/engagements\/([^/]+)$/);
      if (one) return json({ ...state.engagements[one[1]], ...verdict(one[1]) });
      const approval = path.match(/^\/v1\/scope-revisions\/([^/]+)\/approval$/);
      if (approval) {
        const history = Object.values(state.revisions).find((h) => h.some((r) => r.id === approval[1]));
        for (const r of history ?? []) {
          if (r.status === "approved") r.status = "revoked";
          if (r.id === approval[1]) Object.assign(r, { status: "approved", approved_at: "2026-12-02T10:00:00Z" });
        }
        return json({});
      }
      return json({ detail: "not found" }, 404);
    });
    return page;
  }

  // Dashboard: authorized and draft-only scopes read differently, in words.
  let page = await newPage();
  await page.goto(`${BASE}/?org=${ORG}`);
  await page.getByRole("heading", { name: "Engagements" }).waitFor();
  await page.getByTestId("chart-coverage").waitFor();
  // Charts print their numbers; severity reads worst first whatever order the server sent.
  const severity = await page.getByTestId("chart-severity").locator("th").allInnerTexts();
  check(severity.join(",").toLowerCase() === "critical,high", `severity order: ${severity}`);
  check((await page.getByTestId("chart-status").innerText()).toLowerCase().includes("candidate\t2"), "status counts missing");
  check((await page.getByTestId("chart-coverage").innerText()).includes("1/4 (25%)"), "coverage share missing");
  const active = page.locator(`tr[data-engagement="${ACTIVE}"] [data-scope]`);
  const draft = page.locator(`tr[data-engagement="${DRAFT}"] [data-scope]`);
  for (const problem of await audit(page, "dashboard")) failures.push(problem);
  check((await active.getAttribute("data-scope")) === "active", "active scope not marked");
  check((await active.innerText()).startsWith("Authorized: revision 1"), "active scope wording");
  check((await draft.getAttribute("data-scope")) === "draft", "draft scope not marked");
  check((await draft.innerText()).includes("nothing is authorized"), "draft wording");
  check((await page.getByTestId("engagement-counts").innerText()).includes("1 with an authorized scope in force, 1 with a scope draft"),
    `counts wrong: ${await page.getByTestId("engagement-counts").innerText()}`);

  // Inbox: the badge counts what waits on this role and each entry links to where it is decided.
  await page.getByTestId("inbox-link").getByText("3").waitFor();
  await page.getByTestId("inbox-link").click();
  await page.getByRole("heading", { name: "Inbox" }).waitFor();
  await page.getByTestId("inbox-items").waitFor();
  for (const problem of await audit(page, "inbox")) failures.push(problem);
  const draftLink = page.locator('li[data-kind="scope_draft"] a');
  check((await draftLink.innerText()).includes("1 scope drafts waiting for approval in Branch office"), "inbox draft wording");
  check((await draftLink.getAttribute("href")) === `/engagements/${DRAFT}?org=${ORG}`, "inbox draft link");
  check((await page.locator('li[data-kind="deletion"] a').getAttribute("href")) === `/settings/organization?org=${ORG}`, "inbox deletion link");
  await page.goto(`${BASE}/?org=${ORG}`);
  await page.getByRole("heading", { name: "Engagements" }).waitFor();

  // Wizard: draft, then scope draft; saving never approves.
  await page.getByRole("link", { name: "New engagement" }).click();
  await page.getByLabel("Engagement name").fill("Synthetic data centre");
  await page.getByRole("button", { name: "Create draft" }).click();
  await page.getByLabel("In scope (one per line: IP, CIDR, hostname or URL)").fill("192.0.2.0/28\n2001:db8::20");
  await page.getByLabel("Exclusions (one per line)").fill("192.0.2.11");
  await page.getByLabel("Authorization reference (contract or letter ID)").fill("SOW-2026-17");
  await page.getByLabel("Emergency contact").fill("Synthetic lead, +00 0000");
  await page.getByLabel("Signed by (client name and role)").fill("Synthetic client CISO");
  await page.getByLabel("AI processing the client allows").selectOption("none");
  await page.getByRole("button", { name: "Save scope draft" }).click();
  await page.getByRole("heading", { name: "Scope draft awaiting approval" }).waitFor();
  check(page.url().includes(`/engagements/${NEW}?org=${ORG}`), `wizard did not land on the engagement: ${page.url()}`);
  const create = posts.find((p) => p.path === "/v1/engagements");
  const saved = posts.find((p) => p.path === `/v1/engagements/${NEW}/scope-revisions`);
  check(create?.headers["idempotency-key"]?.startsWith("engagement-"), "create lacks an idempotency key");
  check(create?.headers["x-csrf-token"] === CSRF, "create lacks CSRF");
  check(saved?.headers["idempotency-key"]?.startsWith("scope-"), "scope lacks an idempotency key");
  check(JSON.stringify(saved?.body.targets) === JSON.stringify(["192.0.2.0/28", "2001:db8::20"]), "targets not split");
  check(saved?.body.exclusions?.[0] === "192.0.2.11", "exclusions not sent");
  check(/Z$/.test(saved?.body.starts_at ?? "") && /Z$/.test(saved?.body.expires_at ?? ""), "window not sent as UTC");
  check(saved?.body.client_authorizer === "Synthetic client CISO", "signatory not sent");
  check(/Z$/.test(saved?.body.authorization_signed_at ?? ""), "signing time not sent as UTC");
  check(saved?.body.ai_processing === "none", "AI processing choice not sent");
  check(!posts.some((p) => p.path.endsWith("/approval")), "saving the draft approved it");
  check(await page.getByText("Nothing is authorized for this engagement.").isVisible(), "draft shown as authorized");

  // Activation is a separate, confirmed step.
  const approve = page.getByRole("button", { name: "Approve and activate revision 1" });
  check(await approve.isDisabled(), "approve enabled before confirmation");
  await page.getByLabel(/covers exactly these targets/).check();
  await approve.click();
  await page.getByText("In force: revision 1").waitFor();
  check(posts.filter((p) => p.path.endsWith("/approval")).length === 1, "approval not sent exactly once");
  check(!(await page.getByRole("heading", { name: "Scope draft awaiting approval" }).isVisible()), "draft still pending");

  // An approved revision under a stop is not shown as in force (the server decides).
  await page.goto(`${BASE}/engagements/${STOPPED}?org=${ORG}`);
  await page.getByText("Nothing is authorized for this engagement.").waitFor();
  check((await page.getByTestId("not-in-force").innerText()).includes("approved but not in force: the engagement is stopped"),
    "stopped engagement shown as in force");
  check((await page.getByText(/In force: revision/).count()) === 0, "stopped engagement says In force");
  // A new revision for an existing engagement goes straight to the scope step.
  await page.getByRole("link", { name: "Draft a new scope revision" }).click();
  await page.getByRole("heading", { name: "New scope revision" }).waitFor();
  await page.getByLabel("In scope (one per line: IP, CIDR, hostname or URL)").waitFor();

  // A role that may read but not decide sees no activation control.
  permissions = LEAD_PERMISSIONS.filter((p) => p !== "decide_scope");
  await page.goto(`${BASE}/engagements/${DRAFT}?org=${ORG}`);
  await page.getByText("A lead must approve this draft.").waitFor();
  check((await page.getByRole("button", { name: /Approve and activate/ }).count()) === 0, "approve shown without permission");
  permissions = LEAD_PERMISSIONS;
  await page.context().close();

  // Phone width: the wizard fits.
  page = await newPage({ viewport: { width: 375, height: 740 } });
  await page.goto(`${BASE}/engagements/new?org=${ORG}`);
  await page.getByLabel("Engagement name").waitFor();
  check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "wizard scrolls sideways");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: dashboard and wizard keep scope drafts visibly separate from approved, active scope");
