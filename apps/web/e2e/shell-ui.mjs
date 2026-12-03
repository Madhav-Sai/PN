// End-to-end check of the application shell against `next start`, API mocked in the
// browser. Usage: node e2e/shell-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3998;
const BASE = `http://127.0.0.1:${PORT}`;
const LEAD_ORG = "00000000-0000-4000-8000-00000000000a";
const ANALYST_ORG = "00000000-0000-4000-8000-00000000000b";
const UNKNOWN_ORG = "00000000-0000-4000-8000-00000000000c";
const ENG = "00000000-0000-4000-8000-0000000000e1";

const organizations = [
  { id: LEAD_ORG, name: "Acme Assessments", role: "lead",
    permissions: ["read_organization", "read_findings", "read_checks", "read_artifact"] },
  { id: ANALYST_ORG, name: "Beta Consulting", role: "analyst", permissions: ["read_organization"] },
];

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
  let signedIn = true;
  const tenantCalls = [];

  async function newPage(options = {}) {
    const context = await browser.newContext(options);
    const page = await context.newPage();
    await page.route("**/v1/**", async (route) => {
      const url = new URL(route.request().url());
      const json = (body, status = 200) =>
        route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
      if (!signedIn) return json({ detail: "not authenticated" }, 401);
      if (url.pathname === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
      if (url.pathname === "/v1/organizations") return json(organizations);
      tenantCalls.push(url.pathname);
      if (url.pathname === `/v1/engagements/${ENG}/findings`) return json([]);
      if (url.pathname === `/v1/engagements/${ENG}/coverage`) {
        return json({ checks: { total: 0, applicable: 0, assessed: 0, completion: "N/A", by_status: {} },
          by_category: {}, in_scope_assets: 0, assessed_assets: 0, asset_completion: "N/A", catalog: "c",
          na_awaiting_approval: 0, excluded: { out_of_scope_assets: 0, other_catalog_versions: 0 }, limits: [],
          limits_truncated: false });
      }
      return json({ detail: "not found" }, 404);
    });
    return page;
  }

  // Choosing and switching organizations.
  let page = await newPage();
  await page.goto(`${BASE}/`);
  await page.getByRole("heading", { name: "Choose an organization" }).waitFor();
  await page.getByRole("link", { name: "Beta Consulting" }).click();
  await page.getByRole("heading", { name: "Beta Consulting" }).waitFor();
  check(page.url().includes(`org=${ANALYST_ORG}`), "choosing did not set ?org=");
  check(await page.getByText("analyst", { exact: true }).isVisible(), "role not shown");
  await page.getByLabel("Organization").selectOption(LEAD_ORG);
  await page.getByRole("heading", { name: "Acme Assessments" }).waitFor();
  check(page.url().endsWith(`/?org=${LEAD_ORG}`), `switch did not go to the overview: ${page.url()}`);

  // Permission-aware navigation inside an engagement.
  await page.goto(`${BASE}/engagements/${ENG}/findings?org=${LEAD_ORG}`);
  await page.getByRole("heading", { name: "Findings" }).waitFor();
  const nav = page.getByRole("navigation", { name: "Main" });
  check(await nav.getByRole("link", { name: "Coverage" }).isVisible(), "lead lacks Coverage link");
  check((await nav.getByRole("link", { name: "Findings" }).getAttribute("aria-current")) === "page",
    "current page not marked");

  // The analyst's deep link explains itself and calls nothing.
  tenantCalls.length = 0;
  await page.goto(`${BASE}/engagements/${ENG}/findings?org=${ANALYST_ORG}`);
  await page.getByText("cannot open this page").waitFor();
  check(tenantCalls.length === 0, `forbidden page called the API: ${tenantCalls}`);
  check((await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Findings" }).count()) === 0,
    "analyst sees a Findings link");

  // A deep link without ?org= asks for an organization instead of a blank page.
  await page.goto(`${BASE}/engagements/${ENG}/findings`);
  await page.getByText("Choose an organization above to open this page.").waitFor();

  // A session that ends mid-use: the next API call's 401 is shown as such. Let the
  // page finish its own requests first, so the 401 comes from the click, not from a
  // request already in flight (which would remove the navigation before the click).
  await page.goto(`${BASE}/engagements/${ENG}/findings?org=${LEAD_ORG}`);
  await page.getByRole("heading", { name: "Findings" }).waitFor();
  await page.waitForLoadState("networkidle");
  const coverageLink = page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Coverage" });
  await coverageLink.waitFor();
  signedIn = false;
  await coverageLink.click();
  await page.getByText("Your session has ended").waitFor();
  signedIn = true;

  // Unknown organization and an ended session.
  await page.goto(`${BASE}/?org=${UNKNOWN_ORG}`);
  await page.getByText("not available to you").waitFor();
  signedIn = false;
  await page.goto(`${BASE}/?org=${LEAD_ORG}`);
  await page.getByText("Your session has ended").waitFor();
  check((await page.getByRole("link", { name: "Sign in again" }).getAttribute("href")) === "/v1/auth/login",
    "sign-in link wrong");
  signedIn = true;

  // Keyboard: the first Tab reaches the skip link, which moves focus to the content.
  await page.goto(`${BASE}/?org=${LEAD_ORG}`);
  for (const problem of await audit(page, "overview")) failures.push(problem);
  await page.getByRole("heading", { name: "Acme Assessments" }).waitFor();
  await page.keyboard.press("Tab");
  check(await page.evaluate(() => document.activeElement?.textContent === "Skip to content"),
    "skip link is not first");
  await page.keyboard.press("Enter");
  check(await page.evaluate(() => document.activeElement?.id === "content"), "skip link did not focus content");
  await page.context().close();

  // Phone width: the menu collapses behind a button and nothing scrolls sideways.
  page = await newPage({ viewport: { width: 375, height: 740 } });
  await page.goto(`${BASE}/engagements/${ENG}/coverage?org=${LEAD_ORG}`);
  await page.getByRole("heading", { name: "Coverage" }).waitFor();
  const menu = page.getByRole("button", { name: "Menu" });
  check((await menu.getAttribute("aria-expanded")) === "false", "menu starts open");
  check(!(await page.getByRole("navigation", { name: "Main" }).isVisible()), "nav visible while collapsed");
  await menu.click();
  check((await menu.getAttribute("aria-expanded")) === "true", "menu did not open");
  check(await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Findings" }).isVisible(),
    "opened menu lacks links");
  check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    "page scrolls sideways at phone width");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: shell selects organizations, filters navigation by role and works by keyboard and on phones");
