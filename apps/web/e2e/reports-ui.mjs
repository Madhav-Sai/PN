// End-to-end check of report snapshots and exports against `next start`, API mocked.
// Usage: node e2e/reports-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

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
const state = { snapshots: [snap(1)], narratives: [], modelUp: true, releases: [] };
const releases = [];
const narrative = { id: "n1", snapshot_id: "s1", provider: "mock", model: "llama3.1:8b", prompt_version: "narrative.v1",
  invalid_paragraphs: 1, content_sha256: "9".repeat(64), created_by: "u1", created_at: "2026-12-03T10:00:00Z",
  content: { schema: "narrative-draft.v1", sections: [{ heading: "Summary", paragraphs: [
    { text: "Legacy TLS is accepted.", claims: [{ finding_id: "f1", evidence_link_ids: ["l1"] }], problems: [] },
    { text: "A critical issue was exploited.", claims: [], problems: ["no_claims: the paragraph cites no finding"] },
  ] }] } };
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
    if (path.endsWith("/releases") && request.method() === "POST") {
      const body = request.postDataJSON();
      releases.push(body);
      if (path.includes("/s2/")) return json({ detail: { detail: "release checks failed", code: "qa_blocked", blockers: [] } }, 409);
      const made = { id: `r${state.releases.length + 1}`, snapshot_id: "s1", amends_release_id: body.amends_release_id ?? null,
        reason: body.reason, approved_by: "u2", approved_at: "2026-12-03T11:00:00Z" };
      state.releases.push(made);
      return json(made, 201);
    }
    if (path.endsWith("/releases")) return json(state.releases);
    if (path.endsWith("/export-preview")) {
      return json({ release_id: "r1", template: "pn-default-finding-fields", template_version: "1",
        template_verified_against: null, template_note: "", exportable: false,
        findings: [{ finding_id: "f1", payload: { title: "Legacy TLS" }, problems: ["affected_components: required value missing"] }] });
    }
    if (path.endsWith("/narratives") && request.method() === "POST") {
      if (!state.modelUp) return json({ detail: { detail: "ollama_unavailable", code: "model_unavailable" } }, 409);
      state.narratives = [narrative];
      return json(narrative, 201);
    }
    if (path.endsWith("/narratives")) return json(state.narratives);
    if (path === "/v1/report-narratives/n1") return json(narrative);
    if (path.endsWith("/qa")) {
      const withDraft = new URL(request.url()).searchParams.get("narrative") === "n1";
      return json({ snapshot_id: "s1", narrative_id: withDraft ? "n1" : null, passed: !withDraft,
        blockers: withDraft ? [{ check: "unsupported_claim", where: "narrative section 1 paragraph 2", detail: "no_claims" }] : [],
        warnings: [] });
    }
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
  check(await page.getByTestId("no-release").isVisible(), "no-release state");
  check((await page.getByRole("button", { name: /Release this snapshot/ }).count()) === 0, "lead can release");
  check(await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Reports" }).isVisible(), "nav");
  for (const problem of await audit(page, "reports")) failures.push(problem);
  await page.getByRole("button", { name: "Take snapshot now" }).click();
  await page.getByText("Snapshot revision 2 taken.").waitFor();
  check((await page.locator("[data-snapshot]").first().getAttribute("data-snapshot")) === "2", "newest not first");
  const saved = page.waitForEvent("download");
  await page.locator('[data-snapshot="1"]').getByRole("button", { name: "Remediation tracker (CSV)" }).click();
  const file = await saved;
  check(file.suggestedFilename() === "remediation-r1-draft.csv", `filename ${file.suggestedFilename()}`);
  check(exportsAsked[0]?.name === "remediation.csv" && exportsAsked[0]?.org === ORG, "export lacks tenant header");

  // An AI draft: invalid claims are marked, and the draft says it is not reviewed.
  const first = page.locator('[data-snapshot="1"]');
  await first.getByRole("button", { name: "Draft narrative with the local model" }).click();
  await first.getByText("Draft ready: 1 paragraph(s) with invalid claims.").waitFor();
  await first.getByRole("button", { name: "Read" }).click();
  const draft = page.getByTestId("narrative");
  await draft.waitFor();
  check((await draft.innerText()).includes("AI draft, not reviewed"), "draft not labelled");
  check((await draft.locator('[data-invalid="true"]').count()) === 1, "invalid paragraph not marked");
  check((await draft.locator('[data-invalid="true"]').innerText()).includes("no claims"), "problem not shown");
  await draft.getByRole("button", { name: "Check this draft for release" }).click();
  await draft.getByTestId("qa").waitFor();
  check((await draft.getByTestId("qa").getAttribute("data-passed")) === "false", "draft QA should block");
  check((await draft.locator('[data-issue="unsupported_claim"]').innerText()).includes("paragraph 2"), "blocker location");
  await first.getByRole("button", { name: "Check for release", exact: true }).click();
  check(await first.getByText("No blockers: this can go to a reviewer for release.").isVisible().catch(() => false)
    || (await first.getByText("No blockers").first().waitFor().then(() => true)), "snapshot QA should pass");
  state.modelUp = false;
  await first.getByRole("button", { name: "Draft narrative with the local model" }).click();
  await first.getByText("No local model is available, so no draft was made.").waitFor();

  await page.goto(`${BASE}/engagements/${NOSCOPE}/reports?org=${ORG}`);
  await page.getByText("No snapshots yet.").waitFor();
  await page.getByRole("button", { name: "Take snapshot now" }).click();
  await page.getByText("No scope revision was ever approved").waitFor();

  permissions = [...REVIEWER, "release_report"];
  await page.goto(`${BASE}/engagements/${ENG}/reports?org=${ORG}`);
  await page.getByRole("heading", { name: "Snapshot revision 1" }).waitFor();
  check((await page.getByRole("button", { name: "Take snapshot now" }).count()) === 0, "reviewer can take snapshots");
  check((await page.getByRole("button", { name: /Draft narrative/ }).count()) === 0, "reviewer can draft");
  // A reviewer releases with a reason; a blocked snapshot says why; the next is an amendment.
  const one = page.locator('[data-snapshot="1"]');
  const releaseButton = one.getByRole("button", { name: "Release this snapshot as the report" });
  check(await releaseButton.isDisabled(), "release enabled without a reason");
  await one.getByLabel("Reason for release (recorded)").fill("Reviewed against the evidence");
  await releaseButton.click();
  await one.getByText("Released.", { exact: true }).waitFor();
  check((await page.getByTestId("releases").innerText()).includes("Released: snapshot revision 1"), "release not listed");
  check(releases[0]?.amends_release_id === undefined, "first release sent as an amendment");
  await page.getByTestId("releases").getByRole("button", { name: "Preview export" }).click();
  const preview = page.getByTestId("export-preview");
  await preview.waitFor();
  check((await preview.innerText()).includes("has not been checked against a real reporting tool"), "unverified template not said");
  check((await preview.innerText()).includes("nothing would be sent"), "problems not said");
  const two = page.locator('[data-snapshot="2"]');
  await two.getByLabel("Reason for release (recorded)").fill("Corrected the summary text");
  await two.getByRole("button", { name: "Release as an amendment of the current report" }).click();
  await two.getByText("The release checks found blockers.").waitFor();
  check(releases[1]?.amends_release_id === "r1", "amendment does not name the release");
  await page.locator('[data-snapshot="1"]').getByRole("button", { name: "Show narrative drafts" }).click();
  await page.locator('[data-snapshot="1"]').getByRole("button", { name: "Read" }).click();
  await page.getByTestId("narrative").waitFor();
  await browser.close();
} finally { stopServer(); }
if (failures.length) { console.error("FAIL:\n  " + failures.join("\n  ")); process.exit(1); }
console.log("PASS: reports page takes snapshots and downloads exports generated from them");
