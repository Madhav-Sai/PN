// Tier 2 screens against `next start` with a mocked API: finding analyst tools and
// duplicates, engagement controls, evidence revocation and organization admin.
// Usage: node e2e/tier2-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3994;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const FINDING = "00000000-0000-4000-8000-0000000000d1";
const OTHER = "00000000-0000-4000-8000-0000000000d2";
const NOTE = "00000000-0000-4000-8000-0000000000f2";
const CSRF = "c".repeat(43);
const ALL = ["read_organization", "read_engagement_draft", "read_findings", "draft_finding", "merge_findings",
  "read_artifact", "revoke_artifact", "control_engagement", "set_retention", "manage_legal_holds",
  "read_deletion_requests", "request_deletion", "decide_deletion", "list_members", "read_audit", "read_inventory",
  "read_checks"];

const failures = [];
const check = (condition, message) => { if (!condition) failures.push(message); };
const posts = [];
let revision = 2;
let engagementStatus = "active";
const finding = () => ({
  id: FINDING, engagement_id: ENG, title: "Legacy TLS accepted", category: "encryption",
  summary: "TLS 1.0 accepted.", cwe: "CWE-327", origin: "model", status: "candidate", uncertainty: "medium",
  reviewed_by: null, review_reason: null, reviewed_at: null, revision, created_at: "2026-12-01T10:00:00Z",
  duplicate_of: null, cvss_vector: null, cvss_score: null, cvss_severity: null, instances: [],
  evidence: [
    { id: "e1", artifact_id: "f1", observation_id: "o1", locator: "/nmaprun/host[1]", relation: "supports", note: null },
    { id: "e2", artifact_id: NOTE, observation_id: null, locator: "lines 3-5", relation: "supports", note: "manual check" },
  ],
  conflicts: { supporting: 2, contradicting: 0, has_conflicts: false, service_label_conflicts: [], advisory_bases: [] },
  business: { priority: "unknown", criticality: "unknown", exposure: "unknown", rationale: null },
  validations: [],
});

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
  page.on("dialog", (dialog) => dialog.accept("Client asked us to keep it for the audit"));
  await page.route("**/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const method = request.method();
    const json = (body, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (path === "/v1/me") return json({ id: "u1", display_name: "Lena Lead" });
    if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role: "lead", permissions: ALL }]);
    if (method !== "GET") {
      posts.push({ path, method, body: request.postDataJSON() });
      check(request.headers()["x-csrf-token"] === CSRF, `no CSRF on ${path}`);
    }
    if (path === `/v1/findings/${FINDING}`) return json(finding());
    if (path === `/v1/findings/${FINDING}/revisions`) return json([]);
    if (path === `/v1/findings/${FINDING}/retests`) return json([]);
    if (path === `/v1/findings/${FINDING}/duplicate-suggestions`) {
      return json([{ finding_id: OTHER, score: 0.9, reasons: ["same title", "same asset"] }]);
    }
    if (path.startsWith(`/v1/findings/${FINDING}/`) && method === "POST") { revision += 1; return json(finding()); }
    if (path === `/v1/engagements/${ENG}/artifacts`) {
      return json([{ id: NOTE, display_name: "TLS check note", state: "accepted", media_type: "text/plain" }]);
    }
    if (path === `/v1/engagements/${ENG}`) {
      return json({ id: ENG, name: "Gateway review", assessment_type: "network", status: engagementStatus, version: 1,
        created_at: "2026-12-01T10:00:00Z", stopped_at: engagementStatus === "stopped" ? "2026-12-02T10:00:00Z" : null,
        stop_reason: null, in_force: null, not_in_force_reason: "scope_unapproved" });
    }
    if (path === `/v1/engagements/${ENG}/scope-revisions`) return json([]);
    if (path === `/v1/engagements/${ENG}/stop`) { engagementStatus = "stopped"; return json({}); }
    if (path === `/v1/engagements/${ENG}/resume`) { engagementStatus = "active"; return json({}); }
    if (path === `/v1/engagements/${ENG}/close`) { engagementStatus = "closed"; return json({}); }
    if (path === `/v1/artifacts/${NOTE}`) {
      return json({ id: NOTE, engagement_id: ENG, display_name: "TLS check note", state: "accepted", source: "manual",
        media_type: "text/plain", size_bytes: 10, sha256: "a".repeat(64), classification: "confidential",
        received_at: "2026-12-01T10:00:00Z", state_reason: null });
    }
    if (path === `/v1/artifacts/${NOTE}/preview`) return json({ detail: "no redacted copy", code: "redaction_required" }, 409);
    if (path === `/v1/artifacts/${NOTE}/revocation`) return json({ artifact_id: NOTE, revoked: 1 });
    if (path === "/v1/engagements") {
      return json([{ id: ENG, name: "Gateway review", status: "closed", scope: {} }]);
    }
    if (path === "/v1/organizations/retention") return json({ retention_days: 90 });
    if (path === "/v1/legal-holds" && method === "GET") return json([]);
    if (path === "/v1/legal-holds") return json({}, 201);
    if (path === "/v1/deletion-requests") {
      return json([{ id: "dr1", engagement_id: ENG, reason: "Contract ended", requested_at: "2026-12-01T10:00:00Z",
        decision: null, decision_reason: null, executed_at: null }]);
    }
    if (path.startsWith("/v1/deletion-requests/") || path.endsWith("/deletion-requests")) return json({}, 201);
    if (path === `/v1/organizations/${ORG}/members`) {
      return json([{ id: "u1", display_name: "Lena Lead", status: "active", role: "lead" }]);
    }
    if (path === "/v1/audit-events") return json({ events: [{ id: "a1", sequence: 1, action: "engagement.created",
      outcome: "success", reason: null, event_time: "2026-12-01T10:00:00Z" }], next_after: null });
    if (path === "/v1/audit-events/verification") return json({ events: 1, intact: true });
    return json({ detail: "not found" }, 404);
  });
  const sent = (suffix) => posts.find((p) => p.path.endsWith(suffix))?.body;

  // Finding page: an AI finding explains it needs a hand check.
  await page.goto(`${BASE}/findings/${FINDING}?org=${ORG}`);
  await page.getByTestId("analyst-tools").waitFor();
  check(await page.getByText("This finding was suggested by AI").isVisible(), "AI validation notice missing");
  await page.getByLabel("How critical is the affected system").selectOption("high");
  await page.getByLabel("How exposed is it").selectOption("internet");
  await page.getByLabel("Why (who said so, what you saw)").fill("Client says this is the payment gateway");
  await page.getByRole("button", { name: "Save business context" }).click();
  await page.getByText("Business context saved. CVSS is unchanged.").waitFor();
  check(sent("/business-context")?.criticality === "high", "business context not sent");

  await page.getByLabel("Evidence you collected").selectOption("e2");
  await page.getByLabel("How you checked").selectOption("manual_reproduction");
  await page.getByLabel("What your check did not cover").fill("Tested from the internal segment only");
  await page.getByRole("button", { name: "Record validation" }).click();
  await page.getByText("Validation recorded.").waitFor();
  check(sent("/validations")?.evidence_link_id === "e2", "validation did not cite the analyst's own evidence");

  await page.getByLabel("File or note", { exact: true }).selectOption(NOTE);
  await page.getByLabel("Where in it (line, section or page)").fill("line 9");
  await page.getByRole("button", { name: "Add evidence" }).click();
  await page.getByText("Evidence added.").waitFor();
  check(sent(`/findings/${FINDING}/evidence`)?.locator === "line 9", "evidence not sent");

  await page.getByRole("button", { name: "Edit finding" }).click();
  await page.getByLabel("Title", { exact: true }).fill("Legacy TLS accepted on the gateway");
  await page.getByLabel("Why this change (kept in the history)").fill("Clarify which host is affected");
  await page.getByRole("button", { name: "Save changes" }).click();
  await page.getByText("Saved.").waitFor();
  const edit = sent("/edit");
  check(edit?.title === "Legacy TLS accepted on the gateway" && edit?.reason && !("summary" in edit), "edit sent wrong fields");

  await page.getByLabel("This finding duplicates").selectOption(OTHER);
  await page.getByLabel("Why", { exact: true }).fill("Same issue reported twice by two scans");
  await page.getByRole("button", { name: "Mark as duplicate" }).click();
  await page.getByText("Marked as a duplicate.").waitFor();
  check(sent("/merge")?.target_id === OTHER, "merge not sent");
  for (const problem of await audit(page, "finding tools")) failures.push(problem);

  // Engagement controls: stop, then resume warns about re-approval; close needs a tick.
  await page.goto(`${BASE}/engagements/${ENG}?org=${ORG}`);
  await page.getByRole("button", { name: "Stop engagement" }).click();
  await page.getByLabel("Reason (kept in the audit log)").fill("Client asked to pause testing");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.getByRole("button", { name: "Resume engagement" }).waitFor();
  await page.getByRole("button", { name: "Resume engagement" }).click();
  check(await page.getByText("Every approved scope is revoked").isVisible(), "resume warning missing");
  await page.getByRole("button", { name: "Close engagement" }).click();
  await page.getByLabel("Reason (kept in the audit log)").fill("Engagement finished");
  check(await page.getByRole("button", { name: "Confirm" }).isDisabled(), "close allowed without confirmation");
  await page.getByLabel("I understand closing is final").check();
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.getByText("This engagement is closed.").waitFor();
  check(posts.some((p) => p.path.endsWith("/close") && p.body.reason === "Engagement finished"), "close not sent");

  // Evidence revocation needs a reason and a confirmation.
  await page.goto(`${BASE}/artifacts/${NOTE}?org=${ORG}`);
  await page.getByText("Revoke this evidence").click();
  await page.getByLabel("Reason (kept in the audit log)").fill("Client withdrew consent");
  check(await page.getByRole("button", { name: "Revoke evidence" }).isDisabled(), "revoke allowed without confirmation");
  await page.getByLabel("I understand this cannot be undone").check();
  await page.getByRole("button", { name: "Revoke evidence" }).click();
  await page.getByText("This evidence was revoked.").waitFor();

  // Organization administration.
  await page.goto(`${BASE}/settings/organization?org=${ORG}`);
  await page.getByRole("heading", { name: "Organization" }).waitFor();
  await page.getByLabel(/Keep closed engagements for/).fill("90");
  await page.getByRole("button", { name: "Save retention" }).click();
  await page.getByText("Closed engagements are kept for 90 days.").waitFor();
  check(posts.some((p) => p.path === "/v1/organizations/retention" && p.method === "PUT" && p.body.retention_days === 90),
    "retention not sent with PUT");
  await page.getByRole("region", { name: "Legal holds" }).getByLabel("Engagement").selectOption(ENG);
  await page.getByRole("region", { name: "Legal holds" }).getByLabel("Reason").fill("Litigation hold from the client");
  await page.getByRole("button", { name: "Place legal hold" }).click();
  await page.getByText("Legal hold placed.").waitFor();
  await page.locator('[data-deletion="dr1"]').getByRole("button", { name: "Approve" }).click();
  await page.getByText("Approved. The deletion runs after the waiting period.").waitFor();
  check(sent("/v1/deletion-requests/dr1/decision")?.decision === "approve", "deletion decision not sent");
  check((await page.getByTestId("audit-integrity").innerText()).includes("Integrity check passed"), "audit integrity not shown");
  check(await page.getByText("Lena Lead — lead").isVisible(), "members not listed");
  for (const problem of await audit(page, "organization settings")) failures.push(problem);
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: finding tools, duplicates, engagement controls, evidence revocation and organization admin work from the interface");
