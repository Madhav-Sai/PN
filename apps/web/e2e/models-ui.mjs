// End-to-end check of the model and budget status page against `next start`, with
// the API mocked in the browser. Usage: node e2e/models-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3991;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const LEAD = ["read_organization", "read_engagement_draft", "read_ai_status"];
const CLOUD_REASON = "Cloud model providers are disabled in this release. None is configured.";

const healthy = {
  mode: "model", mode_reason: "Model-assisted work uses the local model.",
  cloud: { enabled: false, reason: CLOUD_REASON },
  local: { provider: "ollama", model: "llama3.1:8b", endpoint: "http://127.0.0.1:11434", state: "ok",
    detail: "model llama3.1:8b available", latency_ms: 12, checked_at: "2026-12-03T10:00:00Z" },
  budget: { month: "2026-12", limit_inr: "250.00", committed_inr: "12.3400", reserved_inr: "1.5000",
    available_inr: "236.1600" },
  usage: [
    { provider: "ollama", model: "llama3.1:8b", local: true, mode: "model", outcome: "ok", requests: 41,
      input_tokens: 52000, output_tokens: 8100, cost_inr: "0.0000", cost_basis: "none" },
    { provider: "none", model: "none", local: true, mode: "rule_only", outcome: "ollama_unavailable", requests: 3,
      input_tokens: 0, output_tokens: 0, cost_inr: "0.0000", cost_basis: "none" },
    { provider: "historical", model: "fixture", local: false, mode: "rule_only", outcome: "length", requests: 1,
      input_tokens: 24, output_tokens: 12, cost_inr: "0.1500", cost_basis: "estimate" },
    { provider: "historical", model: "fixture", local: false, mode: "rule_only", outcome: "length", requests: 1,
      input_tokens: 24, output_tokens: 12, cost_inr: "0.1200", cost_basis: "actual" },
  ],
};
const down = { ...healthy, mode: "rule_only", mode_reason: "The local model is not usable: connection failed.",
  local: { ...healthy.local, state: "unreachable", detail: "connection failed", latency_ms: 3000 } };
const none = { ...healthy, mode: "rule_only", mode_reason: "No local model is configured.", local: null,
  budget: { month: "2026-12", limit_inr: "0.00", committed_inr: "0", reserved_inr: "0", available_inr: "0" },
  usage: [] };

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
  let status = healthy;
  let permissions = LEAD;
  let calls = 0;
  const writes = [];
  async function newPage(options = {}) {
    const page = await (await browser.newContext(options)).newPage();
    await page.route("**/v1/**", async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      const json = (body, code = 200) =>
        route.fulfill({ status: code, contentType: "application/json", body: JSON.stringify(body) });
      if (request.method() !== "GET") writes.push(path);
      if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
      if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions }]);
      if (path === "/v1/ai/status") {
        calls += 1;
        return json(status);
      }
      return json({ detail: "not found" }, 404);
    });
    return page;
  }

  let page = await newPage();
  await page.goto(`${BASE}/settings/models?org=${ORG}`);
  await page.getByRole("heading", { name: "Models and budget" }).waitFor();
  check(await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Models and budget" }).isVisible(),
    "nav item missing");
  for (const problem of await audit(page, "models")) failures.push(problem);
  check((await page.getByTestId("mode").getAttribute("data-mode")) === "model", "mode not shown");
  // Cloud is off, said in words, and nothing on the page can turn it on.
  check((await page.getByTestId("cloud").innerText()).startsWith("Disabled."), "cloud not shown as disabled");
  check((await page.locator("main input, main select, main textarea").count()) === 0, "the page has a setting control");
  check((await page.locator("main").getByRole("button").filter({ hasText: /cloud|enable/i }).count()) === 0, "a cloud switch exists");
  // Health and the server's budget figures, unchanged.
  const local = await page.getByTestId("local").innerText();
  check(local.includes("Available") && local.includes("llama3.1:8b") && local.includes("12 ms"), `local: ${local}`);
  const budget = await page.getByTestId("budget").innerText();
  for (const value of ["₹250.00", "₹12.3400", "₹1.5000", "₹236.1600"]) {
    check(budget.includes(value), `budget lacks ${value}`);
  }
  check(await page.getByRole("heading", { name: "Budget for 2026-12" }).isVisible(), "month not shown");
  const usage = await page.getByTestId("usage").innerText();
  check(usage.includes("41") && usage.includes("52000 / 8100") && usage.includes("rule-only")
    && usage.includes("ollama unavailable"), `usage: ${usage}`);
  check(usage.includes("₹0.1500 (estimated)") && usage.includes("₹0.1200 (actual)"), "usage lost the cost basis");
  // Checking again asks the server; the page never writes.
  const before = calls;
  await page.getByRole("button", { name: "Check again" }).click();
  await page.getByRole("button", { name: "Check again" }).waitFor();
  check(calls === before + 1, "check again did not ask the server");

  // A local model that is down: rule-only, and no cloud fallback.
  status = down;
  await page.getByRole("button", { name: "Check again" }).click();
  await page.locator('[data-mode="rule_only"]').waitFor();
  const mode = await page.getByTestId("mode").innerText();
  check(mode.includes("connection failed") && mode.includes("nothing switches to the cloud"), `mode: ${mode}`);
  check((await page.getByTestId("local").getAttribute("data-state")) === "unreachable", "health state");

  // Nothing configured and no budget.
  status = none;
  await page.goto(`${BASE}/settings/models?org=${ORG}`);
  await page.getByTestId("local-missing").waitFor();
  check(await page.getByTestId("no-budget").isVisible(), "zero budget not explained");
  check(await page.getByText("No model use this month.").isVisible(), "empty usage");

  // Without the permission: no link, an explanation, no call.
  permissions = ["read_organization"];
  calls = 0;
  await page.goto(`${BASE}/settings/models?org=${ORG}`);
  await page.getByText("cannot open this page").waitFor();
  check(calls === 0, "forbidden page called the API");
  check((await page.getByRole("link", { name: "Models and budget" }).count()) === 0, "nav shown without permission");
  permissions = LEAD;
  status = healthy;
  await page.context().close();

  page = await newPage({ viewport: { width: 375, height: 740 } });
  await page.goto(`${BASE}/settings/models?org=${ORG}`);
  await page.getByTestId("usage").waitFor();
  check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "page scrolls sideways");
  check(writes.length === 0, `the page wrote: ${writes}`);
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: model page shows cloud disabled, local health, the server's budget and usage, and changes nothing");
