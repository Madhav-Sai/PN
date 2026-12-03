// End-to-end check of live run activity and stop controls against `next start`,
// with a stateful API fake in the browser. Usage: node e2e/run-ui.mjs (after build).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3996;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const RUN = "00000000-0000-4000-8000-0000000000f1";
const CSRF = "c".repeat(43);
const LEAD = ["read_organization", "read_engagement_draft", "read_runs", "control_engagement"];

const state = {
  run: { id: RUN, engagement_id: ENG, state: "running", state_reason: "coordinator started", purpose: "generate",
    version: 2, scope_revision: 1, created_at: "2026-12-02T09:00:00Z", updated_at: "2026-12-02T09:00:00Z",
    tasks: { queued: 1, completed: 2 } },
  blocked: [],
  events: [],
  stale: false, // The next control is refused as stale (someone else changed the run).
  eventsDown: false,
};
let sequence = 0;
function event(objectType, from, to, reason) {
  sequence += 1;
  state.events.push({ id: `100.${sequence}`, object_type: objectType, object_id: RUN, from_state: from, to_state: to,
    reason, version: sequence, at: "2026-12-02T09:00:00Z" });
}
event("run", null, "created", null);
event("run", "created", "running", "coordinator started");
event("task", "queued", "running", "worker leased");
const detail = () => ({ ...state.run, blocked: [...(state.run.state === "paused" ? ["run_paused"] : []), ...state.blocked] });
const tasks = [
  { id: "t1", task_type: "analyse_import", state: "completed", state_reason: "done", version: 3, scope_revision: 1,
    created_at: "2026-12-02T09:00:00Z", updated_at: "2026-12-02T09:01:00Z" },
];
function move(to, reason) {
  event("run", state.run.state, to, reason);
  state.run = { ...state.run, state: to, state_reason: reason, version: state.run.version + 1 };
}

const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };
const posts = [];
const cursors = [];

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
  let permissions = LEAD;

  async function newPage(options = {}) {
    const context = await browser.newContext(options);
    await context.addCookies([{ name: "__Host-pn-csrf", value: CSRF, domain: "127.0.0.1", path: "/", secure: true }]);
    const page = await context.newPage();
    await page.route("**/v1/**", async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      const json = (body, status = 200) =>
        route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
      if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
      if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions }]);
      if (path === `/v1/runs/${RUN}/events`) {
        if (state.eventsDown) return route.abort("connectionreset");
        const after = request.headers()["last-event-id"] ?? null;
        cursors.push(after);
        const start = after ? state.events.findIndex((e) => e.id === after) + 1 : 0;
        const body = ["retry: 300\n\n", ...state.events.slice(start).map(({ id, ...data }) =>
          `id: ${id}\nevent: ${data.object_type}\ndata: ${JSON.stringify(data)}\n\n`)].join("");
        return route.fulfill({ status: 200, contentType: "text/event-stream", body });
      }
      if (path === `/v1/runs/${RUN}`) return json(detail());
      if (path === `/v1/runs/${RUN}/tasks`) return json(tasks);
      if (path === `/v1/engagements/${ENG}/runs`) return json([state.run]);
      const control = path.match(/^\/v1\/runs\/[^/]+\/(pause|resume|cancel)$/);
      if (control) {
        const body = request.postDataJSON();
        posts.push({ action: control[1], body, csrf: request.headers()["x-csrf-token"] });
        if (state.stale || body.expected_version !== state.run.version) {
          state.stale = false;
          return json({ detail: "stale_run_version", run: detail() }, 409);
        }
        move({ pause: "paused", resume: "running", cancel: "cancelled" }[control[1]], body.reason);
        return json(detail());
      }
      if (path === `/v1/engagements/${ENG}/stop`) {
        posts.push({ action: "stop", body: request.postDataJSON(), csrf: request.headers()["x-csrf-token"] });
        state.blocked = ["engagement_stopped"];
        return json({ id: ENG, status: "stopped" });
      }
      return json({ detail: "not found" }, 404);
    });
    return page;
  }

  let page = await newPage();
  await page.goto(`${BASE}/runs/${RUN}?org=${ORG}`);
  await page.getByRole("heading", { name: "Run: generate" }).waitFor();
  await page.getByTestId("blocked-none").waitFor();
  for (const problem of await audit(page, "run")) failures.push(problem);
  const activity = page.getByTestId("activity").locator("li");
  await activity.first().waitFor();
  check((await activity.count()) === 3, `initial events: ${await activity.count()}`);
  check((await activity.first().innerText()).includes("task queued → running"), "newest event not first");

  // Controls need a reason; the request carries the version the user saw and CSRF.
  const pause = page.getByRole("button", { name: "Pause run" });
  check(await pause.isDisabled(), "pause enabled without a reason");
  await page.getByLabel("Reason (recorded in the audit log)").fill("client window closing");
  await pause.click();
  await page.getByRole("button", { name: "Resume run" }).waitFor();
  const paused = posts.find((p) => p.action === "pause");
  check(paused?.body.expected_version === 2 && paused?.body.reason === "client window closing", "pause body wrong");
  check(paused?.csrf === CSRF, "pause lacks CSRF");
  check((await page.getByTestId("blocked").innerText()).includes("The run is paused"), "paused reason not shown");

  // A change made elsewhere arrives through the stream, without reloading the page.
  move("running", "resumed by another lead");
  await page.getByRole("button", { name: "Pause run" }).waitFor({ timeout: 5000 });
  await page.getByText("Last change: resumed by another lead").waitFor();
  const ids = await activity.evaluateAll((items) => items.map((item) => item.getAttribute("data-event")));
  check(new Set(ids).size === ids.length, "duplicate events shown");
  check(ids.length === state.events.length, `events shown ${ids.length} of ${state.events.length}`);
  check(cursors.slice(1).every((c) => c !== null), "a reconnect did not resume from Last-Event-ID");

  // A stop made elsewhere creates no run event; the page still shows it, from the server.
  state.blocked = ["global_stop"];
  await page.getByTestId("blocked").waitFor({ timeout: 8000 });
  check((await page.getByTestId("blocked-none").count()) === 0, "stale 'nothing blocks this run' shown");
  state.blocked = [];
  await page.getByTestId("blocked-none").waitFor({ timeout: 8000 });

  // A stale view is refused; the page shows the server's state, not its guess.
  state.stale = true;
  await page.getByLabel("Reason (recorded in the audit log)").fill("pause again");
  await page.getByRole("button", { name: "Pause run" }).click();
  await page.getByText("Someone changed this run after you loaded it").waitFor();
  check(await page.getByRole("button", { name: "Pause run" }).isVisible(), "stale refusal changed the shown state");

  // Cancelling is irreversible and needs its own confirmation.
  const cancel = page.getByRole("button", { name: "Cancel run" });
  check(await cancel.isDisabled(), "cancel enabled without confirmation");

  // Emergency stop of the engagement, confirmed; the reason appears from the server.
  await page.getByLabel(/Emergency stop the whole engagement/).check();
  await page.getByRole("button", { name: "Stop engagement" }).click();
  await page.getByText("The engagement is stopped.").waitFor();
  check(posts.some((p) => p.action === "stop" && p.body.reason === "pause again" && p.csrf === CSRF), "stop not sent");

  // A lost connection says so and keeps the last state; recovery resumes.
  state.eventsDown = true;
  await page.getByText("Connection lost").waitFor({ timeout: 8000 });
  check(await page.getByRole("heading", { name: "Run: generate" }).isVisible(), "state dropped on lost connection");
  state.eventsDown = false;
  await page.getByText("Live: checked").waitFor({ timeout: 20000 });

  // A role that may read but not control sees no controls.
  permissions = LEAD.filter((p) => p !== "control_engagement");
  await page.goto(`${BASE}/runs/${RUN}?org=${ORG}`);
  await page.getByRole("heading", { name: "Run: generate" }).waitFor();
  check((await page.getByRole("heading", { name: "Controls" }).count()) === 0, "controls shown without permission");
  // A role without read_runs gets an explanation and no run calls.
  permissions = ["read_organization"];
  await page.goto(`${BASE}/runs/${RUN}?org=${ORG}`);
  await page.getByText("cannot open this page").waitFor();
  permissions = LEAD;

  // The runs list links to the run.
  await page.goto(`${BASE}/engagements/${ENG}/runs?org=${ORG}`);
  await page.getByRole("link", { name: "generate" }).waitFor();
  await page.context().close();

  // Phone width: nothing scrolls sideways.
  page = await newPage({ viewport: { width: 375, height: 740 } });
  await page.goto(`${BASE}/runs/${RUN}?org=${ORG}`);
  await page.getByRole("heading", { name: "Run: generate" }).waitFor();
  check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "run page scrolls sideways");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: run page shows server state, live activity, blocked reasons and confirmed stop controls");
