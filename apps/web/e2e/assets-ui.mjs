// Tier 1: the asset inventory and scope review, against `next start` with a mocked API.
// Usage: node e2e/assets-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3991;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const HOST = "00000000-0000-4000-8000-0000000000a1";
const OUTSIDE = "00000000-0000-4000-8000-0000000000a2";
const CSRF = "c".repeat(43);
const LEAD = ["read_organization", "read_engagement_draft", "read_inventory", "review_scope", "read_artifact"];

const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };
const summary = (id, ip, scope, review, services) => ({ id, canonical_identifier: ip, asset_type: "ip",
  scope_status: scope, stored_scope_status: scope, scope_review: review, first_seen: "2026-12-01T10:00:00Z",
  last_seen: "2026-12-02T10:00:00Z", service_count: services });
let outsideReview = "pending";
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
    const url = new URL(request.url());
    const path = url.pathname;
    const json = (body, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
    if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions: LEAD }]);
    if (request.method() === "POST") posts.push({ path, body: request.postDataJSON() });
    if (path === `/v1/engagements/${ENG}/assets`) {
      const all = [summary(HOST, "192.0.2.10", "in_scope", "not_required", 2),
        summary(OUTSIDE, "198.51.100.20", "out_of_scope", outsideReview, 1)];
      const scope = url.searchParams.get("scope");
      const review = url.searchParams.get("review");
      return json({ items: all.filter((a) => (!scope || a.scope_status === scope)
        && (!review || a.scope_review === review)), next_after: null });
    }
    if (path === `/v1/assets/${HOST}`) {
      return json({ ...summary(HOST, "192.0.2.10", "in_scope", "not_required", 2), scope_revision_id: null,
        services: [
          { id: "s1", protocol: "tcp", port: 443, current_observation_id: "o1", usable_evidence: true,
            labels: [{ name: "https", product: "Example Web", version: "2.4", observation_ids: ["o1"] },
              { name: "https", product: "Other Proxy", version: "1.9", observation_ids: ["o2"] }],
            observations: [{ id: "o1", artifact_id: "f1", source_observation_id: "x", parser: "nmap_xml",
              parser_version: "1", state: "open", observed_at: "2026-12-01T10:00:00Z", locator: "/h/1" }] },
          { id: "s2", protocol: "tcp", port: 22, current_observation_id: null, usable_evidence: false,
            labels: [], observations: [] },
        ],
        aliases: [{ alias_type: "hostname", alias: "files.example.test", confidence: "medium", artifact_id: "f1", locator: "/h" }],
        relationships: [] });
    }
    if (path === `/v1/assets/${OUTSIDE}`) {
      return json({ ...summary(OUTSIDE, "198.51.100.20", "out_of_scope", outsideReview, 1), scope_revision_id: null,
        services: [], aliases: [], relationships: [] });
    }
    if (path === `/v1/assets/${OUTSIDE}/scope-review`) {
      outsideReview = "acknowledged";
      return json(summary(OUTSIDE, "198.51.100.20", "out_of_scope", outsideReview, 1));
    }
    return json({ detail: "not found" }, 404);
  });

  // The list, with the shell's Assets link and the review flag.
  await page.goto(`${BASE}/engagements/${ENG}/assets?org=${ORG}`);
  await page.getByRole("heading", { name: "Assets" }).waitFor();
  check(await page.getByRole("link", { name: "Assets" }).first().isVisible(), "no Assets link in the menu");
  check((await page.locator("tr[data-asset]").count()) === 2, "both assets not listed");
  check((await page.locator(`tr[data-asset="${OUTSIDE}"]`).innerText()).includes("review needed"), "review flag missing");
  await page.getByLabel("Scope").selectOption("in_scope");
  await page.waitForFunction(() => document.querySelectorAll("tr[data-asset]").length === 1);
  check((await page.locator("tr[data-asset]").getAttribute("data-scope")) === "in_scope", "scope filter not applied");
  for (const problem of await audit(page, "assets list")) failures.push(problem);

  // The in-scope host: services, conflicting labels, revoked-only evidence.
  await page.getByRole("link", { name: "192.0.2.10" }).click();
  await page.getByRole("heading", { name: "192.0.2.10" }).waitFor();
  check(await page.getByText("identified differently by different scans").isVisible(), "label conflict not shown");
  check((await page.locator('tr[data-service="tcp/443"]').innerText()).includes("Example Web 2.4 / https Other Proxy 1.9"),
    "service labels not shown");
  check(await page.getByTestId("no-usable-evidence").isVisible(), "revoked-only service not flagged");
  check(!(await page.getByRole("button", { name: /Acknowledge/ }).isVisible()), "in-scope asset offered a review");
  for (const problem of await audit(page, "asset detail")) failures.push(problem);

  // The out-of-scope host: acknowledging records review and never widens scope.
  await page.goto(`${BASE}/assets/${OUTSIDE}?org=${ORG}`);
  await page.getByRole("button", { name: "Acknowledge out-of-scope asset" }).click();
  await page.getByText("Review recorded. The asset stays outside the scope.").waitFor();
  check(posts.some((p) => p.path === `/v1/assets/${OUTSIDE}/scope-review` && p.body.decision === "acknowledged"),
    "review not sent");
  check((await page.getByTestId("asset-scope").innerText()).includes("reviewed"), "reviewed state not shown");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: asset inventory lists and filters scope, shows services and conflicts, and records out-of-scope reviews");
