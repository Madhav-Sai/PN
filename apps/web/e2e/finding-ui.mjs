// End-to-end check of finding review and severity against `next start`, with a
// stateful API fake in the browser. Usage: node e2e/finding-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3993;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const CSRF = "c".repeat(43);
const SCORED = "00000000-0000-4000-8000-0000000000f1";
const LEGACY = "00000000-0000-4000-8000-0000000000f2";
const OPEN = "00000000-0000-4000-8000-0000000000f3";
const CLOSED = "00000000-0000-4000-8000-0000000000f4";
const LEAD = ["read_organization", "read_engagement_draft", "read_findings", "draft_finding", "read_artifact"];
const REVIEWER = ["read_organization", "read_findings", "review_findings", "read_artifact"];
const VECTOR = "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N";
const WHY = "Reachable from the internet; downgrade needs an on-path attacker";
// What the server would compute for the vectors this test sends.
const SCORES = { [VECTOR]: ["5.9", "medium"], "CVSS:3.1/AV:A/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:N": ["7.3", "high"] };

const finding = (id, overrides) => ({
  id, engagement_id: ENG, title: `Finding ${id.slice(-2)}`, category: "encryption", summary: "Legacy TLS accepted.",
  cwe: "CWE-327", origin: "analyst", status: "candidate", uncertainty: "medium", reviewed_by: null,
  review_reason: null, reviewed_at: null, revision: 2, created_by: "u-lead", created_at: "2026-12-01T10:00:00Z",
  duplicate_of: null, cvss_version: null, cvss_vector: null, cvss_score: null, cvss_severity: null,
  cvss_rationale: null, cvss_calculator: null,
  instances: [{ id: "i1", asset_id: "asset-1", service_id: "service-1", instance_status: "unknown" }],
  evidence: [
    { id: "e1", artifact_id: "a1", observation_id: "o1", locator: "/observations/0", relation: "supports", note: null },
    { id: "e2", artifact_id: "a1", observation_id: "o2", locator: "/observations/3", relation: "contradicts", note: "banner differs" },
  ],
  conflicts: { supporting: 1, contradicting: 1, has_conflicts: true,
    service_label_conflicts: [{ service_id: "service-1", labels: [{ name: "https" }, { name: "http" }] }],
    advisory_bases: [] },
  ...overrides,
});
const scored = (vector, rationale) => ({ cvss_version: "3.1", cvss_vector: vector, cvss_score: SCORES[vector][0],
  cvss_severity: SCORES[vector][1], cvss_rationale: rationale, cvss_calculator: "pn-cvss31-1" });
const state = {
  [SCORED]: finding(SCORED, scored(VECTOR, WHY)),
  [LEGACY]: finding(LEGACY, { ...scored(VECTOR, null), cvss_calculator: null }),
  [OPEN]: finding(OPEN, { conflicts: { supporting: 1, contradicting: 0, has_conflicts: false,
    service_label_conflicts: [], advisory_bases: [] }, evidence: [] }),
  [CLOSED]: finding(CLOSED, { status: "rejected", review_reason: "Not reproducible on retest", reviewed_at: "2026-12-02T09:00:00Z" }),
};
const history = {};
const snapshot = (f) => ({ revision: f.revision, status: f.status, changed_by: "u-lead", changed_at: "2026-12-02T10:00:00Z",
  snapshot: { finding: { review_reason: f.review_reason, cvss_vector: f.cvss_vector, cvss_score: f.cvss_score,
    cvss_rationale: f.cvss_rationale } } });
for (const f of Object.values(state)) history[f.id] = [{ ...snapshot(f), revision: 1, status: "candidate",
  snapshot: { finding: {} } }, snapshot(f)];
const posts = [];
let refuseNext = null;
const retests = { [SCORED]: [] };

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
  let permissions = LEAD;
  let me = "u-lead";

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
      if (path === "/v1/me") return json({ id: me, display_name: "Someone" });
      if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions }]);
      if (path === `/v1/engagements/${ENG}/findings`) {
        const status = url.searchParams.get("status");
        posts.push({ path, query: url.search });
        return json(Object.values(state).filter((f) => !status || f.status === status)
          .map(({ evidence, instances, conflicts, ...rest }) => ({ ...rest, evidence: [], instances: [], conflicts: null })));
      }
      if (path === `/v1/engagements/${ENG}/artifacts`) return json([{ id: "a1", display_name: "retest-scan.xml" }]);
      const retestPath = path.match(/^\/v1\/retests\/([^/]+)\/(evidence|decision)$/);
      if (retestPath) {
        const body = request.postDataJSON();
        posts.push({ path, body, csrf: request.headers()["x-csrf-token"] });
        const round = retests[SCORED].find((r) => r.id === retestPath[1]);
        if (retestPath[2] === "evidence") {
          round.evidence.push({ id: `e${round.evidence.length}`, artifact_id: body.artifact_id, locator: body.locator,
            relation: body.relation });
          return json({ id: "link" }, 201);
        }
        if (["fixed", "partially_fixed", "still_open"].includes(body.disposition) && !round.evidence.length) {
          return json({ detail: { detail: "retest refused", code: "evidence_required" } }, 409);
        }
        Object.assign(round, { status: "completed", disposition: body.disposition, reason: body.reason });
        return json({ status: "completed" });
      }
      const one = path.match(/^\/v1\/findings\/([^/]+)(\/[a-z]+)?$/);
      const current = one && state[one[1]];
      if (!current) return json({ detail: "finding unavailable" }, 404);
      if (!one[2]) return json(current);
      if (one[2] === "/revisions") return json(history[current.id]);
      if (one[2] === "/retests" && request.method() === "GET") return json(retests[current.id] ?? []);
      if (one[2] === "/retests") {
        const list = (retests[current.id] ??= []);
        list.push({ id: `rt${list.length + 1}`, round: list.length + 1, status: "scheduled", scheduled_for: null,
          disposition: null, reason: null, decided_at: null, evidence: [] });
        return json({ id: `rt${list.length}` }, 201);
      }
      const body = request.postDataJSON();
      posts.push({ path, body, csrf: request.headers()["x-csrf-token"] });
      if (refuseNext) {
        const [status, code] = refuseNext;
        refuseNext = null;
        return json({ detail: { detail: "refused", code } }, status);
      }
      if (one[2] === "/cvss") {
        const next = { ...current, revision: current.revision + 1,
          ...(body.vector ? scored(body.vector, body.rationale)
            : { cvss_version: null, cvss_vector: null, cvss_score: null, cvss_severity: null,
              cvss_rationale: body.rationale, cvss_calculator: null }) };
        state[current.id] = next;
        history[current.id].push(snapshot(next));
        return json(next);
      }
      if (one[2] === "/review") {
        const status = { confirm: "confirmed", reject: "rejected", needs_evidence: "needs_evidence" }[body.decision];
        const next = { ...current, status, review_reason: body.reason, revision: current.revision + 1 };
        state[current.id] = next;
        history[current.id].push(snapshot(next));
        return json(next);
      }
      return json({ detail: "not found" }, 404);
    });
    return page;
  }

  // A scored finding: the score, every metric in words, the rationale and the calculator.
  let page = await newPage();
  await page.goto(`${BASE}/findings/${SCORED}?org=${ORG}`);
  await page.getByRole("heading", { name: "Severity" }).waitFor();
  for (const problem of await audit(page, "severity")) failures.push(problem);
  const score = await page.getByTestId("score").innerText();
  check(score.includes("5.9 (medium)") && score.includes("pn-cvss31-1"), `score line: ${score}`);
  const metrics = await page.getByTestId("metrics").innerText();
  for (const needed of ["Attack vector", "Network", "Attack complexity", "High", "Confidentiality impact"]) {
    check(metrics.includes(needed), `metrics lack ${needed}`);
  }
  check((await page.getByTestId("rationale").innerText()) === WHY, "rationale not shown");
  check(await page.getByText("not business priority").isVisible(), "CVSS not distinguished from priority");
  // Evidence and contradiction, in words.
  check((await page.getByTestId("evidence-counts").innerText()) === "1 supporting · 1 contradicting · 0 context",
    "evidence counts wrong");
  const conflicts = await page.getByTestId("conflicts").innerText();
  check(conflicts.includes("1 evidence item contradicts") && conflicts.includes("https vs http"), `conflicts: ${conflicts}`);
  check((await page.locator("tr[data-relation=contradicts]").innerText()).includes("Contradicts"), "relation wording");

  // Changing the score: every metric and a rationale are needed; the server computes it.
  const save = page.getByRole("button", { name: "Save score" });
  check(await save.isDisabled(), "save enabled without a rationale");
  await page.getByLabel("Attack vector").selectOption("A");
  await page.getByLabel("Attack complexity").selectOption("L");
  await page.getByLabel("Privileges required").selectOption("L");
  await page.getByLabel("Integrity impact").selectOption("H");
  await page.getByLabel(/^Rationale/).fill("too short");
  check(await save.isDisabled(), "save enabled with a too-short rationale");
  await page.getByLabel(/^Rationale/).fill("Only reachable from the server VLAN; writes need a login");
  await save.click();
  await page.getByText("Score saved.").waitFor();
  const sent = posts.find((p) => p.path.endsWith("/cvss"));
  check(sent?.body.vector === "CVSS:3.1/AV:A/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:N", `vector sent: ${sent?.body.vector}`);
  check(sent?.body.revision === 2 && sent?.csrf === CSRF, "score lacks revision or CSRF");
  check(!("cvss_score" in (sent?.body ?? {})), "the client sent a score");
  check((await page.getByTestId("score").innerText()).includes("7.3 (high)"), "new score not shown");
  check((await page.getByTestId("history").innerText()).includes("scored 7.3: Only reachable from the server VLAN"),
    "score change not in history");

  // A stale view is refused in words, and the current state is reloaded.
  refuseNext = [409, "stale_revision"];
  await page.getByLabel(/^Rationale/).fill("Second opinion on the metrics");
  await page.getByRole("button", { name: "Clear score" }).click();
  await page.getByText("Someone changed this finding after you loaded it").waitFor();
  check((await page.getByTestId("score").innerText()).includes("7.3"), "refused clear changed the shown score");

  // Clearing needs a reason too.
  const clear = page.getByRole("button", { name: "Clear score" });
  await page.getByLabel(/^Rationale/).fill("");
  check(await clear.isDisabled(), "clear enabled without a reason");
  await page.getByLabel(/^Rationale/).fill("Not enough context to score this yet");
  await clear.click();
  await page.getByText("Score cleared.").waitFor();
  check(await page.getByTestId("unscored").isVisible(), "cleared score still shown");
  check((await page.getByTestId("unscored").innerText()).includes("never guessed"), "unscored wording");
  check((await page.getByTestId("history").innerText()).includes("score cleared: Not enough context to score this yet"),
    "clearing reason not in history");

  // A score from before rationales were required says so; a rejected finding is not scored.
  await page.goto(`${BASE}/findings/${LEGACY}?org=${ORG}`);
  await page.getByTestId("rationale").waitFor();
  check((await page.getByTestId("rationale").innerText()).startsWith("None recorded"), "missing rationale hidden");
  await page.goto(`${BASE}/findings/${CLOSED}?org=${ORG}`);
  await page.getByRole("heading", { name: "Severity" }).waitFor();
  check((await page.getByRole("button", { name: "Save score" }).count()) === 0, "closed finding offers scoring");
  check((await page.getByRole("button", { name: "Record decision" }).count()) === 0, "lead sees review form");

  // The list: severity in words and a server-side status filter.
  await page.goto(`${BASE}/engagements/${ENG}/findings?org=${ORG}`);
  await page.getByRole("heading", { name: "Findings" }).waitFor();
  check((await page.locator(`tr[data-finding="${LEGACY}"] [data-testid=severity-cell]`).innerText()) === "5.9 medium",
    "list severity wrong");
  check((await page.locator(`tr[data-finding="${OPEN}"] [data-testid=severity-cell]`).innerText()) === "not scored",
    "list unscored wording");
  await page.getByLabel("Status").selectOption("rejected");
  await page.waitForFunction(() => document.querySelectorAll("tr[data-finding]").length === 1, null,
    { timeout: 5000 }).catch(() => {});
  check((await page.locator("tr[data-finding]").count()) === 1, "filter not applied");
  check((await page.locator(`tr[data-finding="${CLOSED}"]`).count()) === 1, "filtered row missing");
  check(posts.some((p) => p.query === "?status=rejected"), "filter not sent to the server");
  await page.context().close();

  // Reviewer: no scoring; decisions need a reason; refusals in words; decided is final.
  permissions = REVIEWER;
  me = "u-rev";
  page = await newPage();
  await page.goto(`${BASE}/findings/${OPEN}?org=${ORG}`);
  await page.getByRole("button", { name: "Record decision" }).waitFor();
  check((await page.getByRole("button", { name: "Save score" }).count()) === 0, "reviewer can score");
  const record = page.getByRole("button", { name: "Record decision" });
  check(await record.isDisabled(), "decision enabled without a reason");
  refuseNext = [422, "confirmation_requirements_unmet"];
  await page.getByLabel("Reason").fill("Configuration export reviewed");
  await record.click();
  await page.getByText("It cannot be confirmed yet").waitFor();
  await page.getByLabel("Decision").selectOption("needs_evidence");
  await page.getByLabel("Reason").fill("Need the running configuration");
  await record.click();
  await page.getByText("Decision recorded.").waitFor();
  check((await page.getByTestId("status-line").innerText()).includes("needs evidence"), "status not reloaded");
  // Retest: the lead's evidence is required for "fixed"; the reviewer closes the round.
  state[SCORED] = { ...state[SCORED], status: "confirmed" };
  await page.goto(`${BASE}/findings/${SCORED}?org=${ORG}`);
  const retest = page.getByTestId("retests");
  await retest.waitFor();
  check((await retest.getByRole("button", { name: "Schedule a retest" }).count()) === 0, "reviewer can schedule");
  await page.context().close();
  permissions = LEAD;
  me = "u-lead";
  page = await newPage();
  await page.goto(`${BASE}/findings/${SCORED}?org=${ORG}`);
  await page.getByTestId("retests").getByRole("button", { name: "Schedule a retest" }).click();
  await page.getByText("Retest scheduled.").waitFor();
  await page.getByLabel("Artifact").selectOption("a1");
  await page.getByLabel("Locator").fill("/observations/0");
  await page.getByRole("button", { name: "Link evidence" }).click();
  await page.getByText("Evidence linked.").waitFor();
  check(posts.some((p) => p.path.endsWith("/evidence") && p.body.relation === "shows_fixed" && p.csrf === CSRF),
    "evidence not sent");
  await page.context().close();
  permissions = REVIEWER;
  me = "u-rev";
  page = await newPage();
  await page.goto(`${BASE}/findings/${SCORED}?org=${ORG}`);
  await page.getByLabel("Reason (recorded)").fill("Retest scan shows TLS 1.2+ only");
  await page.getByRole("button", { name: "Close retest" }).click();
  await page.getByText("Retest closed.").waitFor();
  check((await page.locator('[data-round="1"]').innerText()).includes("fixed — Retest scan shows TLS 1.2+ only"),
    "closed round not shown");
  check((await page.getByTestId("status-line").innerText()).includes("confirmed"), "finding status changed");
  await page.goto(`${BASE}/findings/${CLOSED}?org=${ORG}`);
  await page.getByText("This finding is decided (rejected).").waitFor();
  check((await page.getByText("Not reproducible on retest").count()) >= 1, "review reason not shown");
  await page.context().close();

  // Phone width.
  permissions = LEAD;
  me = "u-lead";
  page = await newPage({ viewport: { width: 375, height: 740 } });
  await page.goto(`${BASE}/findings/${SCORED}?org=${ORG}`);
  await page.getByRole("heading", { name: "Severity" }).waitFor();
  check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "finding scrolls sideways");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: finding review shows evidence, contradictions, status history and the CVSS score with its rationale");
