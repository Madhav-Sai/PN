// End-to-end check of the evidence library and viewer against `next start`, with a
// stateful API fake in the browser. Usage: node e2e/evidence-ui.mjs (after `npm run build`).
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { createRequire } from "node:module";
import { audit } from "./a11y.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");

const PORT = 3994;
const BASE = `http://127.0.0.1:${PORT}`;
const ORG = "00000000-0000-4000-8000-000000000001";
const ENG = "00000000-0000-4000-8000-0000000000e1";
const CSRF = "c".repeat(43);
const HIDDEN = "00000000-0000-4000-8000-0000000000a1";
const READY = "00000000-0000-4000-8000-0000000000a2";
const FLAGGED = "00000000-0000-4000-8000-0000000000a3";
const IMAGE = "00000000-0000-4000-8000-0000000000a4";
const UPLOADED = "00000000-0000-4000-8000-0000000000a5";
const NOTE = "00000000-0000-4000-8000-0000000000a6";
const BIG = "00000000-0000-4000-8000-0000000000a7";
let latestPolls = 0;
// The original's secret exists only "server-side" here: no mocked route ever returns it.
const SECRET = ["ghp", "_", "Z".repeat(36)].join("");
const LEAD = ["read_organization", "read_engagement_draft", "upload_artifact", "read_artifact",
  "import_artifact", "redact_artifact", "download_artifact", "read_findings", "read_checks", "read_runs"];
const REVIEWER = ["read_organization", "read_findings", "review_findings", "read_artifact"];

const artifact = (id, name, extra = {}) => ({
  id, engagement_id: ENG, sha256: id.slice(-2).repeat(32), size_bytes: 2048, media_type: "text/plain",
  classification: "confidential", source: "upload", display_name: name, state: "accepted",
  state_reason: null, received_at: "2026-12-01T09:00:00Z", created_by: "u1", ...extra,
});
const state = {
  items: [
    { ...artifact(HIDDEN, "gateway-config.txt"), redaction: null },
    { ...artifact(READY, "scan-notes.txt"),
      redaction: { redacted_id: "d2", masked: 2, flagged: 0, ambiguous: false } },
    { ...artifact(FLAGGED, "dump.txt", { classification: "restricted" }),
      redaction: { redacted_id: "d3", masked: 1, flagged: 3, ambiguous: true } },
    { ...artifact(IMAGE, "screenshot.png", { media_type: "image/png" }), redaction: null },
  ],
};
const report = (masked, flagged) => ({ redactor: "pn", version: "1", ambiguous: flagged > 0, unsupported: null,
  masked, flagged, hits: [] });
const posts = [];
const downloads = [];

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
  let permissions = LEAD;
  let role = "lead";
  const tenantCalls = [];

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
      if (path === "/v1/organizations") return json([{ id: ORG, name: "Acme", role, permissions }]);
      tenantCalls.push(path);
      if (request.method() === "POST") {
        posts.push({ path, headers: request.headers(), body: request.postDataBuffer() });
        check(request.headers()["x-csrf-token"] === CSRF, `POST without CSRF: ${path}`);
      }
      if (path.startsWith("/v1/artifact-downloads/")) {
        downloads.push(path);
        return route.fulfill({ status: 200, contentType: "application/octet-stream", body: "original",
          headers: { "Content-Disposition": "attachment; filename=\"artifact\"" } });
      }
      // The download link carries the tenant in its token; every API call sends the header.
      check(request.headers()["x-organization-id"] === ORG, `missing tenant header on ${path}`);
      if (path === "/v1/import-adapters") {
        return json([
          { name: "nmap_xml", media_types: ["application/xml", "text/xml"], verified_against: "fixtures", notes: "", tested_versions: ["7.95"] },
          { name: "nessus_v2", media_types: ["application/xml", "text/xml"], verified_against: "fixtures", notes: "", tested_versions: [] },
          { name: "scanrunner", media_types: ["application/zip"], verified_against: "fixtures", notes: "", tested_versions: ["7.95"] },
        ]);
      }
      if (path === `/v1/artifacts/${BIG}/imports/background`) {
        return json({ status: "queued", artifact_id: BIG }, 202);
      }
      if (path === `/v1/artifacts/${BIG}/imports/latest`) {
        latestPolls += 1;
        const done = latestPolls >= 2;
        return json({ state: done ? "accepted" : "quarantined",
          last_import: { adapter: "nmap_xml", outcome: done ? "completed" : "queued", detail: null,
            at: "2026-12-01T09:00:00Z" } });
      }
      if (path === `/v1/artifacts/${UPLOADED}/imports`) {
        const chosen = JSON.parse(request.postDataBuffer().toString()).adapter;
        return json({ artifact_id: UPLOADED, state: "accepted", adapter: chosen, assets: 12, observations: 40,
          aliases: 3, reason: null, complete: true });
      }
      if (path === `/v1/engagements/${ENG}/artifacts` && request.method() === "GET") {
        const limit = Number(url.searchParams.get("limit"));
        const offset = Number(url.searchParams.get("offset"));
        check(limit > 0 && limit <= 200, `bad limit ${limit}`);
        return json(state.items.slice(offset, offset + limit));
      }
      if (path === `/v1/engagements/${ENG}/artifacts`) {
        const name = request.headers()["x-artifact-name"];
        if (name === "bad.txt") return json({ detail: { detail: "upload rejected", code: "content_does_not_match_type" } }, 415);
        const created = artifact(UPLOADED, name, { media_type: request.headers()["content-type"],
          classification: request.headers()["x-artifact-classification"], state: "quarantined",
          size_bytes: request.postDataBuffer().length });
        // As the API reports a file the chosen adapter could not read (P-09).
        state.items.unshift({ ...created, redaction: null, last_import: {
          adapter: "nmap_xml", outcome: "unsupported", detail: "not_nmap_xml", at: "2026-12-01T10:00:00Z" } });
        return json(created, 201);
      }
      if (path === `/v1/engagements/${ENG}/notes`) {
        const body = request.postDataJSON();
        const created = artifact(NOTE, body.title ?? "note", { source: "manual" });
        // As the API reports a file the chosen adapter could not read (P-09).
        state.items.unshift({ ...created, redaction: null, last_import: {
          adapter: "nmap_xml", outcome: "unsupported", detail: "not_nmap_xml", at: "2026-12-01T10:00:00Z" } });
        return json(created, 201);
      }
      const one = path.match(/^\/v1\/artifacts\/([^/]+)(\/[a-z-]+)?$/);
      const item = one && state.items.find((i) => i.id === one[1]);
      if (!item) return json({ detail: "artifact unavailable" }, 404);
      const { redaction, ...meta } = item;
      if (!one[2]) return json(meta);
      if (one[2] === "/preview") {
        if (!redaction) return json({ detail: { detail: "no redacted copy", code: "redaction_required" } }, 409);
        // The server withholds a copy whose flags it cannot locate: no text at all.
        if (redaction.flagged > 0) {
          return json({ derived_id: redaction.redacted_id, truncated: false, ambiguous: true, content: "",
            withheld: true, report: report(redaction.masked, redaction.flagged) });
        }
        return json({ derived_id: redaction.redacted_id, truncated: false, ambiguous: redaction.ambiguous,
          content: "token: [REDACTED:github_token]\nObserved on 192.0.2.10",
          report: report(redaction.masked, redaction.flagged) });
      }
      if (one[2] === "/redactions") {
        if (item.media_type === "image/png") {
          return json({ original_id: item.id, derived_id: null,
            report: { ...report(0, 0), unsupported: "binary_media_type" } });
        }
        item.redaction = { redacted_id: "d1", masked: 1, flagged: 0, ambiguous: false };
        return json({ original_id: item.id, derived_id: "d1", report: report(1, 0) });
      }
      if (one[2] === "/download-grants") {
        return json({ url: `/v1/artifact-downloads/${ORG}.token`, expires_in_seconds: 300,
          sha256: item.sha256, size_bytes: item.size_bytes }, 201);
      }
      return json({ detail: "not found" }, 404);
    });
    return page;
  }

  // Library: every original with its redaction status in words; nothing raw.
  let page = await newPage();
  await page.goto(`${BASE}/engagements/${ENG}/evidence?org=${ORG}`);
  await page.getByRole("heading", { name: "Evidence", exact: true }).waitFor();
  for (const problem of await audit(page, "evidence")) failures.push(problem);
  const status = (id) => page.locator(`tr[data-artifact="${id}"] [data-redaction]`);
  check((await status(HIDDEN).getAttribute("data-redaction")) === "none", "unredacted not marked");
  check((await status(HIDDEN).innerText()).includes("content hidden"), "unredacted wording");
  check((await status(READY).getAttribute("data-redaction")) === "ready", "redacted not marked");
  check((await status(FLAGGED).innerText()).includes("3 values flagged for review"), "flagged wording");
  check((await page.locator(`tr[data-artifact="${FLAGGED}"] [data-classification]`).innerText()) === "restricted",
    "classification not shown");
  check((await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Evidence" })
    .getAttribute("aria-current")) === "page", "Evidence nav not current");

  // Upload: the bytes go as the body with the chosen type, name and classification.
  const xml = Buffer.from("<nmaprun><host><address addr=\"192.0.2.10\"/></host></nmaprun>");
  await page.getByLabel("File", { exact: true }).setInputFiles({ name: "scan é.xml", mimeType: "application/xml", buffer: xml });
  check((await page.getByLabel("File type").inputValue()) === "application/xml", "type not taken from the file");
  await page.getByLabel("Classification").selectOption("restricted");
  await page.getByRole("button", { name: "Upload" }).click();
  await page.getByText("Create a redacted copy to view it.").waitFor();
  const upload = posts.find((p) => p.path === `/v1/engagements/${ENG}/artifacts`);
  check(upload?.headers["content-type"] === "application/xml", "upload type wrong");
  check(upload?.headers["x-artifact-name"] === "scan _.xml", `name not header-safe: ${upload?.headers["x-artifact-name"]}`);
  check(upload?.headers["x-artifact-classification"] === "restricted", "classification not sent");
  check(upload?.body.equals(xml), "upload body is not the file's bytes");
  check((await status(UPLOADED).getAttribute("data-redaction")) === "none", "new upload not listed as hidden");
  check((await page.locator(`tr[data-artifact="${UPLOADED}"]`).innerText()).includes("quarantined"), "state not shown");
  // After an import attempt the listing says why the file is still quarantined.
  await page.reload();
  await page.locator(`tr[data-artifact="${UPLOADED}"]`).waitFor();
  check((await page.locator(`tr[data-artifact="${UPLOADED}"]`).innerText())
    .includes("Not imported by nmap_xml, which does not support this file: not_nmap_xml"), "import outcome not shown");

  // Tier 1: import it. Only importers for this file type are offered (not the zip one).
  const row = page.locator(`tr[data-artifact="${UPLOADED}"]`);
  const importer = row.getByLabel("Importer");
  const offered = await importer.locator("option").allInnerTexts();
  check(JSON.stringify(offered) === JSON.stringify(["Nmap XML", "Nessus (.nessus)"]), `importers offered: ${offered}`);
  await importer.selectOption("nessus_v2");
  await row.getByRole("button", { name: "Import" }).click();
  await row.getByTestId("import-result").waitFor();
  check((await row.getByTestId("import-result").innerText()).includes("Imported: 12 assets and 40 observations"),
    "import result not shown");
  const sent = posts.find((p) => p.path === `/v1/artifacts/${UPLOADED}/imports`);
  check(sent && JSON.parse(sent.body.toString()).adapter === "nessus_v2", "chosen importer not sent");
  check(!(await row.getByRole("button", { name: "Import" }).isVisible()), "import still offered after acceptance");

  // A large file imports in the background and the row follows it to the result.
  state.items.push({ ...artifact(BIG, "big-scan.xml", { media_type: "application/xml", size_bytes: 5 * 1024 * 1024,
    state: "quarantined" }), redaction: null });
  await page.reload();
  const big = page.locator(`tr[data-artifact="${BIG}"]`);
  await big.getByRole("button", { name: "Import" }).click();
  await big.getByText("Importing in the background").waitFor();
  check(!posts.some((p) => p.path === `/v1/artifacts/${BIG}/imports`), "large file imported in the foreground");
  await big.getByText("Imported by nmap_xml.").waitFor({ timeout: 15000 });
  check(latestPolls >= 2, "background import not followed");

  // A refused upload says why.
  await page.getByLabel("File", { exact: true }).setInputFiles({ name: "bad.txt", mimeType: "text/plain", buffer: Buffer.from("x") });
  await page.getByRole("button", { name: "Upload" }).click();
  await page.getByText("The file's content does not match the type you chose.").waitFor();

  // A note is saved as evidence.
  await page.getByLabel("Title (optional)").fill("Gateway banner");
  await page.getByLabel("Note", { exact: true }).fill("Banner shows OpenSSH 9.6 on 192.0.2.10");
  await page.getByRole("button", { name: "Save note" }).click();
  await page.getByText("Note saved as evidence.").waitFor();
  const note = posts.find((p) => p.path === `/v1/engagements/${ENG}/notes`);
  check(JSON.parse(note?.body.toString() ?? "{}").text === "Banner shows OpenSSH 9.6 on 192.0.2.10", "note body wrong");

  // Viewer: no redacted copy means no content, until the lead creates one.
  await page.getByRole("link", { name: "gateway-config.txt" }).click();
  await page.getByRole("heading", { name: "Source artifact" }).waitFor();
  await page.getByTestId("no-preview").waitFor();
  check((await page.getByTestId("preview").count()) === 0, "content shown without a redacted copy");
  check(!(await page.content()).includes(SECRET), "raw secret in the page");
  await page.getByRole("button", { name: "Create redacted copy" }).click();
  await page.getByTestId("preview").waitFor();
  check((await page.getByTestId("preview").innerText()).includes("[REDACTED:github_token]"), "redacted preview missing");
  check((await page.getByTestId("redaction-summary").innerText()).startsWith("1 value masked"), "summary wrong");
  check(posts.filter((p) => p.path === `/v1/artifacts/${HIDDEN}/redactions`).length === 1, "redaction not requested once");

  // The original is behind an explicit, acknowledged action, and never rendered.
  check(downloads.length === 0, "original fetched before it was asked for");
  const original = page.getByTestId("original");
  check((await original.getAttribute("open")) === null, "original section starts open");
  await original.locator("summary").click();
  const button = page.getByRole("button", { name: "Download original" });
  check(await button.isDisabled(), "download enabled before acknowledgement");
  check(posts.every((p) => !p.path.endsWith("/download-grants")), "grant requested early");
  await page.getByLabel(/I need the unredacted original/).check();
  const download = page.waitForEvent("download");
  await button.click();
  await download;
  check(posts.filter((p) => p.path.endsWith("/download-grants")).length === 1, "grant not requested once");
  check(downloads.length === 1, "single-use link not followed once");
  check(page.url().includes(`/artifacts/${HIDDEN}`), "download navigated away from the viewer");

  // Content that cannot be redacted stays hidden, with the reason.
  await page.goto(`${BASE}/artifacts/${IMAGE}?org=${ORG}`);
  await page.getByRole("button", { name: "Create redacted copy" }).click();
  await page.getByText("cannot be redacted automatically because it is not text").waitFor();
  check((await page.getByTestId("preview").count()) === 0, "unredactable content shown");

  // A restricted artifact says so before download.
  await page.goto(`${BASE}/artifacts/${FLAGGED}?org=${ORG}`);
  await page.getByTestId("withheld").waitFor();
  check((await page.getByTestId("preview").count()) === 0, "a withheld copy rendered a preview");
  check((await page.getByTestId("withheld").innerText()).includes("Review the original below"), "withheld wording");
  await page.getByTestId("original").locator("summary").click();
  check(await page.getByText("This artifact is classified restricted.").isVisible(), "restricted not warned");

  // A reviewer reads redacted copies only: no upload, redaction or download controls.
  permissions = REVIEWER;
  role = "reviewer";
  await page.goto(`${BASE}/engagements/${ENG}/evidence?org=${ORG}`);
  await page.getByRole("heading", { name: "Evidence", exact: true }).waitFor();
  check((await page.getByRole("button", { name: "Upload" }).count()) === 0, "reviewer can upload");
  check((await page.getByRole("button", { name: "Save note" }).count()) === 0, "reviewer can add notes");
  await page.goto(`${BASE}/artifacts/${IMAGE}?org=${ORG}`);
  await page.getByText("A lead must create the redacted copy").waitFor();
  check((await page.getByRole("button", { name: "Create redacted copy" }).count()) === 0, "reviewer can redact");
  check((await page.getByTestId("original").count()) === 0, "reviewer sees the original section");

  // An analyst cannot open the library, and nothing is requested.
  permissions = ["read_organization"];
  role = "analyst";
  tenantCalls.length = 0;
  await page.goto(`${BASE}/engagements/${ENG}/evidence?org=${ORG}`);
  await page.getByText("cannot open this page").waitFor();
  check(tenantCalls.length === 0, `forbidden page called the API: ${tenantCalls}`);
  permissions = LEAD;
  role = "lead";
  await page.context().close();

  // Phone width: the library and its forms fit.
  page = await newPage({ viewport: { width: 375, height: 740 } });
  await page.goto(`${BASE}/engagements/${ENG}/evidence?org=${ORG}`);
  await page.getByRole("heading", { name: "Evidence", exact: true }).waitFor();
  check(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "library scrolls sideways");
  await browser.close();
} finally {
  stopServer();
}
if (failures.length) {
  console.error("FAIL:\n  " + failures.join("\n  "));
  process.exit(1);
}
console.log("PASS: evidence library shows redacted copies by default and keeps originals behind an acknowledged single-use download");
