// End-to-end check of the coverage matrix and limits against `next start`, with the
// API mocked in the browser. Usage: node e2e/coverage-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3992;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const EMPTY = "00000000-0000-4000-8000-0000000000e2";
const PERMISSIONS = ["read_organization", "read_engagement_draft", "read_checks", "read_findings"];

const block = (counts, applicable, assessed, completion) => ({
  total: Object.values(counts).reduce((a, b) => a + b, 0), applicable, assessed, completion,
  by_status: { pass: 0, fail: 0, partial: 0, blocked: 0, pending: 0, not_applicable: 0, ...counts },
});
// Deliberately odd numbers (2 of 3 is 66.6% from the server, which rounds down; a
// client rounding to nearest would say 67%) so any client arithmetic would show.
const report = {
  checks: block({ pass: 1, fail: 1, blocked: 1, not_applicable: 1 }, 3, 2, "66.6%"),
  by_category: {
    encryption: block({ pass: 3, fail: 1, partial: 1, pending: 1 }, 6, 4, "66.6%"),
    segmentation: block({ not_applicable: 1 }, 0, 0, "N/A"),
    services: block({ pass: 2, fail: 1, blocked: 2, pending: 2 }, 7, 3, "42.8%"),
  },
  in_scope_assets: 3, assessed_assets: 2, asset_completion: "66.6%", catalog: "pn-network-review 1.0.0",
  na_awaiting_approval: 1, excluded: { out_of_scope_assets: 4, other_catalog_versions: 1 },
  limits: [
    { id: "l1", check_id: "NET-SVC-002", title: "Management services exposed", category: "services",
      asset_id: "asset-1", status: "blocked", rationale: "Host unreachable from the jump box",
      limitation: "Cannot see services filtered from the vantage point." },
    { id: "l2", check_id: "NET-SEG-001", title: "Segmentation between zones", category: "segmentation",
      asset_id: null, status: "not_applicable_unapproved", rationale: "Single flat lab network",
      limitation: "Relies on supplied diagrams." },
  ],
  limits_truncated: true,
};
const empty = { ...report, checks: block({}, 0, 0, "N/A"), by_category: {}, in_scope_assets: 0, assessed_assets: 0,
  asset_completion: "N/A", na_awaiting_approval: 0, excluded: { out_of_scope_assets: 0, other_catalog_versions: 0 },
  limits: [], limits_truncated: false };

const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };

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
  async function newPage(options = {}) {
    const page = await (await browser.newContext(options)).newPage();
    await page.route("**/v1/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      const json = (body, status = 200) =>
        route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
      if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
      if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions: PERMISSIONS }]);
      if (path === `/v1/engagements/${ENG}/coverage`) return json(report);
      if (path === `/v1/engagements/${EMPTY}/coverage`) return json(empty);
      return json({ detail: "not found" }, 404);
    });
    return page;
  }

  let page = await newPage();
  await page.goto(`${BASE}/engagements/${ENG}/coverage?org=${ORG}`);
  await page.getByRole("heading", { name: "Matrix" }).waitFor();
  for (const problem of await audit(page, "coverage")) failures.push(problem);
  // The headline numbers are the server's, unchanged.
  check((await page.getByTestId("completion").innerText()) === "66.6%", "completion not the server's");
  check((await page.getByTestId("assessed").innerText()) === "2 of 3", "assessed count wrong");
  check((await page.getByTestId("assets").innerText()).startsWith("2 of 3 in scope (66.6%)"), "asset line wrong");

  // Every matrix cell is the server's count, per category and in total.
  const cell = (category, attribute) =>
    page.locator(`tr[data-category="${category}"] [${attribute}]`).innerText();
  for (const [name, data] of Object.entries(report.by_category)) {
    const label = name.replaceAll("_", " ");
    for (const status of Object.keys(data.by_status)) {
      check((await cell(label, `data-status="${status}"`)) === String(data.by_status[status]), `${name}/${status}`);
    }
    check((await cell(label, "data-applicable")) === String(data.applicable), `${name} applicable`);
  }
  check((await cell("segmentation", "data-completion")) === "N/A (nothing applicable)", "N/A shown as a number");
  check((await cell("services", "data-completion")) === "42.8%", "category completion not the server's");
  check((await cell("All checks", 'data-status="blocked"')) === "1", "total blocked wrong");
  check((await cell("All checks", "data-completion")) === "66.6%", "total completion wrong");
  check((await page.getByTestId("na-awaiting").innerText()).includes("1 not-applicable check awaiting"),
    "awaiting approval not explained");

  // No fake progress: no bars, meters or spinners stand in for the numbers.
  check((await page.locator("progress, meter, [role=progressbar]").count()) === 0, "a progress bar is shown");

  // Limits: what was excluded and every open item, with its reason and the catalog limitation.
  const exclusions = await page.getByTestId("exclusions").innerText();
  check(exclusions.includes("4 checks on assets no longer in scope are not counted"), "out-of-scope exclusion");
  check(exclusions.includes("1 check from other catalog versions is not counted"), "catalog exclusion");
  const blocked = await page.locator('[data-limit="l1"]').innerText();
  for (const needed of ["Management services exposed", "NET-SVC-002", "Blocked", "asset-1",
    "Host unreachable from the jump box", "Cannot see services filtered"]) {
    check(blocked.includes(needed), `blocked limit lacks ${needed}`);
  }
  const awaiting = await page.locator('[data-limit="l2"]').innerText();
  check(awaiting.includes("awaiting reviewer approval") && awaiting.includes("engagement-wide"), "NA limit wording");
  check((await page.getByTestId("limits-truncated").innerText()).includes("first 2 open items"), "truncation not said");

  // Nothing applicable reads N/A, never 0% or 100%.
  await page.goto(`${BASE}/engagements/${EMPTY}/coverage?org=${ORG}`);
  await page.getByRole("heading", { name: "Matrix" }).waitFor();
  check((await page.getByTestId("completion").innerText()) === "N/A", "empty coverage not N/A");
  check(await page.getByText("No blocked, partial, inconclusive or unapproved not-applicable checks.").isVisible(), "empty limits");
  check(await page.getByRole("columnheader", { name: "Not assessed" }).first().isVisible(), "pending is not labelled not assessed");
  await page.context().close();

  page = await newPage({ viewport: { width: 375, height: 740 } });
  await page.goto(`${BASE}/engagements/${ENG}/coverage?org=${ORG}`);
  await page.getByRole("heading", { name: "Matrix" }).waitFor();
  check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "coverage scrolls sideways");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: coverage matrix and limits show the server's counts, exclusions and open items, with no fake progress");
